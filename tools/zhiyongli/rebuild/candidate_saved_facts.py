"""按实际字节容量交付多个已存任务；任务、事实、原文与工具终态均不省略。"""
from copy import deepcopy
import json

from .analysis import fields
from . import candidate_protocol as protocol, candidate_wire
from .timeline import digest


def reference_selectors(facts):
    """只提供原引用的显式索引，不筛掉空正文、不选择支持方或授予阅读资格。"""
    return {fact['id']:[dict(fact_id=fact['id'],ref_index=index) for index in range(len(fact['refs']))] for fact in facts}


def fact_usage_catalogue(facts):
    """与计分守卫共用准入计算；只说明本页事实的引用用途，不替模型判断。"""
    from .quality_agent import eligible_primary_fact_ids
    from .quality_rule import rubric, ITEM_CODES
    definition=rubric();by_id={fact['id']:fact for fact in facts}
    allowed={code:eligible_primary_fact_ids(by_id,code,definition=definition) for code in ITEM_CODES}
    return dict(scored_primary_items={key:[code for code in ITEM_CODES if key in allowed[code]] for key in by_id},
        limitation='仅说明有分判断fact_ids的主体与阶段准入，不证明本判据行为发生、适用或质量达标，也不授予原文阅读资格。其他事实仍可按实际用途放context_fact_ids；不可观察和不适用的原引用合同不变。不要为通过准入改写事实、改状态、降分或补造本人行为。')


def claim_reference_catalogue(evidence, task, facts, records):
    """列出现有合同下的引用用途和本页定位，不判断内容真假、不授予阅读资格。"""
    submitted={evidence.aliases.get(ref['event_id'],ref['event_id']) for fact in task['process']
               if fact['subject']=='submitted_material' for ref in fact['refs']}
    entries={}
    for fact in facts:
        for index,ref in enumerate(fact['refs']):
            row=evidence._row(ref['event_id']);alias=evidence.reverse[row['id']]
            if alias not in entries:
                header=evidence._header(row);uses=[]
                body=bool(row['chars']) and not header['restricted']
                if body:
                    uses.append('scope_context')
                    if not header['requires_input_attribution'] and row['kind'] not in {'tool_call','reasoning'}:
                        uses.append('artifact_candidate')
                    if row['id'] in submitted or row['kind']=='tool_result':uses.append('external_source_candidate')
                    if row['kind']=='tool_result':uses.append('execution_receipt')
                entries[alias]=dict(event_id=alias,kind=row['kind'],body_available=body,uses=uses,
                                    fact_ref_locations=[],page_span_refs=[])
            entries[alias]['fact_ref_locations'].append(dict(fact_id=fact['id'],ref_index=index))
    for record in records:
        alias=evidence.reverse.get(record['event_id'],record['event_id'])
        if alias not in entries or not entries[alias]['body_available']:continue
        for span in record.get('spans',[]):
            if not span.get('text','').strip():continue
            ref=dict(event_id=alias,span_id=span['span_id'])
            if ref not in entries[alias]['page_span_refs']:entries[alias]['page_span_refs'].append(ref)
    return dict(records=list(entries.values()),
        limitation='用途仅按原引用合同列出，不证明命题成立或已完整阅读。artifact_candidate表示待核输出，不证明已交付所需产物；工具输出可能是资料、回执或直接交付内容，须逐段核明，不按类型自动排除。external_source_candidate还须排除当前断言的artifact所在记录；元数据不能代替正文。优先复制本页page_span_refs或对应facts[].refs[ref_index]，不猜重复quote；原文及标题仍须在当前判断会话实际交付。')


def fact_records(evidence, fact):
    pieces=[]
    for ref in fact['refs']:
        proof=evidence.cite(ref)
        if proof.get('quote'):
            pieces.append(evidence.read(proof['event_id'],proof['start'],min(6000,max(1,proof['end']-proof['start']))))
        else:
            pieces.extend(protocol.edge_records(evidence,proof['event_id'],200))
    for window in protocol.tool_tail_requirements(evidence,fact['refs']):
        pieces.append(dict(evidence.read(window['event_id'],window['start'],window['end']-window['start']),execution_tail=True))
    from .candidate_source_context import requirements
    for window in requirements(evidence,fact['refs']):
        pieces.append(dict(evidence.read(window['event_id'],window['start'],window['end']-window['start']),source_heading_context=True))
    return pieces


def batch(evidence,saved,args):
    fields(args,('task_ids','cursor','expected_batch_sha256'))
    ids=args['task_ids'];cursor=args['cursor'];expected=args['expected_batch_sha256']
    tasks={task['id']:task for task in saved['analysis']['tasks']}
    if (not isinstance(ids,list) or not 1<=len(ids)<=40 or any(not isinstance(key,str) or key not in tasks for key in ids)
            or len(set(ids))!=len(ids) or type(cursor) is not int or cursor<0):
        raise ValueError('须使用1至40个不重复的已存任务编号及有效游标')
    sha=digest(dict(analysis=saved['analysis'],task_ids=ids))
    if expected!=sha and (cursor!=0 or expected is not None):
        raise ValueError('任务事实已变化或续页缺少原分析摘要，先从cursor=0重新读取，不混用旧页')
    entries=[(tasks[key],fact) for key in ids for fact in (tasks[key]['process'] or [None])]
    if cursor>=len(entries):raise ValueError('事实游标超出本批任务范围')
    result=dict(tasks=[],records=[],batch_sha256=sha,next_cursor=None)
    consumed=0
    for task,fact in entries[cursor:]:
        candidate=deepcopy(result)
        group=next((row for row in candidate['tasks'] if row['task']['id']==task['id']),None)
        if group is None:
            group=dict(task={key:value for key,value in task.items() if key!='process'},facts=[],fact_sha256={},reference_selectors={})
            candidate['tasks'].append(group)
            # 任务目标可比事实摘录更宽，核查必须交付目标原引用及标题，不能仅显示引用编号。
            candidate['records']=list({digest(piece):piece for piece in [*candidate['records'],*fact_records(evidence,dict(refs=task['goal_refs']))]}.values())
        if fact is not None:
            group['facts'].append(fact);group['fact_sha256'][fact['id']]=digest(fact)
            group['reference_selectors'].update(reference_selectors([fact]))
            candidate['records']=list({digest(piece):piece for piece in [*candidate['records'],*fact_records(evidence,fact)]}.values())
        for item in candidate['tasks']:
            original=tasks[item['task']['id']]
            item['fact_usage_catalogue']=fact_usage_catalogue(item['facts'])
            item['claim_reference_catalogue']=claim_reference_catalogue(evidence,original,item['facts'],candidate['records'])
        candidate['next_cursor']=cursor+consumed+1 if cursor+consumed+1<len(entries) else None
        # record_read还会附加本会话身份；一并限容，不能靠漏计外层元数据超发。
        measured=dict(candidate,delivery_context=digest(str(evidence.directory.resolve())))
        if len(json.dumps(candidate_wire.encode(measured),ensure_ascii=False).encode())>22000:break
        result=candidate;consumed+=1
    if not consumed and cursor<len(entries):raise ValueError('单条任务事实超过交付容量，需定向补读')
    return result
