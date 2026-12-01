"""按完全相同的来源正文与声明背景建立用途导航组；不合并任务或本人行为。"""
import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import time

from .inventory import save,timestamp
from .projection import open_timeline,identity
from .timeline import digest,source_flag


VERSION='zhiyongli-source-navigation-20261128.1'


def group_sources(rows,namespace):
    """同人且正文、声明背景和来源形态均相同时，才可复用文本用途导航。"""
    groups={};framings={};current=[];last=None;seen=set()
    def finish():
        if not current:return
        framing=[row for row in current if row['protocol_role'] in {'system','developer'}]
        # 有序内容签名只表示同一声明，不证明谁发起、内文是否当前或已被阅读。
        framing_signature=digest([(row['protocol_role'],row['body_sha256']) for row in framing]) if framing else None
        framing_key=(current[0]['user_id'],framing_signature)
        inputs=[row for row in current if row['actor_class']=='candidate_user' or row['kind']=='opaque']
        if framing and inputs:
            entry=framings.setdefault(framing_key,dict(user_id=framing_key[0],signature=framing_signature,
                representative_event_ids=[row['id'] for row in framing],input_event_ids=[]))
            entry['input_event_ids'].extend(row['id'] for row in inputs)
        for row in inputs:
            meta=json.loads(row['metadata'])
            profile=dict(protocol_role=row['protocol_role'],kind=row['kind'],placement=row['placement'],
                representation=meta['representation'],truncated=source_flag(meta['truncated']),
                issues=meta['source_problems']+meta['issues'])
            key=digest([VERSION,namespace,row['user_id'],row['body_sha256'],profile,framing_signature])
            entry=groups.setdefault(key,dict(group_id=key,user_id=row['user_id'],body_sha256=row['body_sha256'],
                profile=profile,framing_signature=framing_signature,members=[]))
            entry['members'].append(dict(event_id=row['id'],request_row=row['request_row'],revision=row['revision'],
                session_id=row['session_id'],captured_at=row['captured_at']))
    for row in rows:
        if row['side']!='request':raise ValueError('用途导航只接收请求侧来源')
        if last is not None and row['request_row']!=last:
            finish();current=[]
            if row['request_row'] in seen:raise ValueError('来源请求未连续排列，不能遗漏其声明背景')
        if current and row['user_id']!=current[0]['user_id']:raise ValueError('同一来源请求不能跨人')
        seen.add(row['request_row']);last=row['request_row'];current.append(row)
    finish()
    return list(groups.values()),list(framings.values())


def build(timeline,source,output,*,start,end,excluded_service_key_ids,excluded_user_ids):
    a,b=timestamp(start),timestamp(end)
    if a is None or b is None or a>=b:raise ValueError('导航范围须为明确带时区的有效起止时间')
    if not excluded_service_key_ids or any(type(key) is not int or key<=0 for key in excluded_service_key_ids+excluded_user_ids):
        raise ValueError('须明确服务Key和账户排除范围')
    began=time.monotonic()
    with closing(open_timeline(timeline)) as db:
        db.row_factory=sqlite3.Row;timeline_identity=identity(db)
        if timeline_identity['source']!=str(source.resolve()):raise ValueError('导航来源索引身份不匹配')
        db.execute('ATTACH DATABASE ? AS origin',(source.resolve().as_uri()+'?mode=ro',))
        excluded={str(value) for value in excluded_user_ids};keys=set(excluded_service_key_ids)
        query="""SELECT e.*,CAST(json_extract(c.metadata,'$.api_key_id') AS INTEGER) AS api_key_id
            FROM events e JOIN origin.captures c ON c.id=e.capture_id WHERE e.active=1 AND e.side='request'
            AND e.at_epoch>=? AND e.at_epoch<? AND (e.actor_class='candidate_user' OR e.kind='opaque'
                OR e.protocol_role IN ('system','developer')) ORDER BY e.request_row,e.position"""
        rows=(dict(row) for row in db.execute(query,(a.timestamp(),b.timestamp()))
              if row['user_id'] not in excluded and row['api_key_id'] not in keys)
        groups,framings=group_sources(rows,digest(timeline_identity))
    value=dict(version=VERSION,timeline=str(timeline.resolve()),timeline_identity_sha256=digest(timeline_identity),
        start=start,end=end,excluded_service_key_ids=excluded_service_key_ids,excluded_user_ids=excluded_user_ids,
        input_occurrences=sum(len(row['members']) for row in groups),purpose_groups=groups,declared_framing_groups=framings,
        elapsed_seconds=round(time.monotonic()-began,3),
        limitation='分组仅是文本用途的候选复用范围；各次出现仍保留，不表示相同行为或任务，也不证明已读、本人归属、评分覆盖或可排除。背景相同不能代替检查各输入，依赖前史的短句须逐次关联背景。')
    value['sha256']=digest({key:item for key,item in value.items() if key!='elapsed_seconds'})
    save(output,value);return value


def annotate_declarations(navigation_path,declaration_cases,output):
    """绑定相同声明的独立阅读回执；不把未读内文转成已核用途或本人行为。"""
    from .routing import declaration_index,allowed_purposes
    navigation=json.loads(navigation_path.read_text())
    if navigation['sha256']!=digest({key:value for key,value in navigation.items() if key not in {'sha256','elapsed_seconds'}}):
        raise ValueError('来源导航签名不符')
    labels,sources=declaration_index(declaration_cases);annotations=[]
    with closing(open_timeline(Path(navigation['timeline']))) as db:
        if digest(identity(db))!=navigation['timeline_identity_sha256']:raise ValueError('导航来源身份已变化')
        for group in navigation['declared_framing_groups']:
            operations=[];framing=[];missing=[]
            for event_id in group['representative_event_ids']:
                row=db.execute('SELECT protocol_role,body_sha256,user_id,active FROM events WHERE id=?',(event_id,)).fetchone()
                if row is None or row[2]!=group['user_id'] or not row[3] or row[0] not in {'system','developer'}:
                    raise ValueError('导航声明来源失效、跨人或角色不符')
                framing.append((row[0],row[1]));label=labels.get((row[2],row[0],row[1]))
                if label:operations.append(dict(event_id=event_id,**label))
                else:missing.append(event_id)
            if digest(framing)!=group['signature']:raise ValueError('导航声明正文签名不符')
            annotations.append(dict(user_id=group['user_id'],signature=group['signature'],
                status='pending' if missing else 'unresolved' if any(r['purpose']=='unresolved' for r in operations) else 'declared',
                declared_operations=operations,missing_declarations=missing,allowed_input_purposes=allowed_purposes(operations),
                input_occurrences=len(group['input_event_ids']),inner_inputs_reviewed=False))
    value=dict(version=VERSION,scope='declared_operation_annotations',navigation_sha256=navigation['sha256'],
        declaration_sources=sources,groups=annotations,
        pending_groups=sum(row['status']=='pending' for row in annotations),
        unresolved_groups=sum(row['status']=='unresolved' for row in annotations),
        limitation='只复用相同system/developer声明文本的操作解释；内层正文、各次归属和评分仍未因此审核，不能据此直接删除、排除个人或计分。')
    value['sha256']=digest(value);save(output,value);return value


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('timeline','source','output'):parser.add_argument('--'+name,type=Path,required=True)
    for name in ('start','end'):parser.add_argument('--'+name,required=True)
    parser.add_argument('--excluded-service-key-ids',type=int,nargs='+',required=True)
    parser.add_argument('--excluded-user-ids',type=int,nargs='*',required=True)
    args=parser.parse_args();value=build(args.timeline,args.source,args.output,start=args.start,end=args.end,
        excluded_service_key_ids=args.excluded_service_key_ids,excluded_user_ids=args.excluded_user_ids)
    print(json.dumps(dict(input_occurrences=value['input_occurrences'],purpose_groups=len(value['purpose_groups']),
        declared_framing_groups=len(value['declared_framing_groups']),elapsed_seconds=value['elapsed_seconds'])))


if __name__=='__main__':main()
