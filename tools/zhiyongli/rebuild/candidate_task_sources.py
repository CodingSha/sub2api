"""按冻结任务引用的请求关系盘点取证材料；不按模型摘要或检索词筛掉原文。"""
import json
import hashlib
from itertools import groupby
import re
import zlib

from .analysis import fields
from . import candidate_wire
from .timeline import digest


VERSION = 'zhiyongli-task-source-scope-20261209.2'


def build(evidence, task):
    refs = [*task['goal_refs'], *task['outcome_refs'],
            *(ref for fact in task['process'] for ref in fact['refs'])]
    anchors = {evidence._row(ref['event_id'])['id'] for ref in refs}
    requests = sorted({evidence._row(event)['request_row'] for event in anchors})
    submitted = {evidence._row(ref['event_id'])['id'] for fact in task['process']
                 if fact['subject'] == 'submitted_material' for ref in fact['refs']}
    selected = {}
    for offset in range(0, len(requests), 400):
        batch = requests[offset:offset+400]
        query = 'SELECT id FROM events WHERE active=1 AND request_row IN ('+','.join('?' for _ in batch)+')'
        for (event,) in evidence.db.execute(query, batch):
            if event not in evidence.allowed:
                continue
            row = evidence._row(event)
            if row['kind'] == 'tool_result' or row['protocol_role'] == 'tool' or event in submitted:
                # Evidence的r编号由冻结清单顺序生成，不依赖可更改的导航索引。
                selected[event] = (int(evidence.reverse[event][1:]), row)
    records = []
    for ordinal, row in sorted(selected.values(), key=lambda pair: pair[0]):
        header = evidence._header(row)
        records.append(dict(event_id=evidence.reverse[row['id']], body_sha256=row['body_sha256'],
                            chars=row['chars'], kind=row['kind'], restricted=header['restricted'],
                            context_only=evidence.allowed[row['id']].get('context_only', False),
                            external_source_candidate=not header['restricted'] and
                            (row['kind'] == 'tool_result' or row['id'] in submitted),
                            basis='explicit_submission' if row['id'] in submitted else 'captured_same_request_tool_context'))
    artifacts=[]
    for event in dict.fromkeys(evidence._row(ref['event_id'])['id'] for ref in task['outcome_refs']):
        row=evidence._row(event);header=evidence._header(row)
        candidate=not header['restricted'] and not header['requires_input_attribution'] and row['protocol_role']!='user' and row['kind'] not in {'tool_call','reasoning'}
        whitespace=[]
        if candidate and row['chars']:
            raw=zlib.decompress(evidence.db.execute('SELECT compressed FROM bodies WHERE sha256=?',(row['body_sha256'],)).fetchone()[0])
            if hashlib.sha256(raw).hexdigest()!=row['body_sha256']:raise ValueError('任务产物原文摘要不符')
            whitespace=[dict(start=m.start(),end=m.end(),runs=[[ord(c),len(list(parts))] for c,parts in groupby(m.group())])
                        for m in re.finditer(r'\s+',raw.decode())]
        artifacts.append(dict(event_id=evidence.reverse[event],body_sha256=row['body_sha256'],chars=row['chars'],kind=row['kind'],
                              restricted=header['restricted'],artifact_candidate=candidate,whitespace_windows=whitespace))
    result = dict(version=VERSION, manifest_sha256=digest(evidence.manifest), task_sha256=digest(task),
                  records=records, artifacts=artifacts, anchor_event_ids=sorted(evidence.reverse[event] for event in anchors),
                  scope_kind='captured_request_tool_context_and_explicit_submissions',
                  limitation='请求关联仅用于完整交付已捕获材料，不证明同任务、适用、权威或本期新增行为；'
                             '不覆盖未采集资料或任务引用之外的其他请求，其他已发现来源仍须另核。')
    result['sha256'] = digest(result)
    return result


def requirements(scope):
    rows={row['event_id']:row for row in [*scope['records'],*(row for row in scope['artifacts'] if row['artifact_candidate'])]}
    return [dict(event_id=row['event_id'], start=0, end=row['chars']) for row in rows.values() if row['chars'] and not row['restricted']]


def require_delivered(evidence, task, expected=None):
    """来源范围由原事件重新推导；生成工具结果不等于已经交付给模型。"""
    from .candidate_review import missing_sources
    scope = build(evidence, task)
    if expected is not None and scope != expected:
        raise ValueError('任务材料范围与冻结选材不一致，不能改绑或忽略新增来源')
    missing = missing_sources(evidence, requirements(scope))
    if missing:
        raise ValueError('任务捕获范围内材料尚未完整进入当前模型上下文；先read_task_claim_sources从cursor=0按续页读完；'
                         '不能只用摘要中的几条引用代表全部材料；待交付记录数='+str(len(missing)))
    return scope


def overview(evidence, task, args):
    """交付捕获来源及同请求、同Call ID调用的原文首尾，不推断执行或内容成立。"""
    fields(args, ('cursor', 'expected_scope_sha256'))
    scope=build(evidence,task);cursor=args['cursor']
    if (type(cursor) is not int or cursor<0 or args['expected_scope_sha256']!=scope['sha256']
            and (cursor!=0 or args['expected_scope_sha256'] is not None)):
        raise ValueError('来源概览续页须绑定原范围摘要，首次从cursor=0开始')
    sources=[evidence._row(row['event_id']) for row in scope['records']]
    requests=sorted({row['request_row'] for row in sources});calls={}
    for offset in range(0,len(requests),400):
        batch=requests[offset:offset+400]
        query="SELECT id,request_row,call_id FROM events WHERE active=1 AND kind='tool_call' AND request_row IN ("+','.join('?' for _ in batch)+')'
        for event,request,call_id in evidence.db.execute(query,batch):
            if event in evidence.allowed and call_id:
                calls.setdefault((request,call_id),[]).append(evidence.reverse[event])
    entries=[]
    from .candidate_task_responses import candidates as response_candidates
    for response in response_candidates(evidence, task):
        entries.append(dict(response, role='task_response_candidate'))
    for source,row in zip(scope['records'],sources):
        entries.append(dict(role='captured_source',event_id=source['event_id'],source=source))
        if row['call_id']:
            for alias in sorted(calls.get((row['request_row'],row['call_id']),[]),key=lambda alias:int(alias[1:])):
                entries.append(dict(role='call_context',event_id=alias,source_event_id=source['event_id'],
                    relation='same_request_and_call_id'))
    if cursor>len(entries) or cursor==len(entries) and cursor!=0:
        raise ValueError('来源概览游标越界')
    result=dict(scope_sha256=scope['sha256'],overview_version='zhiyongli-task-source-overview-20261209.1',
                entries=[],records=[],total_entries=len(entries),source_records=len(scope['records']),
                next_cursor=None,limitation='仅交付已捕获来源及明确同请求、同Call ID调用的原文首尾；'
                '未交付中段仍未读。调用与回执关联不证明成功、实际读取正文或独立来源支持；'
                '生成/写入/交付回执不替代文件正文，调用参数中的产物不能证明其外部结论。'
                '未捕获调用、正文或资料不证明现实中没有发生，必要结论保留未知；按疑点补读，不要求穷尽全文。')
    for index,entry in enumerate(entries[cursor:],cursor):
        row=evidence._row(entry['event_id']);header=evidence._header(row);pieces=[]
        if row['chars'] and not header['restricted']:
            windows=[(0,row['chars'])] if row['chars']<=700 else [(0,350),(row['chars']-350,350)]
            pieces=[evidence.read(entry['event_id'],start,size) for start,size in windows]
        view=dict(entry,metadata_ref=dict(event_id=entry['event_id'],observation='occurrence'),
                  chars=row['chars'],restricted=header['restricted'],
                  context_only=evidence.allowed[row['id']].get('context_only',False),
                  full_text_in_overview=bool(pieces) and pieces[0]['start']==0 and pieces[-1]['end']==row['chars']
                      and sum(piece['end']-piece['start'] for piece in pieces)==row['chars'])
        candidate=dict(result,entries=result['entries']+[view],records=result['records']+pieces,
                       next_cursor=index+1 if index+1<len(entries) else None)
        measured=dict(candidate,delivery_context=digest(str(evidence.directory.resolve())))
        if len(json.dumps(candidate_wire.encode(measured),ensure_ascii=False).encode())>22000:
            if not result['entries']:raise ValueError('单个来源概览超出容量，保持技术待完成')
            break
        result=candidate
    return result


def page(evidence, task, args):
    fields(args, ('cursor', 'expected_scope_sha256'))
    scope = build(evidence, task)
    cursor = args['cursor']
    if (type(cursor) is not int or cursor < 0 or args['expected_scope_sha256'] != scope['sha256']
            and (cursor != 0 or args['expected_scope_sha256'] is not None)):
        raise ValueError('任务材料续页须绑定原范围摘要；任务或冻结范围变化后从cursor=0重新读取')
    catalog={row['event_id']:row for row in [*scope['records'],*(row for row in scope['artifacts'] if row['artifact_candidate'])]}
    readable = [row for row in catalog.values() if row['chars'] and not row['restricted']]
    total_chars = sum(row['chars'] for row in readable)
    if cursor > total_chars or cursor == total_chars and cursor != 0:
        raise ValueError('任务材料游标越界')
    result = dict(records=[], scope_sha256=scope['sha256'], source_scope_version=VERSION,
                  scope_kind=scope['scope_kind'], source_records=len(scope['records']),
                  empty_source_records=sum(row['chars'] == 0 for row in scope['records']),
                  artifact_records=len(scope['artifacts']),
                  restricted_records=sum(row['restricted'] for row in scope['records']),
                  source_chars=total_chars, offset_unit='unicode_codepoints_in_frozen_source_order',
                  next_cursor=None, limitation=scope['limitation'])
    base = 0
    for row in readable:
        if cursor >= base+row['chars']:
            base += row['chars']
            continue
        start = max(0, cursor-base)
        while start < row['chars']:
            wanted = min(2000, row['chars']-start)
            while True:
                record = evidence.read(row['event_id'], start, wanted)
                if record['start'] != start or not start < record['end'] <= start+wanted:
                    raise ValueError('原文读取未推进有效窗口，不能跳读或冒称完整交付')
                candidate = dict(result, records=[*result['records'], record],
                                 next_cursor=base+record['end'] if base+record['end'] < total_chars else None)
                # record_read还会附加当前交付身份，容量须一并计算。
                measured = dict(candidate, delivery_context=digest(str(evidence.directory.resolve())))
                if len(json.dumps(candidate_wire.encode(measured), ensure_ascii=False).encode()) <= 22000:
                    break
                if result['records']:
                    return result
                if wanted == 1:
                    raise ValueError('单一任务来源窗口超出交付容量，保持技术待完成')
                wanted = max(1, wanted//2)
            result = candidate
            # Evidence.read自身可能为容量缩短窗口，只按实际交付终点推进。
            start = record['end']
        base += row['chars']
    return result
