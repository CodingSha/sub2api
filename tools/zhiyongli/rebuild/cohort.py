"""为全量来源生成有界取证分区；分区不是任务，候选输入也不等于本人行为。"""
import argparse
from contextlib import closing
from datetime import datetime,timedelta,timezone
import json
from pathlib import Path
import sqlite3
import time

from .inventory import save,timestamp
from .timeline import digest
from .projection import open_timeline


VERSION='zhiyongli-source-partitions-20261128.1'
ZONE=timezone(timedelta(hours=8))


def partitions(rows,*,namespace,max_inputs,max_input_chars,max_requests):
    """只根据明确来源关系与容量分区，保留每个请求和原修订；不做任务/人员判断。"""
    if any(type(n) is not int or n<=0 for n in (max_inputs,max_input_chars,max_requests)):
        raise ValueError('分区容量须为明确正整数')
    current=None;previous={}
    def finish():
        if current is None:return None
        current['oversized_input']=current['candidate_chars']>max_input_chars or current['candidate_inputs']>max_inputs
        key=(current['user_id'],current['week_start'],current['session_id'])
        current['predecessor_partition_id']=previous.get(key) if current['session_id'] is not None else None
        current['partition_id']=digest([namespace,current])
        previous[key]=current['partition_id']
        return current
    for row in rows:
        local=datetime.fromtimestamp(row['at_epoch'],ZONE)
        week=(local.date()-timedelta(days=local.weekday())).isoformat()
        # 无会话只能按当天有界装箱，不能伪造共同任务或前后继会话关系。
        key=(row['user_id'],row['session_id'],week,local.date().isoformat() if row['session_id'] is None else None)
        full=current is not None and (len(current['requests'])>=max_requests
            or current['candidate_inputs']+row['candidate_inputs']>max_inputs
            or current['candidate_chars']+row['candidate_chars']>max_input_chars)
        if current is not None and (key!=active_key or full):
            yield finish();current=None
        if current is None:
            active_key=key
            current=dict(user_id=row['user_id'],session_id=row['session_id'],week_start=week,
                grouping='session_source' if row['session_id'] is not None else 'same_day_sources_only',
                first_capture_epoch=row['at_epoch'],last_capture_epoch=row['at_epoch'],requests=[],
                candidate_inputs=0,candidate_chars=0,event_count=0,truncated_requests=0,unmatched_responses=0)
        current['requests'].append(dict(request_row=row['request_row'],revision=row['revision']))
        current['last_capture_epoch']=row['at_epoch']
        for key in ('candidate_inputs','candidate_chars','event_count','truncated_requests','unmatched_responses'):
            current[key]+=row[key]
    if current is not None:yield finish()


def plan(timeline,source,output,*,start,end,excluded_service_key_ids,excluded_user_ids,
         max_inputs,max_input_chars,max_requests):
    a,b=timestamp(start),timestamp(end)
    if a is None or b is None or a>=b:raise ValueError('来源范围须为带时区的有效起止时间')
    if not isinstance(excluded_service_key_ids,list) or not isinstance(excluded_user_ids,list) or not excluded_service_key_ids or any(type(n) is not int or n<=0 for n in excluded_service_key_ids+excluded_user_ids):
        raise ValueError('排除范围须为明确的服务Key及正整数账户ID')
    if len(set(excluded_service_key_ids))!=len(excluded_service_key_ids) or len(set(excluded_user_ids))!=len(excluded_user_ids):
        raise ValueError('排除范围不能含重复ID')
    began=time.monotonic();summary={};jobs=[];seen=set()
    with closing(open_timeline(timeline)) as db:
        db.row_factory=sqlite3.Row
        identity=json.loads(db.execute("SELECT value FROM settings WHERE key='identity'").fetchone()[0])
        if identity['source']!=str(source.resolve()):raise ValueError('时间线与来源索引身份不符')
        db.execute('ATTACH DATABASE ? AS origin',('file:'+str(source.resolve())+'?mode=ro',))
        bounds=(a.timestamp(),b.timestamp())
        raw=db.execute('SELECT count(*) FROM origin.requests WHERE at_epoch>=? AND at_epoch<?',bounds).fetchone()[0]
        unknown_time=db.execute('SELECT count(*) FROM origin.requests WHERE at_epoch IS NULL').fetchone()[0]
        excluded=dict(accounts=0,service_requests=0);excluded_accounts={str(n) for n in excluded_user_ids}
        def rows():
            query='''WITH stats AS (
                SELECT e.request_row,count(*) AS event_count,
                sum(CASE WHEN e.actor_class='candidate_user' OR (e.side='request' AND e.kind='opaque') THEN 1 ELSE 0 END) AS candidate_inputs,
                sum(CASE WHEN e.actor_class='candidate_user' OR (e.side='request' AND e.kind='opaque') THEN
                    coalesce((SELECT b.chars FROM bodies b WHERE b.sha256=e.body_sha256),0) ELSE 0 END) AS candidate_chars
                FROM events e WHERE e.active=1 GROUP BY e.request_row)
                SELECT r.id AS request_row,r.user_id,r.session_id,r.at_epoch,p.revision,
                    CAST(json_extract(c.metadata,'$.api_key_id') AS INTEGER) AS api_key_id,
                    coalesce(s.candidate_inputs,0) AS candidate_inputs,coalesce(s.candidate_chars,0) AS candidate_chars,
                    coalesce(s.event_count,0) AS event_count,r.truncated AS truncated_requests,
                    CASE WHEN r.response_match='unmatched' THEN 1 ELSE 0 END AS unmatched_responses
                FROM origin.requests r JOIN origin.captures c ON c.id=r.capture_id
                LEFT JOIN processed p ON p.request_row=r.id LEFT JOIN stats s ON s.request_row=r.id
                WHERE r.at_epoch>=? AND r.at_epoch<? ORDER BY r.user_id,r.session_id,r.at_epoch,r.id'''
            for row in db.execute(query,bounds):
                if row['user_id'] in excluded_accounts:excluded['accounts']+=1;continue
                if row['api_key_id'] in excluded_service_key_ids:excluded['service_requests']+=1;continue
                if row['revision'] is None:raise ValueError('来源请求尚未建入时间线，不能生成完整取证队列')
                yield dict(row)
        for job in partitions(rows(),namespace=digest(identity),max_inputs=max_inputs,max_input_chars=max_input_chars,max_requests=max_requests):
            ids={row['request_row'] for row in job['requests']}
            if ids&seen or len(ids)!=len(job['requests']):raise ValueError('来源分区重复，不能重复派单')
            seen|=ids;jobs.append(job)
            key=(job['user_id'],job['week_start'])
            group=summary.setdefault(key,dict(user_id=key[0],week_start=key[1],partitions=0,requests=0,
                candidate_inputs=0,candidate_chars=0,oversized_partitions=0,no_session_partitions=0))
            group['partitions']+=1;group['requests']+=len(ids)
            group['candidate_inputs']+=job['candidate_inputs'];group['candidate_chars']+=job['candidate_chars']
            group['oversized_partitions']+=job['oversized_input'];group['no_session_partitions']+=job['session_id'] is None
        if len(seen)+sum(excluded.values())!=raw:raise ValueError('分区与明确排除项未覆盖全部期内来源请求')
    value=dict(version=VERSION,scope_kind='study_batch',start=start,end=end,source=str(source.resolve()),
        timeline=str(timeline.resolve()),timeline_identity_sha256=digest(identity),
        excluded_service_key_ids=excluded_service_key_ids,excluded_user_ids=excluded_user_ids,
        limits=dict(max_candidate_inputs=max_inputs,max_candidate_chars=max_input_chars,max_requests=max_requests),
        raw_requests=raw,partitioned_requests=len(seen),excluded_requests=excluded,unresolved_time_requests=unknown_time,
        users=len({job['user_id'] for job in jobs}),partitions=jobs,weekly_summary=list(summary.values()),
        elapsed_seconds=round(time.monotonic()-began,3),
        limitation='全部来源仅按容量分区，未做行为、任务或个人资格判定；会话和同日装箱均不是任务。候选出现不能当本人行为次数。跨分区任务关联、活跃白名单核对及模型容量仍待验证。')
    value['sha256']=digest({k:v for k,v in value.items() if k!='elapsed_seconds'})
    save(output,value)
    return value


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for key in ('timeline','source','output'):parser.add_argument('--'+key,type=Path,required=True)
    for key in ('start','end'):parser.add_argument('--'+key,required=True)
    parser.add_argument('--excluded-service-key-ids',type=int,nargs='+',required=True)
    parser.add_argument('--excluded-user-ids',type=int,nargs='*',required=True)
    parser.add_argument('--max-inputs',type=int,required=True)
    parser.add_argument('--max-input-chars',type=int,required=True)
    parser.add_argument('--max-requests',type=int,required=True)
    args=parser.parse_args();value=plan(args.timeline,args.source,args.output,start=args.start,end=args.end,
        excluded_service_key_ids=args.excluded_service_key_ids,excluded_user_ids=args.excluded_user_ids,
        max_inputs=args.max_inputs,max_input_chars=args.max_input_chars,max_requests=args.max_requests)
    print(json.dumps({k:value[k] for k in ('users','raw_requests','partitioned_requests','excluded_requests','elapsed_seconds')}
                     | dict(partitions=len(value['partitions'])),ensure_ascii=False))


if __name__=='__main__':main()
