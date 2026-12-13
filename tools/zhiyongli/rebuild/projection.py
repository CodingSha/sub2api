"""只读基础时间线加解析差异；避免复制全量正文，旧候选继续读取旧索引。"""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import resource
import sqlite3
import sys
import time
import zlib

from .inventory import save
from .timeline import VERSION as BASE_VERSION, digest, extract, source_flag, source_text


VERSION='zhiyongli-timeline-20261128.2'
FORMAT='timeline_projection_v1'


def readonly(path):
    return path.resolve().as_uri()+'?mode=ro'


def identity(db):
    row=db.execute("SELECT value FROM settings WHERE key='identity'").fetchone()
    if row is None:raise ValueError('时间线身份缺失')
    return json.loads(row[0])


def stable_stat(path):
    wal=Path(str(path)+'-wal')
    if wal.exists() and wal.stat().st_size:raise ValueError('基础时间线存在未封口WAL，不能建立或打开投影')
    value=path.stat()
    return dict(size=value.st_size,mtime_ns=value.st_mtime_ns)


def base_fingerprint(path):
    before=stable_stat(path);sha=hashlib.sha256()
    with path.open('rb') as handle:
        for block in iter(lambda:handle.read(1024*1024),b''):sha.update(block)
    if stable_stat(path)!=before:raise ValueError('基础时间线在计算摘要时发生变化')
    return dict(path=str(path.resolve()),sha256=sha.hexdigest(),stat=before)


def open_timeline(path, *, sealed_copy=False):
    """打开旧库或已封口投影；主文件stat防止混用，冻结记录另核正文摘要。"""
    path=Path(path)
    if sealed_copy:
        # 已验签的离线副本不建立WAL/SHM；未封口WAL必须拒绝，不能忽略新数据。
        stable_stat(path)
    db=sqlite3.connect(readonly(path)+('&immutable=1' if sealed_copy else ''),uri=True)
    try:
        value=identity(db)
        if value.get('format')!=FORMAT:return db
        ready=db.execute("SELECT value FROM settings WHERE key='build_state'").fetchone()
        if ready is None or ready[0]!='ready':raise ValueError('时间线投影尚未完整封口')
        base=value['base'];base_path=Path(base['path'])
        if stable_stat(base_path)!=base['stat']:raise ValueError('投影基础时间线已变化，须建立新版本')
        db.execute('ATTACH DATABASE ? AS foundation',(readonly(base_path)+'&immutable=1',))
        base_identity=json.loads(db.execute("SELECT value FROM foundation.settings WHERE key='identity'").fetchone()[0])
        if digest(base_identity)!=value['base_identity_sha256']:raise ValueError('投影基础身份不匹配')
        db.executescript('''
            CREATE TEMP VIEW events AS SELECT * FROM main.events_delta UNION ALL
                SELECT e.* FROM foundation.events e WHERE NOT(e.side='request' AND
                    EXISTS(SELECT 1 FROM main.replaced_requests r WHERE r.request_row=e.request_row));
            CREATE TEMP VIEW bodies AS SELECT * FROM main.bodies_delta UNION ALL
                SELECT b.* FROM foundation.bodies b WHERE NOT EXISTS(
                    SELECT 1 FROM main.bodies_delta d WHERE d.sha256=b.sha256);
            CREATE TEMP VIEW processed AS SELECT * FROM main.processed_delta UNION ALL
                SELECT p.* FROM foundation.processed p WHERE NOT EXISTS(
                    SELECT 1 FROM main.processed_delta d WHERE d.request_row=p.request_row);
        ''')
        return db
    except Exception:
        db.close();raise


def build(base,source,database,output):
    """仅重解析明确截断或DSH桌面来源；不按账户、Key或正文用途排除个人。"""
    base,source,database=base.resolve(),source.resolve(),database.resolve()
    if len({base,source,database})!=3:raise ValueError('投影、基础与原始索引必须分别保存')
    began=time.monotonic();counts=Counter()
    database.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    fingerprint=base_fingerprint(base)
    src=sqlite3.connect(readonly(source),uri=True);src.row_factory=sqlite3.Row
    foundation=open_timeline(base);foundation.row_factory=sqlite3.Row
    db=sqlite3.connect(database,uri=True)
    try:
        base_identity=identity(foundation)
        if base_identity.get('format')==FORMAT:raise ValueError('不支持嵌套时间线投影')
        if base_identity.get('parser')!=BASE_VERSION or base_identity.get('source')!=str(source):
            raise ValueError('基础时间线版本或来源索引不匹配')
        value=dict(format=FORMAT,parser=VERSION,source=str(source),base=fingerprint,
                   base_identity_sha256=digest(base_identity))
        db.execute('PRAGMA journal_mode=WAL');db.execute('PRAGMA cache_size=-16384')
        db.execute('ATTACH DATABASE ? AS foundation',(readonly(base)+'&immutable=1',))
        db.executescript('''
            CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS replaced_requests(request_row INTEGER PRIMARY KEY);
            CREATE TABLE IF NOT EXISTS processed_delta(request_row INTEGER PRIMARY KEY,revision TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS events_delta AS SELECT * FROM foundation.events WHERE 0;
            CREATE UNIQUE INDEX IF NOT EXISTS delta_event_id ON events_delta(id);
            CREATE INDEX IF NOT EXISTS delta_event_request ON events_delta(request_row);
            CREATE TABLE IF NOT EXISTS bodies_delta AS SELECT * FROM foundation.bodies WHERE 0;
            CREATE UNIQUE INDEX IF NOT EXISTS delta_body_sha ON bodies_delta(sha256);
        ''')
        prior=db.execute("SELECT value FROM settings WHERE key='identity'").fetchone()
        if prior and json.loads(prior[0])!=value:raise ValueError('投影输入或解析版本变化，须另建版本')
        db.execute("INSERT OR IGNORE INTO settings VALUES('identity',?)",(json.dumps(value,sort_keys=True),))
        db.execute("INSERT OR REPLACE INTO settings VALUES('build_state','building')");db.commit()
        query='''SELECT r.id,r.content_sha256,r.truncated,c.metadata FROM requests r
            JOIN captures c ON c.id=r.capture_id WHERE r.truncated=1 OR
            (json_extract(c.metadata,'$.user_agent') LIKE 'deepseek-harness/%' AND
             instr(json_extract(c.metadata,'$.user_agent'),'dsh-profile/desktop')>0) ORDER BY r.id'''
        for row in src.execute(query):
            counts['scanned_requests']+=1
            if row['content_sha256'] is None:continue
            old=foundation.execute("SELECT * FROM events WHERE active=1 AND side='request' AND request_row=? ORDER BY position",
                                   (row['id'],)).fetchall()
            if not old or any(e['frame_sha256']!=row['content_sha256'] for e in old):
                raise ValueError('基础时间线未包含对应请求，或来源正文已修订')
            events=extract(source_text(src,row['content_sha256']),'request',framing=True,
                           truncated=source_flag(row['truncated']),client=json.loads(row['metadata']))
            signatures=[]
            for event in events:
                raw=event['text'].encode();signatures.append((hashlib.sha256(raw).hexdigest(),{k:v for k,v in event.items() if k!='text'}))
            prior_signatures=[(e['body_sha256'],{k:v for k,v in json.loads(e['metadata']).items()
                if k not in {'attribution','occurred_at','timestamp_basis','truncated','source_problems','session_basis'}}) for e in old]
            if signatures==prior_signatures:continue
            revision=digest([VERSION,old[0]['revision'],row['content_sha256'],signatures])
            exists=db.execute('SELECT revision FROM processed_delta WHERE request_row=?',(row['id'],)).fetchone()
            if exists:
                if exists[0]!=revision:raise ValueError('投影请求修订不一致，不能覆盖旧结果')
                counts['reused_changed_requests']+=1;continue
            db.execute('SAVEPOINT request_projection')
            try:
                for position,(event,(body_sha,_)) in enumerate(zip(events,signatures)):
                    raw=event.pop('text').encode()
                    if foundation.execute('SELECT 1 FROM bodies WHERE sha256=?',(body_sha,)).fetchone() is None:
                        db.execute('INSERT OR IGNORE INTO bodies_delta VALUES(?,?,?)',(body_sha,len(raw.decode()),zlib.compress(raw,1)))
                    record=dict(old[0]);meta=json.loads(record['metadata'])
                    meta={k:v for k,v in meta.items() if k in {'attribution','occurred_at','timestamp_basis','source_problems','session_basis'}}
                    meta.update(event,truncated=source_flag(row['truncated']))
                    record.update(id=digest([row['id'],revision,'request',record['frame_index'],position,event['pointer']]),
                        revision=revision,position=position,body_sha256=body_sha,metadata=json.dumps(meta,ensure_ascii=False))
                    record.update({key:event[key] for key in ('pointer','protocol_role','kind','actor_class','placement','call_id','tool_name')})
                    db.execute('INSERT INTO events_delta VALUES('+','.join('?' for _ in record)+')',tuple(record.values()))
                    counts['events_written']+=1
                db.execute('INSERT INTO replaced_requests VALUES(?)',(row['id'],))
                db.execute('INSERT INTO processed_delta VALUES(?,?)',(row['id'],revision))
                db.execute('RELEASE request_projection');counts['changed_requests']+=1
            except Exception:
                db.execute('ROLLBACK TO request_projection');db.execute('RELEASE request_projection');raise
            if counts['changed_requests']%250==0:db.commit()
        if stable_stat(base)!=fingerprint['stat']:raise ValueError('构建期间基础时间线发生变化')
        total=db.execute('SELECT count(*) FROM replaced_requests').fetchone()[0]
        db.execute("INSERT OR REPLACE INTO settings VALUES('build_state','ready')");db.commit()
        db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
    finally:
        db.close();foundation.close();src.close()
    rss=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    result=dict(version=VERSION,complete=True,counters=dict(counts),total_changed_requests=total,
        elapsed_seconds=round(time.monotonic()-began,3),database_bytes=database.stat().st_size,
        maximum_rss_bytes=rss if sys.platform=='darwin' else rss*1024,
        limitation='仅调整来源解析，不证明本人归属或用途准确；基础摘要在构建时计算，打开时核对stat、身份及无未封口WAL，读取再核冻结正文摘要。')
    save(output,result);return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('base','source','database','output'):parser.add_argument('--'+name,type=Path,required=True)
    args=parser.parse_args();print(json.dumps(build(args.base,args.source,args.database,args.output),ensure_ascii=False))


if __name__=='__main__':main()
