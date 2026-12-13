"""核对产物载荷与执行回执的来源关系，不自动判断成功或内容正确。"""
from copy import deepcopy
from .analysis import fields,text
from .candidate_review import missing_sources
from .timeline import digest


VERSION='zhiyongli-construction-source-link-20261209.1'


def link(evidence,task,payload_refs,receipt_refs):
    """返回已交付的联合来源证明；不改变事实、断言或任何分数。"""
    if any(not isinstance(refs,list) or not 1<=len(refs)<=3 for refs in (payload_refs,receipt_refs)):
        raise ValueError('产物载荷及执行回执各须1至3个明确原文引用')
    task_events={evidence.cite(ref)['event_id'] for fact in task['process'] for ref in fact['refs']}
    payloads={};receipts={};required=[]
    for refs,kind,target in [(payload_refs,'tool_call',payloads),(receipt_refs,'tool_result',receipts)]:
        for ref in refs:
            proof=evidence.cite(ref);row=evidence._row(ref['event_id']);header=evidence._header(row)
            if (row['kind']!=kind or header['restricted'] or header['requires_input_attribution'] or header.get('protocol_role')=='user'
                    or evidence.allowed[row['id']].get('context_only') or not proof.get('quote')):
                raise ValueError('联合证据须为本期已读工具调用与真实回执，不能使用本人输入、背景或元数据代替')
            if kind=='tool_result' and row['id'] not in task_events:
                raise ValueError('执行回执未绑定当前已核任务，不借其他任务认可产物')
            if not row['call_id']:
                raise ValueError('没有明确Call ID，不能推断载荷与回执对应')
            target[row['id']]=row
            required.append(dict(event_id=proof['record_alias'],start=proof['start'],end=proof['end']))
            start=0 if kind=='tool_call' else max(0,row['chars']-600)
            required.append(dict(event_id=evidence.reverse[row['id']],start=start,
                                 end=min(350,row['chars']) if kind=='tool_call' else row['chars']))
    pairs=[];used=set()
    for event,payload in payloads.items():
        matched=[]
        for result,receipt in receipts.items():
            same_request=payload['request_row']==receipt['request_row']
            same_session=bool(payload['session_id']) and payload['session_id']==receipt['session_id']
            if payload['call_id']==receipt['call_id'] and (same_request or same_session):
                matched.append(receipt);used.add(result)
        if not matched:raise ValueError('产物载荷没有当前任务同Call ID且同请求或同会话的回执')
        for receipt in matched:
            pairs.append(dict(payload_event_id=evidence.reverse[event],receipt_event_id=evidence.reverse[receipt['id']],
                call_id=payload['call_id'],relation='same_request_and_call_id' if payload['request_row']==receipt['request_row'] else 'same_session_and_call_id',
                payload_body_sha256=payload['body_sha256'],receipt_body_sha256=receipt['body_sha256']))
    if used!=set(receipts):raise ValueError('联合证据包含未对应当前产物载荷的其他回执')
    required=list({digest(row):row for row in required}.values())
    if missing_sources(evidence,required):
        raise ValueError('载荷原文、调用头部及回执终态须在当前会话实际交付')
    result=dict(version=VERSION,task_sha256=digest(task),manifest_sha256=digest(evidence.manifest),
        payload_refs=deepcopy(payload_refs),receipt_refs=deepcopy(receipt_refs),pairs=pairs,required_sources=required,
        execution_success_verified=False,artifact_content_verified=False,score_changes_allowed=False,
        limitation='只证明已捕获载荷与回执的明确关联；调用不等于成功，回执失败或未知不能证明产物生成，'
                   '成功回执也不自动证明载荷是实际产物正文或其中外部事实正确；仍须模型核对操作语义、对象和实际结果。')
    result['sha256']=digest(result)
    return result


def validate(evidence,task,claim):
    """模型判断操作语义；结构与元数据逐项核对，不按工具名字猜产物。"""
    value=claim['construction']
    fields(value,('receipt_refs','metadata_refs','payload_status','execution_status','explanation'))
    if value['payload_status'] not in {'literal_artifact_content','instructions_or_unknown'} or value['execution_status'] not in {'confirmed_success','failed_or_unknown'}:
        raise ValueError('构造产物的载荷性质和执行判断未登记')
    text(value['explanation'],700)
    proof=link(evidence,task,claim['artifact_refs'],value['receipt_refs'])
    expected={pair[key] for pair in proof['pairs'] for key in ('payload_event_id','receipt_event_id')}
    refs=value['metadata_refs'];actual=set()
    if not isinstance(refs,list) or not 2<=len(refs)<=6:raise ValueError('构造产物须引用载荷和回执各自的occurrence元数据')
    for ref in refs:
        if not isinstance(ref,dict) or set(ref)!={'event_id','observation'} or ref['observation']!='occurrence':
            raise ValueError('构造来源元数据只接受明确occurrence引用，不接受自填Call ID')
        meta=evidence.cite(ref);alias=meta['record_alias']
        if alias not in expected or alias in actual or 'metadata' not in meta:
            raise ValueError('构造产物元数据缺失、重复或超出已关联来源')
        actual.add(alias)
    if actual!=expected:raise ValueError('构造产物缺少载荷或执行回执的真实元数据')
    confirmed=value['payload_status']=='literal_artifact_content' and value['execution_status']=='confirmed_success'
    if claim.get('content_kind')!='assertion' or any(not isinstance(part,dict) or part.get('kind')!='artifact' for part in claim['parts']):
        raise ValueError('构造载荷只核产物属性，不以写入回执自证外部事实或隐藏为上下文')
    if not confirmed and any(part.get('relation')!='unresolved' for part in claim['parts']):
        raise ValueError('载荷不是已确认正文或执行失败/未知时，构造产物保持unresolved')
    return proof


def references(claim):
    value=claim.get('construction',{})
    return [*value.get('receipt_refs',[]),*value.get('metadata_refs',[])]
