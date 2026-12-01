"""将已授权导出还原到本机隔离审计库，验收正式采集SQL；禁止连接非本机库。"""
import argparse
import json
from pathlib import Path
import sqlite3
import tempfile
from urllib.parse import urlparse

import psycopg

from .stream_source import StreamingCapture
from .inventory import save


def load(config_path,source_path,people_path,output):
    config=json.loads(config_path.read_text());parsed=urlparse(config['dsn'])
    if parsed.hostname!='127.0.0.1' or parsed.path!='/zhiyongli_rebuild_test' or parsed.port!=55429:
        raise ValueError('仅允许本任务在127.0.0.1:55429的隔离验收数据库')
    people=json.loads(people_path.read_text())['accounts']
    columns=['id','request_id','session_id','request_count','user_id','api_key_id','platform','endpoint','method',
        'model','status_code','request_body','response_body','request_truncated','response_truncated','created_at','updated_at','user_agent']
    source=sqlite3.connect(source_path.resolve().as_uri()+'?mode=ro',uri=True);source.row_factory=sqlite3.Row
    latest_captures=dict(source.execute('SELECT capture_id,max(at_epoch) FROM requests GROUP BY capture_id'))
    with psycopg.connect(config['dsn'],autocommit=True) as db,tempfile.TemporaryDirectory(dir=output.parent) as temporary:
        db.execute('CREATE SCHEMA IF NOT EXISTS zy_accept_source')
        db.execute('SET search_path=zy_accept_source')
        db.execute('''CREATE TABLE IF NOT EXISTS users(id bigint PRIMARY KEY,email text,deleted_at timestamptz);
            CREATE TABLE IF NOT EXISTS audit_whitelist_users(user_id bigint PRIMARY KEY);
            CREATE TABLE IF NOT EXISTS llm_audit_logs(id bigint PRIMARY KEY,request_id text,session_id text,
            request_count integer,user_id bigint,api_key_id bigint,platform text,endpoint text,method text,model text,
            status_code integer,request_body text,response_body text,request_truncated boolean,response_truncated boolean,
            created_at timestamptz,updated_at timestamptz,user_agent text);
            CREATE INDEX IF NOT EXISTS audit_person_time ON llm_audit_logs(user_id,updated_at);
            CREATE INDEX IF NOT EXISTS audit_person_session ON llm_audit_logs(user_id,session_id);
            CREATE TABLE IF NOT EXISTS fixture_captures(id bigint PRIMARY KEY,sha text)''')
        for uid,person in people.items():db.execute('INSERT INTO users(id,email) VALUES(%s,%s) ON CONFLICT(id) DO UPDATE SET email=excluded.email',(int(uid),person['user_email']))
        existing=dict(db.execute('SELECT id,sha FROM fixture_captures').fetchall())
        count=reused=0
        for row in source.execute('SELECT * FROM captures ORDER BY id'):
            if row['user_id'] not in people:continue
            if existing.get(row['id'])==row['sha256']:reused+=1;continue
            capture=StreamingCapture(Path(row['source']),row['offset'],temporary)
            try:
                with Path(row['source']).open('rb') as handle:
                    handle.seek(row['offset']);remaining=row['length']
                    while remaining:
                        chunk=handle.read(min(262144,remaining))
                        if not chunk:raise ValueError('导出原件被截短')
                        capture.write(chunk);remaining-=len(chunk)
                capture.finish()
                if capture.signature.hexdigest()!=row['sha256']:raise ValueError('导出原件SHA不符')
                meta=dict(capture.metadata)
                meta['request_body']=capture.request.read().decode();meta['response_body']=capture.response.read().decode()
                # 导出未提供原updated_at；夹具以该聚合最后一条已知请求时刻模拟修订时间，仅用于验证SQL采集。
                latest=latest_captures.get(row['id'])
                from datetime import datetime,timezone
                meta['updated_at']=datetime.fromtimestamp(latest,timezone.utc).isoformat() if latest else meta['created_at']
                for key in ['id','request_count','user_id','api_key_id','status_code']:
                    meta[key]=int(meta[key]) if meta.get(key) is not None else None
                values=[meta.get(key) for key in columns]
                with db.transaction():
                    db.execute('INSERT INTO llm_audit_logs('+','.join(columns)+') VALUES('+','.join(['%s']*len(columns))+') ON CONFLICT(id) DO UPDATE SET '+','.join(key+'=excluded.'+key for key in columns if key!='id'),values)
                    db.execute('INSERT INTO fixture_captures VALUES(%s,%s) ON CONFLICT(id) DO UPDATE SET sha=excluded.sha',(row['id'],row['sha256']))
                count+=1
                if count%1000==0:print(json.dumps(dict(loaded=count,reused=reused)),flush=True)
            finally:capture.close()
        total=db.execute('SELECT count(*) FROM llm_audit_logs').fetchone()[0]
        save(output,dict(state='ready',loaded=count,reused=reused,source_rows=total,users=len(people),
            updated_at_basis='fixture_last_known_request',production_touched=False))
        print(json.dumps(dict(state='ready',source_rows=total,users=len(people))),flush=True)
    source.close()


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for key in ['config','source','people','output']:parser.add_argument('--'+key,type=Path,required=True)
    args=parser.parse_args();args.output.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    load(args.config,args.source,args.people,args.output)
