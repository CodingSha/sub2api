"""流式解码原始COPY导出并建立内容索引；单个聚合行不整体载入内存。"""
import base64
from collections import Counter
from contextlib import ExitStack,closing
from datetime import datetime
import hashlib
import json
from pathlib import Path
import resource
import sqlite3
import sys
import tempfile
import time
import zlib

import ijson

from .inventory import content_shape, save, timestamp
from .source import FIELDS, HEADER


VERSION = 'zhiyongli-stream-source-20261127.2'


class BodySink:
    """仅保留不足四字节的base64尾部；解码正文落本任务私有临时文件。"""
    def __init__(self, stream):
        self.stream = stream
        self.pending = b''
        self.finished = False

    def write(self, value):
        clean = value.replace(b'\\n',b'').replace(b'\\r',b'')
        clean = b''.join(clean.split())
        if self.finished and clean:
            raise ValueError('base64结束标记之后还有数据')
        combined = self.pending + clean
        size = len(combined)//4*4
        if size:
            block = combined[:size]
            self.stream.write(base64.b64decode(block,validate=True))
            self.finished = b'=' in block
        self.pending = combined[size:]

    def finish(self):
        if self.pending:
            raise ValueError('原始base64字段不完整，不能自动补齐')
        self.stream.flush()
        self.stream.seek(0)


class StreamingCapture:
    def __init__(self, path, offset, folder):
        self.path = str(path.resolve())
        self.offset = offset
        self.length = 0
        self.signature = hashlib.sha256()
        self.values = [bytearray() for _ in FIELDS]
        self.column = 0
        self.stack = ExitStack()
        self.request = self.stack.enter_context(tempfile.TemporaryFile(dir=folder))
        self.response = self.stack.enter_context(tempfile.TemporaryFile(dir=folder))
        self.sinks = {16:BodySink(self.request),17:BodySink(self.response)}
        self.metadata = None

    def write(self, raw):
        self.length += len(raw)
        self.signature.update(raw)
        pieces = raw.replace(b'\x08',b'').split(b'\t')
        for index,piece in enumerate(pieces):
            if self.column >= len(FIELDS):
                raise ValueError('原始导出超出24列，不能猜测字段位置')
            if self.column in self.sinks:
                self.sinks[self.column].write(piece)
            else:
                if len(self.values[self.column])+len(piece)>65536:
                    raise ValueError('元数据列超出已知合同，不能当正文解析')
                self.values[self.column].extend(piece)
            if index<len(pieces)-1:
                self.column += 1

    def finish(self):
        if self.column != len(FIELDS)-1:
            raise ValueError('原始导出列数不是24')
        metadata = {}
        for index,key in enumerate(FIELDS):
            if index in self.sinks:
                self.sinks[index].finish()
                continue
            value = bytes(self.values[index]).rstrip(b'\r\n')
            metadata[key] = value.decode('utf-8') if value not in (b'',b'\\N') else None
        for key in ('request_truncated','response_truncated'):
            if metadata[key] not in {'t','f'}:
                raise ValueError('原始截断标记缺失或非法')
            metadata[key] = metadata[key]=='t'
        if not metadata['user_id'] or not metadata['request_id'] or timestamp(metadata['created_at']) is None:
            raise ValueError('原始身份、请求或时间缺失')
        if not metadata['request_count'] or not metadata['request_count'].isdigit():
            raise ValueError('原始聚合计数非法')
        self.metadata = metadata
        return self

    def close(self):
        self.stack.close()


def captures(path, folder, start=0):
    current = None
    position = start
    try:
        with path.open('rb') as stream:
            stream.seek(start)
            for line in stream:
                if HEADER.match(line) and len(line.split(b'\t',16))==17:
                    if current is not None:
                        yield current.finish()
                        current.close()
                    current = StreamingCapture(path,position,folder)
                if current is None:
                    if line.strip():
                        raise ValueError('原始记录之前存在未知内容')
                else:
                    current.write(line)
                position += len(line)
            if current is not None:
                yield current.finish()
    finally:
        if current is not None:
            current.close()


def legacy_rollup_item(item):
    return isinstance(item,dict) and set(item)=={'legacy_content'} and isinstance(item['legacy_content'],str)


def entries(stream, *, legacy_rollup=False):
    """已知聚合逐项解码；直接请求/回复保留完整正文，不投影到不存在的content。"""
    stream.seek(0)
    while True:
        first = stream.read(1)
        if not first or first not in b' \r\n\t':
            break
    stream.seek(0)
    if not first:
        return
    if first == b'[':
        iterator = ijson.items(stream,'item',use_float=True)
        try:
            item = next(iterator)
        except (StopIteration,ijson.JSONError):
            # 真实用户文本也可能以[IMPORTANT等方括号开头，不能仅凭首字符认作JSON。
            stream.seek(0)
        else:
            def recognized(value):
                return (isinstance(value,dict) and {'request_id','created_at','content'}<=set(value)
                        or legacy_rollup and legacy_rollup_item(value))
            if recognized(item):
                yield item,True
                for item in iterator:
                    if not recognized(item):
                        raise ValueError('聚合中混入未知结构，保留原件待核')
                    yield item,True
                return
            stream.seek(0)
    yield dict(content=stream.read().decode('utf-8')),False


def store_text(db, text):
    if text is None:
        return None,None
    if not isinstance(text,str):
        raise ValueError('来源正文不是字符串')
    raw=text.encode('utf-8')
    digest=hashlib.sha256(raw).hexdigest()
    db.execute('INSERT OR IGNORE INTO texts VALUES(?,?,?)',(digest,len(raw),zlib.compress(raw,1)))
    return digest,len(text)


def recover_legacy_rollup(item):
    """仅还原旧包装里完整保存的一条审计轮次，不借用外层或相邻轮次时间。"""
    try:
        values=json.loads(item['legacy_content'])
        if not isinstance(values,list) or len(values)!=1:return None
        entry=values[0]
        required={'request_id','created_at','content'}
        allowed=required|{'endpoint','method','model','status_code','truncated','duration_ms'}
        if not isinstance(entry,dict) or not required<=set(entry)<=allowed:return None
        if not all(isinstance(entry[k],str) for k in required) or not entry['request_id']:return None
        at=entry['created_at']
        if datetime.fromisoformat(at[:-1]+'+00:00' if at.endswith('Z') else at).tzinfo is None:return None
        if timestamp(at) is None:return None
        return entry
    except (ValueError,TypeError,KeyError):return None


def preserve_legacy_rollup(db, capture_id, side, index, item, *, recovered=False):
    # 不论能否还原，均独立保留包装原文及位置；缺少可信元数据的包装仍阻止正式封口。
    table='recovered_legacy_rollup' if recovered else 'unknown_legacy_rollup'
    db.execute(f"""CREATE TABLE IF NOT EXISTS {table} (
        capture_id INTEGER NOT NULL, side TEXT NOT NULL, entry_index INTEGER NOT NULL,
        content_sha256 TEXT NOT NULL, PRIMARY KEY(capture_id, side, entry_index))""")
    sha,_=store_text(db,item['legacy_content'])
    db.execute(f'INSERT INTO {table} VALUES(?,?,?,?)',(capture_id,side,index,sha))


def verified_checkpoint(db, path):
    """恢复前流式复核已提交的原始字节；只允许追加，不默默覆盖修订。"""
    offset = total = 0
    with path.open('rb') as stream:
        for start, length, expected in db.execute('SELECT offset,length,sha256 FROM captures WHERE source=? ORDER BY offset', (str(path.resolve()),)):
            if start != offset:raise ValueError('已提交来源偏移不连续')
            signature = hashlib.sha256()
            remaining = length
            while remaining:
                data = stream.read(min(65536, remaining))
                if not data:raise ValueError('原始文件被截短，须另建来源修订')
                signature.update(data); remaining -= len(data)
            if signature.hexdigest() != expected:raise ValueError('原始已提交内容发生修订，须另建来源版本')
            offset += length; total += 1
        if offset and path.stat().st_size > offset:
            stream.seek(offset-1)
            if stream.read(1) != b'\n':raise ValueError('追加来源未处于明确记录边界')
    return offset, total


def current_counts(db):
    counts = Counter(audit_captures=db.execute('SELECT count(*) FROM captures').fetchone()[0],
                     response_entries=db.execute('SELECT count(*) FROM responses').fetchone()[0],
                     requests=db.execute('SELECT count(*) FROM requests').fetchone()[0])
    for table in ('unknown_legacy_rollup','recovered_legacy_rollup'):
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(table,)).fetchone():
            for side,total in db.execute(f'SELECT side,count(*) FROM {table} GROUP BY side'):
                counts[table+':'+side]=total
    for field, prefix in [('content_shape','request_shape:'),('response_match','response_match:')]:
        for key, total in db.execute('SELECT '+field+',count(*) FROM requests GROUP BY '+field):counts[prefix+key] = total
    for key, condition in [('request_truncated','truncated=1'), ('missing_session','session_id IS NULL'),
                           ('no_response',"response_match='unmatched'")]:
        total = db.execute('SELECT count(*) FROM requests WHERE '+condition).fetchone()[0]
        if total:counts[key] = total
    for key, total in db.execute('SELECT j.value,count(*) FROM requests r,json_each(r.problems) j GROUP BY j.value'):
        counts[key] = total
    return counts


def build_index(original,database,output, *, resume=False):
    database.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    if database.exists() and not resume:
        raise ValueError('不覆盖已有来源索引；恢复与追加须显式使用resume')
    counts=Counter()
    started=time.monotonic()
    result=dict(version=VERSION,complete=False,files=[],counters={},
                limitation='索引保存原文及出现关系；未证明全量采集、本人归属或评分有效。')
    with tempfile.TemporaryDirectory(prefix='source-decode-',dir=database.parent) as temporary,closing(sqlite3.connect(database)) as db:
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if tables and not {'captures','requests','responses','texts'} <= tables:
            raise ValueError('已有数据库不是可恢复的完整来源索引')
        db.executescript('''
            PRAGMA journal_mode=WAL;
            PRAGMA cache_size=-16384;
            CREATE TABLE IF NOT EXISTS captures(id INTEGER PRIMARY KEY,user_id TEXT,audit_id TEXT,source TEXT,
                offset INTEGER,length INTEGER,sha256 TEXT,metadata TEXT);
            CREATE UNIQUE INDEX IF NOT EXISTS capture_location ON captures(source,offset);
            CREATE TABLE IF NOT EXISTS texts(sha256 TEXT PRIMARY KEY,bytes INTEGER,compressed BLOB);
            CREATE TABLE IF NOT EXISTS responses(id INTEGER PRIMARY KEY,capture_id INTEGER,entry_index INTEGER,
                request_id TEXT,at TEXT,content_sha256 TEXT,metadata TEXT);
            CREATE INDEX IF NOT EXISTS response_pair ON responses(capture_id,request_id);
            CREATE TABLE IF NOT EXISTS requests(id INTEGER PRIMARY KEY,capture_id INTEGER,user_id TEXT,request_id TEXT,
                session_id TEXT,at TEXT,at_epoch REAL,request_index INTEGER,response_indices TEXT,
                response_match TEXT,content_shape TEXT,content_chars INTEGER,content_sha256 TEXT,
                truncated INTEGER,problems TEXT);
            CREATE INDEX IF NOT EXISTS user_time ON requests(user_id,at_epoch);
            CREATE INDEX IF NOT EXISTS source_request ON requests(user_id,session_id,request_id);
            CREATE TABLE IF NOT EXISTS source_settings(key TEXT PRIMARY KEY,value TEXT NOT NULL);
        ''')
        identity = json.dumps(dict(version=VERSION,original=str(original.resolve())),sort_keys=True)
        prior = db.execute("SELECT value FROM source_settings WHERE key='identity'").fetchone()
        if prior and prior[0] != identity:raise ValueError('来源目录或解析版本不匹配')
        db.execute("INSERT OR IGNORE INTO source_settings VALUES('identity',?)", (identity,))
        paths = sorted(original.rglob('*.tsv'))
        missing = {r[0] for r in db.execute('SELECT DISTINCT source FROM captures')} - {str(p.resolve()) for p in paths}
        if missing:raise ValueError('已有来源文件缺失，不能当作正常无记录')
        counts = current_counts(db)
        result['initial_counters'] = dict(counts)
        for path in paths:
            offset, reused = verified_checkpoint(db, path) if resume else (0, 0)
            before=counts.copy()
            for capture in captures(path,temporary,offset):
                meta=capture.metadata
                cursor=db.execute('INSERT INTO captures(user_id,audit_id,source,offset,length,sha256,metadata) VALUES(?,?,?,?,?,?,?)',
                    (meta['user_id'],meta['id'],capture.path,capture.offset,capture.length,capture.signature.hexdigest(),json.dumps(meta,ensure_ascii=False)))
                capture_id=cursor.lastrowid
                counts['audit_captures']+=1
                # 正式采集合同保留会话ID和聚合计数，但未导出session_scope；
                # 不能用缺失字段拒绝真实聚合，也不将单次用户正文当作系统包装。
                legacy_rollup=int(meta['request_count'])>1 and bool(meta['session_id'])
                response_aggregate=False
                for index,(entry,aggregate) in enumerate(entries(capture.response,legacy_rollup=legacy_rollup)):
                    response_aggregate=aggregate
                    if aggregate and legacy_rollup_item(entry):
                        recovered=recover_legacy_rollup(entry)
                        preserve_legacy_rollup(db,capture_id,'response',index,entry,recovered=recovered is not None)
                        if recovered is None:
                            counts['unknown_legacy_rollup:response']+=1
                            continue
                        counts['recovered_legacy_rollup:response']+=1
                        entry=recovered
                    digest,_=store_text(db,entry['content'])
                    db.execute('INSERT INTO responses(capture_id,entry_index,request_id,at,content_sha256,metadata) VALUES(?,?,?,?,?,?)',
                        (capture_id,index,entry.get('request_id') if aggregate else meta['request_id'],
                         entry.get('created_at') if aggregate else meta['created_at'],digest,
                         json.dumps({k:v for k,v in entry.items() if k!='content'},ensure_ascii=False)))
                    counts['response_entries']+=1
                total=0
                for index,(entry,aggregate) in enumerate(entries(capture.request,legacy_rollup=legacy_rollup)):
                    total+=1
                    if aggregate and legacy_rollup_item(entry):
                        recovered=recover_legacy_rollup(entry)
                        preserve_legacy_rollup(db,capture_id,'request',index,entry,recovered=recovered is not None)
                        if recovered is None:
                            counts['unknown_legacy_rollup:request']+=1
                            continue
                        counts['recovered_legacy_rollup:request']+=1
                        entry=recovered
                    body=entry['content']
                    rid=entry.get('request_id') if aggregate else meta['request_id']
                    if not rid:
                        raise ValueError('请求条目缺ID')
                    at=entry.get('created_at') if aggregate else meta['created_at']
                    parsed=timestamp(at)
                    problems=[]
                    if parsed is None:
                        problems.append('request_time_unresolved')
                    if not aggregate and int(meta['request_count'])>1:
                        problems.append('aggregate_layout_unresolved')
                    paired=[r[0] for r in db.execute('SELECT entry_index FROM responses WHERE capture_id=? AND request_id=? ORDER BY entry_index',(capture_id,rid))]
                    match='request_id' if paired else 'unmatched'
                    if paired and not aggregate and not response_aggregate:
                        match='single_http_capture'
                    truncated=entry.get('truncated') if aggregate else meta['request_truncated']
                    if aggregate and meta['request_truncated'] and 'truncated' not in entry:
                        problems.append('aggregate_truncation_location_unknown')
                    digest,chars=store_text(db,body)
                    shape=content_shape(body)
                    db.execute('INSERT INTO requests(capture_id,user_id,request_id,session_id,at,at_epoch,request_index,response_indices,response_match,content_shape,content_chars,content_sha256,truncated,problems) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                        (capture_id,meta['user_id'],rid,meta['session_id'],at,parsed.timestamp() if parsed else None,index,
                         json.dumps(paired),match,shape,chars,digest,truncated,json.dumps(problems)))
                    counts['requests']+=1
                    counts['request_shape:'+shape]+=1
                    counts['response_match:'+match]+=1
                    if truncated:counts['request_truncated']+=1
                    if not meta['session_id']:counts['missing_session']+=1
                    if not paired:counts['no_response']+=1
                    for problem in problems:counts[problem]+=1
                if total==0:
                    counts['capture_without_request']+=1
                elif aggregate and total!=int(meta['request_count']):
                    counts['aggregate_count_mismatch']+=1
                    db.execute("UPDATE requests SET problems=json_insert(problems,'$[#]','aggregate_count_mismatch') WHERE capture_id=?",(capture_id,))
                if counts['audit_captures']%250==0:
                    db.commit()
            db.commit()
            added=dict(counts-before)
            result['files'].append(dict(file=path.name,counts=added,reused_captures=reused))
            result['counters']=dict(counts)
            save(output,result)
            print(json.dumps(dict(file=path.name,counts=added,reused_captures=reused),ensure_ascii=False),flush=True)
        result['unique_texts']=db.execute('SELECT count(*) FROM texts').fetchone()[0]
        result['unique_text_bytes']=db.execute('SELECT sum(bytes) FROM texts').fetchone()[0]
        result['empty_request_entries']=db.execute('SELECT count(*) FROM requests WHERE content_chars=0').fetchone()[0]
        result['empty_response_entries']=db.execute('SELECT count(*) FROM responses r JOIN texts t ON r.content_sha256=t.sha256 WHERE t.bytes=0').fetchone()[0]
        db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
    rss=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    result.update(complete=True,counters=dict(counts),elapsed_seconds=round(time.monotonic()-started,3),
                  maximum_rss_bytes=rss if sys.platform=='darwin' else rss*1024,database_bytes=database.stat().st_size)
    save(output,result)
