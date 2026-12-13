"""另起会话、隐藏初评等级的逐目标复核；分歧保留，不自动改分。"""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import shutil
import sys

from . import candidate_protocol as protocol, candidate_decision, candidate_wire, candidate_payload
from .analysis import fields, text
from .evidence import Evidence
from .execution import audit
from .inventory import save
from .timeline import digest


SHARED_FIELDS=('facts','reference_selectors','capabilities','task_context','stage_policy','criterion','behavior_gate','source_candidate_selection')


class ReviewCapacityError(ValueError):
    """固定页面无法容纳一个目标时停止程序，不让模型重复修改判断。"""


def share_citations(targets,shared):
    """同一页的相同引文只保存一份，引用范围与文字均不改变。"""
    occurrences={}
    def citation(value):
        return isinstance(value,dict) and any(set(value)=={'event_id',kind} for kind in ('quote','span_id','observation'))
    def visit(value):
        if isinstance(value,list):
            for index,child in enumerate(value):
                if citation(child):occurrences.setdefault(digest(child),[]).append((value,index,child))
                else:visit(child)
        elif isinstance(value,dict):
            for key,child in value.items():
                if citation(child):occurrences.setdefault(digest(child),[]).append((value,key,child))
                else:visit(child)
    visit(targets);visit(shared)
    for entries in occurrences.values():
        if len(entries)<2:continue
        key='m'+str(len(shared)+1);value=deepcopy(entries[0][2]);reference=dict(citation_ref=key)
        before=sum(len(json.dumps(entry[2],ensure_ascii=False).encode()) for entry in entries)
        after=len(json.dumps({key:value},ensure_ascii=False).encode())+len(entries)*len(json.dumps(reference).encode())
        if after>=before:continue
        shared[key]=value
        for parent,field,_ in entries:parent[field]=deepcopy(reference)
    return targets,shared


def expand_citations(value,shared,seen=()):
    if isinstance(value,list):return [expand_citations(child,shared,seen) for child in value]
    if not isinstance(value,dict):return value
    if 'citation_ref' in value:
        key=value['citation_ref']
        if set(value)!={'citation_ref'} or not isinstance(key,str) or key not in shared or key in seen:
            raise ValueError('同页引文引用缺失、重复字段或循环')
        restored=expand_citations(shared[key],shared,(*seen,key))
        if not isinstance(restored,dict) or not any(set(restored)=={'event_id',kind} for kind in ('quote','span_id','observation')):
            raise ValueError('同页引文引用未指向完整原文引用')
        return deepcopy(restored)
    return {key:expand_citations(child,shared,seen) for key,child in value.items()}


def material_view(targets):
    """同页完全相同的材料只交付一次，字段引用不改变材料或必要引文。"""
    targets=deepcopy(targets);shared={};repeated={};facts={}
    def size(rows,values):
        return len(json.dumps(dict(targets=rows,material_shared=values),ensure_ascii=False).encode())
    for index,target in enumerate(targets):
        for position,fact in enumerate(target['material'].get('facts',[])):
            facts.setdefault(digest(fact),[]).append((index,position,fact))
    for occurrences in facts.values():
        if len(occurrences)<2:continue
        key='m'+str(len(shared)+1);candidate=deepcopy(targets);values=dict(shared,**{key:occurrences[0][2]})
        for index,position,_ in occurrences:candidate[index]['material']['facts'][position]=dict(fact_ref=key)
        if size(candidate,values)<size(targets,shared):targets,shared=candidate,values
    for index,target in enumerate(targets):
        for field in SHARED_FIELDS:
            if field in target['material']:
                value=target['material'][field]
                repeated.setdefault(digest(value),[]).append((index,field,value))
    for occurrences in repeated.values():
        if len(occurrences)<2:continue
        key='m'+str(len(shared)+1);candidate=deepcopy(targets);values=dict(shared,**{key:occurrences[0][2]})
        for index,field,_ in occurrences:
            del candidate[index]['material'][field]
            candidate[index]['material'][field+'_ref']=key
        if size(candidate,values)<size(targets,shared):targets,shared=candidate,values
    return share_citations(targets,shared)


def expand_materials(page):
    """恢复线上同页引用，用于合同核对；缺失或双写字段立即拒绝。"""
    targets=deepcopy(page['targets']);shared=page.get('material_shared',{})
    for target in targets:
        for field in SHARED_FIELDS:
            key=field+'_ref';value=target['material']
            if key in value:
                if field in value or value[key] not in shared:raise ValueError('同页材料引用无效或字段重复')
                value[field]=deepcopy(shared[value.pop(key)])
        facts=target['material'].get('facts',[])
        for index,fact in enumerate(facts):
            if set(fact)=={'fact_ref'}:
                if fact['fact_ref'] not in shared:raise ValueError('同页材料引用无效')
                facts[index]=deepcopy(shared[fact['fact_ref']])
    return expand_citations(targets,shared)


def claim_catalogues(evidence,task_map,targets,records):
    from .candidate_saved_facts import claim_reference_catalogue
    keys=[]
    for target in targets:
        material=target['material']
        key=(material['id'] if target['kind']=='task' else material['task_id']
             if target['kind']=='observation' and material['facet_code']=='E13' else None)
        if key is not None and key not in keys:keys.append(key)
    return {key:claim_reference_catalogue(evidence,task_map[key],task_map[key]['process'],records) for key in keys}


def prepare(parent, directory, *, previous_review=None):
    parent, directory = Path(parent).resolve(), Path(directory).resolve()
    protocol.verify(parent)
    if directory.exists():
        raise ValueError('复核必须使用新的独立目录')
    report = protocol.load(parent/'report.json')
    if report.get('version') != protocol.VERSION or report['sha256'] != digest({k:v for k,v in report.items() if k != 'sha256'}):
        raise ValueError('复核父候选版本或摘要不符')
    ledger = audit(parent, persist=False)
    if not ledger['ready_for_semantic_review']:
        raise ValueError('初评没有完整真实执行回执')
    budget_parent=parent
    if previous_review is not None:
        budget_parent=Path(previous_review).resolve()
        previous=protocol.load(budget_parent/'submitted.json')
        if previous.get('report_sha256') != report['sha256']:
            raise ValueError('复核修订必须对应同一冻结候选并继承已用预算')
        ledger=audit(budget_parent,persist=False)
        if not ledger['ready_for_semantic_review'] or ledger['cumulative_requests']>=100:
            raise ValueError('前轮复核未完整或累计预算已耗尽')
    directory.mkdir(parents=True, mode=0o700)
    shutil.copyfile(parent/'manifest.json', directory/'manifest.json')
    protocol.initialize(directory)
    from .task_index import build
    build(directory)
    # 独立会话不继承初评对话、读取暴露或判断文件；预算累计继承。
    save(directory/'resume-parent.json', dict(directory=str(budget_parent),
         files={'run-state.json': hashlib.sha256((budget_parent/'run-state.json').read_bytes()).hexdigest()},
         cumulative_requests=ledger['cumulative_requests']))
    binding = dict(parent=str(parent), report_sha256=report['sha256'],
                   selection_sha256=digest(protocol.load(parent/'candidate-selection.json')),
                   dispositions_sha256=digest(protocol.state(parent)),
                   candidate_sha256=digest(protocol.load(parent/'submitted.json')))
    save(directory/'candidate-review-input.json', binding)
    return binding


def inputs(directory):
    binding = protocol.load(directory/'candidate-review-input.json')
    parent = Path(binding['parent'])
    protocol.verify(parent)
    report = protocol.load(parent/'report.json')
    if (report['sha256'] != binding['report_sha256'] or digest({k:v for k,v in report.items() if k != 'sha256'}) != report['sha256']
            or digest(protocol.load(parent/'submitted.json')) != binding['candidate_sha256']
            or digest(protocol.load(parent/'candidate-selection.json')) != binding['selection_sha256']
            or digest(protocol.state(parent)) != binding['dispositions_sha256']):
        raise ValueError('复核的原候选、选择或来源处置已改变')
    saved = protocol.load(parent/'task-agent-staged.json')
    selection = protocol.load(parent/'candidate-selection.json')
    if selection.get('fact_revisions_sha256',digest([]))!=digest(saved.get('fact_revisions',[])):
        raise ValueError('冻结事实更正记录的摘要不符')
    candidate = protocol.load(parent/'submitted.json')
    if 'claim_support' in saved:
        from .candidate_task_claims import state as claim_state
        if (claim_state(parent,saved)!=saved['claim_support'] or candidate.get('claim_support')!=saved['claim_support']
                or report.get('claim_support')!=saved['claim_support']):
            raise ValueError('断言核查原件、候选正文与报告绑定不一致')
    if (digest(saved['analysis']) != selection['analysis_sha256']
            or {item['item_code']:item for item in saved['items']} != {item['item_code']:item for item in candidate['items']}):
        raise ValueError('复核的任务事实或判据检查点不对应冻结候选')
    targets = []
    aliases={row['event_id']:'r'+str(index+1) for index,row in enumerate(protocol.load(parent/'manifest.json')['records'])}
    used={aliases.get(ref['event_id'],ref['event_id']) for task in saved['analysis']['tasks'] for fact in task['process'] for ref in fact['refs']}
    original=Evidence(parent)
    try:
        navigation=protocol.source_inventory(original)
        execution={row['execution_search_receipt']:protocol.execution_search(parent,original,row['execution_search_receipt'])
                   for row in selection.get('execution_checks',[])}
    finally:original.close()
    if navigation['sha256']!=selection['inventory_sha256']:
        raise ValueError('复核的来源路由不对应冻结选材')
    dispositions=protocol.state(parent)
    for group_id,group in navigation['groups'].items():
        if used.intersection(group['occurrence_ids']):
            targets.append(dict(id='group:'+group_id,kind='group',value=dispositions[group_id]))
    for index,challenge in enumerate(selection['independent_challenges']['samples']):
        targets.append(dict(id='challenge:'+str(index+1),kind='challenge',value=challenge))
    for check in selection.get('execution_checks',[]):
        proof=execution[check['execution_search_receipt']]
        aliases=list(dict.fromkeys(row['event_id'] for row in proof['result']['records']))
        if aliases:
            task=next(row for row in saved['analysis']['tasks'] if row['id']==check['task_id'])
            targets.append(dict(id='execution:'+task['id'],kind='challenge',value=dict(
                source_kind='execution_result_check',request_key='execution:'+task['id'],event_ids=aliases,
                task_id=task['id'],task_goal=task['goal'],search_terms=proof['input']['args']['terms'],
                declared_relationship=check['relationship'],linked_fact_ids=check['fact_ids'],
                search_next_cursor=proof['result']['next_cursor'],screening_reason=check['reason'],
                search_windows=[{key:row[key] for key in ('event_id','start','end')} for row in proof['result']['records']])))
    for task in saved['analysis']['tasks']:
        parts=[task['process'][index:index+6] for index in range(0,len(task['process']),6)] or [[]]
        for index,part in enumerate(parts):
            target_id='task:'+task['id']+(':'+str(index+1) if len(parts)>1 else '')
            targets.append(dict(id=target_id,kind='task',value=dict(task,process=part,review_part=index+1,review_parts=len(parts))))
    for item in saved['items']:
        for row in item['quality_score']['observations']:
            targets.append(dict(id='observation:'+item['item_code']+':'+row['task_id']+':'+row['facet_code'],
                                kind='observation', value=row))
        if not item['quality_score']['observations']:
            targets.append(dict(id='empty_item:'+item['item_code'], kind='empty_item', value=item))
    for task_id,row in saved.get('claim_support',{}).items():
        for claim_id,claim in row['claims'].items():
            targets.append(dict(id='claim:'+task_id+':'+claim_id,kind='claim',value=dict(task_id=task_id,claim=claim,
                goal_coverage=[entry for entry in row['completion']['coverage'] if any(ref['claim_id']==claim_id for ref in entry['part_refs'])])))
    # 同一任务的判据连续交付，避免一页在不同业务目标间来回切换；目标和判断均不删减。
    observations=[target for target in targets if target['kind']=='observation']
    rank={task['id']:index for index,task in enumerate(saved['analysis']['tasks'])}
    observations.sort(key=lambda target:rank[target['value']['task_id']])
    iterator=iter(observations)
    targets=[next(iterator) if target['kind']=='observation' else target for target in targets]
    if protocol.focused_review(parent):
        from .candidate_review_scope import select
        scope=select(saved['items'])
        if report['review_sampling'].get('observation_policy')!=scope:
            raise ValueError('风险复核范围与原全部判据不一致，不能任意跳过目标')
        selected=set(scope['selected_target_ids'])
        targets=[target for target in targets if target['kind']!='observation' or target['id'] in selected]
    return parent, report, saved, targets


def submission_focus(directory):
    """按实际交付范围合交同类目标；E13仍单独核查，不透露初评等级。"""
    protocol.verify(directory)
    _,_,initial,targets=inputs(directory)
    path=directory/'candidate-review-staged.json'
    saved=protocol.load(path) if path.exists() else {}
    ids=[target['id'] for target in targets]
    if set(saved)-set(ids):raise ValueError('已存复核包含冻结清单以外的目标')
    pending=[key for key in ids if key not in saved]
    target=next((row for row in targets if row['id']==pending[0]),None) if pending else None
    stage=(dict(name='review_context',kind=target['kind'],
                task_id=target['value'].get('task_id',target['value'].get('id')) if target['kind'] in {'observation','task','claim'} else None,
                item_code=target['value']['facet_code'][:2] if target['kind']=='observation' else None)
           if target else dict(name='review_finish'))
    if target and protocol.review_task_context_reuse(directory) and (
            target['kind']=='task' or target['kind']=='observation' and target['value']['facet_code']!='E13'):
        # 任务已核的目标和阶段在后续判据间保留；提交枚举仍由实际目标决定。
        stage.update(kind='task',item_code=None)
    batch=[target['id']] if target else []
    if target and target['kind']=='observation' and target['value']['facet_code']!='E13':
        for row in targets[ids.index(target['id'])+1:]:
            if (row['kind']!='observation' or row['value']['task_id']!=stage['task_id']
                    or row['value']['facet_code'][0]!=target['value']['facet_code'][0] or row['value']['facet_code']=='E13'):
                break
            if row['id'] not in saved:batch.append(row['id'])
    elif target and target['kind']!='observation' and protocol.delivered_review_batches(directory):
        evidence=Evidence(directory)
        try:
            delivered=set(delivered_targets(directory,evidence))
            if protocol.page_scoped_review(directory):
                delivered.update(pending_declaration_targets(directory,evidence))
        finally:evidence.close()
        maximum=2 if target['kind']=='challenge' else 6
        for row in targets[ids.index(target['id'])+1:]:
            if row['kind']!=target['kind'] or len(batch)>=maximum:break
            if target['kind'] in {'task','claim'}:
                key='id' if target['kind']=='task' else 'task_id'
                if row['value'][key]!=target['value'][key]:break
            if row['id'] in saved:continue
            if target['id'] not in delivered or row['id'] not in delivered:break
            batch.append(row['id'])
    result=dict(target_id=pending[0] if pending else None,target_ids=batch,total_targets=len(ids),
                saved_findings=len(saved),remaining_targets=len(pending),stage=stage)
    if protocol.compact_contract(directory):
        result['criterion_codes']=sorted({row['value']['facet_code'] for row in targets
            if row['kind']=='observation' and row['value']['task_id']==stage.get('task_id')
            and (row['value']['facet_code']=='E13' if stage.get('kind')=='observation'
                 else row['value']['facet_code']!='E13')})
    if protocol.review_stage_alignment(directory):
        from .candidate_review_claims import result as own_claims
        result['claim_check_pending']=bool(target and target['kind']=='observation' and target['value']['facet_code']=='E13'
            and 'claim_support' in initial and not own_claims(directory,initial).get(stage['task_id'],{}).get('completion'))
    return result


def pending_declaration_targets(directory,evidence):
    """工具声明可列本会话即将发送的目标；保存仍独立要求真实请求曝光。"""
    targets=set();context=str(directory.resolve())
    for path in (directory/'reads').glob('candidate-task_context-*.json'):
        proof=protocol.load(path)
        if (proof['input']['case_id']!=evidence.manifest['case_id']
                or digest(proof['result'])!=proof['result_sha256']):
            raise ValueError('复核读取回执被改变')
        if (proof['input'].get('context_directory')==context
                and proof['result'].get('delivery_context')==digest(context)):
            targets.update(row['target_id'] for row in proof['result'].get('targets',[]))
    return targets


def delivered_targets(directory,evidence):
    """只从本会话实际收到的目标页恢复必要来源，不接受模型自行缩减清单。"""
    targets={}
    for file in (directory/'reads').glob('candidate-task_context-*.json'):
        proof=protocol.load(file)
        if proof['input']['case_id']!=evidence.manifest['case_id'] or digest(proof['result'])!=proof['result_sha256']:
            raise ValueError('复核读取回执被改变')
        if not evidence._exposed(proof['result_sha256']):continue
        for row in proof['result'].get('targets',[]):
            previous=targets.get(row['target_id'])
            if previous and previous['required_sources']!=row['required_sources']:
                raise ValueError('同一复核目标的必要来源发生变化')
            targets[row['target_id']]=row
    return targets


def missing_sources(evidence,requirements,extra=(),*,context_id=None):
    missing=[]
    with evidence.citation_validation():
        for requirement in requirements:
            records=[*evidence._citation_records(requirement['event_id'],current_context=context_id is None,context_id=context_id),
                     *(row for row in extra if row['event_id']==requirement['event_id'])]
            reached=requirement['start']
            for lo,hi in sorted((row['start'],row['end']) for row in records if 'spans' in row):
                if lo>reached:break
                reached=max(reached,hi)
            if not records or reached<requirement['end']:missing.append(requirement)
    return missing


def verify_finding_delivery(evidence,finding,requirements,context_id):
    """按判断实际发生的会话核对旧证明；恢复目录不会获得新的阅读资格。"""
    if not isinstance(context_id,str) or not context_id:
        raise ValueError('复核判断会话标识缺失，不能补认阅读证明')
    if missing_sources(evidence,requirements,context_id=context_id):
        raise ValueError('复核必要原文的交付证明不完整，不能完成')
    decision=finding.get('decision')
    refs=[*finding['refs'],*(candidate_decision.references(decision) if decision is not None else [])]
    for ref in refs:
        proof=evidence.cite(ref)
        window=dict(event_id=proof['record_alias'],start=proof.get('start',0),end=proof.get('end',0))
        if missing_sources(evidence,[window],context_id=context_id):
            raise ValueError('复核引用未在该判断会话实际交付，不能借其他会话补证')


def exposed_context_windows(directory,evidence):
    """仅复用当前上下文确已交付的完整窗口；恢复目录不继承跳读资格。"""
    windows=set()
    for path in (directory/'reads').glob('*.json'):
        proof=protocol.load(path)
        if proof['input'].get('context_directory')!=str(directory.resolve()):continue
        if proof['input']['case_id']!=evidence.manifest['case_id'] or digest(proof['result'])!=proof['result_sha256']:
            raise ValueError('当前复核原文回执已改变')
        if evidence._exposed(proof['result_sha256']):
            windows.update(digest(row) for row in candidate_wire.decode(proof['result']).get('records',[]))
    return windows


def read_target_evidence(directory,evidence,args):
    fields(args,('target_id','cursor'))
    target=delivered_targets(directory,evidence).get(args['target_id'])
    if target is None:raise ValueError('须先实际读取对应复核目标')
    requirements=target['required_sources']
    total=sum(max(1,row['end']-row['start']) for row in requirements)
    cursor=args['cursor']
    if type(cursor) is not int or not 0<=cursor<=total:raise ValueError('目标来源游标非法')
    records=[];offset=0;next_position=cursor
    for row in requirements:
        width=max(1,row['end']-row['start'])
        if offset+width<=cursor:offset+=width;continue
        position=max(cursor-offset,0)
        while position<width:
            if not missing_sources(evidence,[row]):
                next_position=offset+width
                break
            start=row['start']+position if row['end']>row['start'] else 0
            piece=evidence.read(row['event_id'],start,min(3000,width-position))
            advanced=piece['end']-start if row['end']>row['start'] else 1
            if advanced<=0:raise ValueError('来源分页没有进展')
            candidate=dict(target_id=args['target_id'],records=records+[piece],
                           next_cursor=offset+position+advanced,total_source_units=total)
            # 按实际交付的无损编码计量，不因重复字段名提前拆页。
            if len(json.dumps(candidate_wire.encode(candidate),ensure_ascii=False).encode())>22000:
                if not records:raise ValueError('单个来源片段超过交付容量')
                return protocol.record_read(directory,evidence,'candidate_review_evidence',args,
                    dict(target_id=args['target_id'],records=records,next_cursor=next_position,total_source_units=total))
            records.append(piece);position+=advanced;next_position=offset+position
        offset+=width
    return protocol.record_read(directory,evidence,'candidate_review_evidence',args,
        dict(target_id=args['target_id'],records=records,next_cursor=None,total_source_units=total))


def page(directory, evidence, args, *, progress=None):
    fields(args, ('cursor',))
    cursor = args['cursor']
    if type(cursor) is not int or cursor < 0:
        raise ValueError('复核游标无效')
    parent, report, saved, targets = inputs(directory)
    page_args=dict(args,review_page=True)
    if progress is not None:page_args['save_progress']=progress
    for path in (directory/'reads').glob('candidate-task_context-'+digest(page_args)+'*.json'):
        proof=protocol.load(path)
        if (proof['input'].get('context_directory')==str(directory.resolve())
                and proof['input']['args']==page_args and digest(proof['result'])==proof['result_sha256']
                and evidence._exposed(proof['result_sha256'])
                and all(not missing_sources(evidence,row['required_sources']) for row in proof['result'].get('targets',[]))):
            return proof['result']
    delivered=exposed_context_windows(directory,evidence)
    original = Evidence(parent)
    try:
        task_map = {task['id']:task for task in saved['analysis']['tasks']}
        records = []; shown = []
        for target in targets[cursor:cursor+12]:
            if shown and shown[0]['kind']!=target['kind']:
                break
            if target['kind'] in {'group','challenge'} and len(shown)>=(6 if target['kind']=='group' else 2):
                break
            if target['kind']=='observation':
                if shown and shown[0]['material']['task_id']!=target['value']['task_id']:
                    break
                if shown and (len(shown)>=6 or shown[0]['material']['facet_code'][0]!=target['value']['facet_code'][0]):
                    break
                if shown and protocol.review_stage_alignment(directory) and (
                        shown[0]['material']['facet_code']=='E13' or target['value']['facet_code']=='E13'):
                    break
            if target['kind']=='task' and shown and shown[0]['material']['id']!=target['value']['id']:
                break
            row = target['value']; refs = []; value = deepcopy(row);requirements=[]
            if target['kind'] in {'group','challenge'}:
                if target['kind']=='group':
                    specification=protocol.source_inventory(evidence)['groups'][row['group_id']]
                    source_ids=specification['occurrence_ids']
                    value['canonical_request_context_records']=len(specification['canonical_request_context_ids'])
                    refs.extend(row['refs'])
                else:source_ids=row['event_ids']
                extra=[piece for alias in source_ids[:4] for piece in protocol.edge_records(evidence,alias,200)]
                if target['kind']=='group' or row.get('source_kind')=='input':
                    responses=protocol.same_request_responses(evidence,source_ids[:4])
                    value['same_request_responses']=responses
                    extra.extend(piece for alias in dict.fromkeys(alias for ids in responses.values() for alias in ids)
                                 for piece in protocol.edge_records(evidence,alias,200))
                requirements.extend(dict(event_id=piece['event_id'],start=piece.get('start',0),end=piece.get('end',0)) for piece in extra)
                value['source_record_ids']=source_ids
                value['next_source_cursor']=4 if len(source_ids)>4 else None
                if target['kind']=='challenge':
                    value['task_inventory']=[{key:task[key] for key in ('id','title','goal')} for task in saved['analysis']['tasks']]
                    selection=protocol.load(parent/'candidate-selection.json')
                    candidate_id=(protocol.state(parent).get(row['request_key'][6:],{}).get('task_id')
                                  if row.get('source_kind')=='input' else None)
                    value['selection_explanations']=[entry for entry in selection.get('unselected_candidates',[])
                                                     if candidate_id in entry['candidate_ids']]
                    from .candidate_item_selection import source_links_enabled,source_selection
                    if source_links_enabled(selection['version']):
                        value['source_candidate_selection']=source_selection(selection)
                    value['review_question']='检查本次未选输入或反馈是否揭示遗漏场景、阶段、反例、结果变化或错误归属，足以影响当前选材或结论；不能仅因重复模板或AI/工具来源就认可排除。未选说明是待核主张。认可未采用只针对当前捕获证据是否足以评价可归属本人的行为，不要求证明现实中没有其他任务。若AI或工具显示另有主题但本人问句未捕获，须在reason和最终limitations保留未评范围与采集局限，不补造问句或把AI执行计作本人。若已捕获的本人指令、反馈、反例或引用关系仍有实质未决，继续contradicted或uncertain，不借采集局限掩盖遗漏。'
                    if row.get('source_kind')=='execution_result_check':
                        requirements=list(row['search_windows'])
                        extra=[evidence.read(window['event_id'],window['start'],max(1,window['end']-window['start']))
                               for window in row['search_windows']]
                        value['next_source_cursor']=None
                        value['review_question']='核对这些真实工具回执与指定任务的关系：若相关执行未进入已核事实，导致把尚未取证说成无执行或缺证，应contradicted；无关回执须说明依据，不能仅因已引用AI总结就认可漏取。查询和初评说明只作待核线索，未读后续命中不证明全部执行已核。'
            elif target['kind']=='claim':
                extra=[];task=task_map[row['task_id']]
                refs.extend(task['goal_refs'])
                refs.extend(row['claim']['artifact_refs'])
                from .candidate_construction_evidence import references as construction_refs
                refs.extend(construction_refs(row['claim']))
                for goal in row['goal_coverage']:refs.extend(goal['goal_refs'])
                for part in row['claim']['parts']:
                    for field in ('artifact_refs','goal_refs','source_refs','scope_refs'):refs.extend(part[field])
                    # 旧材料只读展开不补造新版判断；新版提交和正式核验仍要求该字段。
                    if 'support_check' in part:refs.extend(part['support_check']['refs'])
                value['task_goal']=task['goal']
                value['claim_check_boundary']='初评选择的来源属性原句、属性对应和排除解释状态均为待核主张；逐字出现不证明该解释成立，独立核对实际对象、数量性质、条件和推导。'
                value['review_question']='先核goal_coverage是否忠实表达用户实际需要，required_kind是否匹配，再核所指具体部分是否真的回答该目标。外部结论不能改核成“答案写了X”“来源出现某标签”或“答案是推断”等元描述；这些文字属性成立不证明X成立。再逐部分独立核来源能否推出实际结论及对象/版本是否匹配。仅可能成立不等于entailed_inference，限制已标注也不能把未证实的结论算作充分支持。发现对应错误、遗漏或状态不符时contradicted/uncertain，不以质量分接近为目标。'
                if row['claim'].get('content_kind')=='context':
                    value['review_question']='独立核对本组是否确为不含待核主张的上下文，并核classification_reason；不能因为初评标context就认可。工具失败、成功、执行效果、直接返回的交付内容及与实际问题相关的事实均可能含实质主张，不得隐藏为上下文。协议形状或字面头部不证明由协议生成；无法确认则uncertain，发现实质断言遗漏则contradicted。本组不能支持任何目标或补足未捕获产物。'
            else:
                extra = []
                task = task_map.get(row.get('task_id')) if target['kind'] == 'observation' else row if target['kind'] == 'task' else None
                if task:
                    facts = task['process']
                    if target['kind'] == 'observation':
                        ids = set(row['fact_ids']+row['context_fact_ids'])
                        cases=[case for case in next(item for item in saved['items'] if item['item_code']==row['facet_code'][:2]).get('efficiency_cases',[]) if case['task_id']==task['id']]
                        case_refs=[]
                        for case in cases:
                            for key in ('trigger_refs','definition_refs','execution_refs'):
                                case_refs.extend(case[key])
                            for step in case['steps']:case_refs.extend(step['refs'])
                        case_ref_ids={digest(ref) for ref in case_refs}
                        ids.update(fact['id'] for fact in facts if any(digest(ref) in case_ref_ids for ref in fact['refs']))
                        refs.extend(case_refs)
                        cited_facts = [fact for fact in facts if fact['id'] in ids]
                        # 初评等级、理由和证据自评级不进入复核模型，避免同意偏向。
                        value = dict(task_id=task['id'], task_title=task['title'], facet_code=row['facet_code'],
                                     criterion=report['rule']['quality_facets'][row['facet_code']], facts=cited_facts,
                                     behavior_gate=candidate_decision.policy()['gates'][row['facet_code']],
                                     task_context={key:task[key] for key in ('goal','goal_state','outcome','limitations')},
                                     stage_policy=next(item['observation_facets'] for item in report['rule']['items'] if item['item_code']==row['facet_code'][:2]),
                                     capabilities=cases,required_outputs=[])
                        from .candidate_saved_facts import reference_selectors
                        value['reference_selectors']=reference_selectors(cited_facts)
                        if row['facet_code']=='E13':
                            # 独立核查也须重读完整目标，不能由较窄的事实或收口引用代替。
                            refs.extend(task['goal_refs'])
                            completion=saved.get('claim_support',{}).get(task['id'],{}).get('completion',{})
                            value['required_outputs']=[{key:entry[key] for key in ('goal','goal_refs','required_kind')}
                                for entry in completion.get('coverage',[])]
                            refs.extend(ref for goal in value['required_outputs'] for ref in goal['goal_refs'])
                            if 'claim_support' in saved:
                                value['independent_claim_check']='评分前独立核实际产物并save_task_claim/finish_task_claims；read_task_claims只读取本复核已存核查，不继承初评支持标签。'
                        # 只重新交付判断所引的原文，不交付初评decision、等级或理由。
                        # 否则新条件中的引文可能没有被旧事实refs覆盖，形成不对称取证。
                        if row.get('decision') is not None:
                            refs.extend(candidate_decision.references(row['decision']))
                    for fact in facts if target['kind'] == 'task' else cited_facts:
                        refs.extend(fact['refs'])
                    if target['kind'] == 'task':
                        value['task_inventory']=[dict(id=other['id'],title=other['title'],goal=other['goal'],
                            goal_refs=other['goal_refs'],stages=sorted({fact['evidence_stage'] for fact in other['process']}))
                            for other in saved['analysis']['tasks']]
                        value['review_question']='对照其他已存目标核对任务边界。相同交付目标的首次制作、反馈纠错、改版和再核验应是同一任务的阶段；同文件名本身不足以合并不同目标。目录是待核主张，发现疑点须补读相应原文，不按摘要自动认可或合并。'
                        from .candidate_execution_options import enabled as saved_execution_facts
                        if saved_execution_facts(protocol.load(parent/'candidate-selection.json')['version']):
                            value['review_question']+=' 本版不强制为已存工具事实重复执行检索；逐事实核本人、AI、工具归属及实际回执和结果边界。没有查询不等于没有执行，AI自报也不等于执行成功。'
                        refs.extend(task['goal_refs']+task['outcome_refs'])
                        searches=[]
                        selected=protocol.load(parent/'candidate-selection.json')
                        from .candidate_item_selection import source_links_enabled,source_selection
                        if source_links_enabled(selected['version']):
                            value['source_candidate_selection']=source_selection(selected)
                            value['review_question']+=' 来源候选关联只是共享输入的位置证明；核对声明的目标关联和选材理由，不以编号相似或相同自动认可覆盖。'
                        from .candidate_item_selection import enabled as item_selection_enabled,by_item
                        if item_selection_enabled(selected['version']):
                            value['item_task_selection']=dict(tasks_by_item=by_item(selected),
                                reasons={check['item_code']:check['reason']for check in selected['counter_checks']},
                                limitation='这是初评提出的取证范围，尚待核对代表性，不是标准答案；没有初评档位或分数。')
                            value['review_question']+=' 同时核对各子项取证范围是否遗漏已见实质差异或反例，必要时补读真实原文。仅因存在另一种合理代表组合，不自动判错或要求所有任务都评全部子项；明确遗漏会影响结论的事实时再提出contradicted/uncertain。'
                        for check in selected.get('execution_checks',[]):
                            if check['task_id']!=task['id']:continue
                            proof=protocol.execution_search(parent,original,check['execution_search_receipt'])
                            searches.append(dict(terms=proof['input']['args']['terms'],
                                match_records=len(proof['result']['records']),next_cursor=proof['result']['next_cursor'],
                                relationship=check['relationship'],fact_ids=check['fact_ids'],
                                reason=check['reason'],limitation='未命中只限此查询，不证明没有实际执行。'))
                        if searches:value['execution_searches']=searches
                else:
                    value = dict(item_code=row['item_code'], criteria={key:facet for key,facet in report['rule']['quality_facets'].items()
                                 if facet['item_code'] == row['item_code']}, task_inventory=list(task_map))
            for ref in {digest(ref):ref for ref in refs}.values():
                proof = original.cite(ref)
                requirements.append(dict(event_id=proof['record_alias'],start=proof.get('start',0),end=proof.get('end',0)))
                if proof.get('quote'):
                    start = max(0, proof['start']-150)
                    piece=evidence.read(proof['event_id'],start,min(600,proof['end']-start+150))
                    piece['cited_source_end']=proof['end']
                    piece['cited_source_unread_tail']=piece['end']<proof['end']
                    extra.append(piece)
                else:
                    extra.extend(protocol.edge_records(evidence,proof['event_id'],500))
            if target['kind'] in {'task','observation','claim'}:
                for window in protocol.tool_tail_requirements(evidence,refs):
                    requirements.append(window)
                    extra.append(dict(evidence.read(window['event_id'],window['start'],window['end']-window['start']),execution_tail=True))
                from .candidate_source_context import requirements as source_context
                for window in source_context(original,refs):
                    requirements.append(window)
                    extra.append(dict(evidence.read(window['event_id'],window['start'],window['end']-window['start']),source_heading_context=True))
            unique={digest(record):record for record in records+extra if digest(record) not in delivered}
            requirements=list({digest(row):row for row in requirements}.values())
            exposed_target=dict(target_id=target['id'],kind=target['kind'],material=value,required_sources=requirements,
                                evidence_cursor=0 if missing_sources(evidence,requirements,list(unique.values())) else None)
            encoded,shared=material_view(shown+[exposed_target])
            candidate = dict(records=list(unique.values()), targets=encoded,material_shared=shared,
                             claim_reference_catalogues=claim_catalogues(evidence,task_map,shown+[exposed_target],list(unique.values())),
                             next_cursor=cursor+len(shown)+1 if cursor+len(shown)+1 < len(targets) else None,
                             total_targets=len(targets))
            if len(json.dumps(candidate_wire.encode(candidate), ensure_ascii=False).encode()) > 22000:
                if shown:break
                # 目标说明先交付，原文从独立游标分页；保存边界仍核对真实暴露范围。
                exposed_target['evidence_cursor']=0 if missing_sources(evidence,requirements) else None
                encoded,shared=material_view([exposed_target])
                candidate.update(records=[],targets=encoded,material_shared=shared)
                candidate['claim_reference_catalogues']=claim_catalogues(evidence,task_map,[exposed_target],[])
                if len(json.dumps(candidate_wire.encode(candidate),ensure_ascii=False).encode())>22000:
                    raise ReviewCapacityError('单个目标说明超过容量，保留技术待完成')
                records=[];shown=[exposed_target]
                break
            records = candidate['records']; shown.append(exposed_target)
        if not shown and cursor < len(targets):
            raise ReviewCapacityError('单个复核目标超过容量，保留技术待完成，不能自动认可')
        encoded,shared=material_view(shown)
        result = dict(records=records, targets=encoded,material_shared=shared,total_targets=len(targets),
                      claim_reference_catalogues=claim_catalogues(evidence,task_map,shown,records),
                      next_cursor=cursor+len(shown) if cursor+len(shown) < len(targets) else None,
                      boundaries=report['rule']['boundaries'],
                limitation='初评等级隐藏。同一上下文已实际交付的完全相同原文窗口不重复发送，必要引用范围仍保留；需要重看可read_record。上下文恢复后重新交付。原文片段未覆盖所引区间时须定向补读。只复核所选证据、目标及冻结抽查，不冒称全量反馈已语义复核。')
        if progress is not None:result.update(progress)
        return protocol.record_read(directory, evidence, 'task_context', page_args, result)
    finally:
        original.close()


def next_page(directory, evidence, *, progress=None):
    """从实际尚未保存的目标续页；保存后不要求模型再抄一次游标。"""
    _,_,_,targets=inputs(directory)
    path=directory/'candidate-review-staged.json'
    staged=protocol.load(path) if path.exists() else {}
    cursor=next((index for index,target in enumerate(targets) if target['id'] not in staged),None)
    if cursor is not None:return page(directory,evidence,dict(cursor=cursor),progress=progress)
    result=dict(total_targets=len(targets),saved_findings=len(staged),targets=[],records=[],next_cursor=None)
    if progress is not None:result.update(progress)
    return protocol.record_read(directory,evidence,'candidate_review_progress',{},result)


def save_findings(directory, evidence, args):
    fields(args, ('findings',))
    if not isinstance(args['findings'], list) or not 1 <= len(args['findings']) <= 12:
        raise ValueError('每次保存1至12个复核目标')
    parent, _, _, targets = inputs(directory)
    target_map = {row['id']:row for row in targets}
    exposed = delivered_targets(directory,evidence)
    path = directory/'candidate-review-staged.json'
    saved = protocol.load(path) if path.exists() else {}
    incoming = set()
    # 全量别名遍历共用本次会话身份，避免每条都触发跨虚拟机目录解析。
    context_id = digest(str(directory.resolve()))
    with evidence.citation_validation():
        readable={alias for alias in evidence.aliases
                  if any('spans' in piece and piece['end']>piece['start']
                         for piece in evidence._citation_records(alias,context_id=context_id))}
    for row in args['findings']:
        fields(row, ('target_id', 'verdict', 'decision', 'reason', 'refs'))
        supplied_sha=digest(row)
        key = row['target_id']
        if key not in exposed or key not in target_map or key in incoming:
            raise ValueError('复核目标尚未实际交付或重复')
        if missing_sources(evidence,exposed[key]['required_sources']):
            raise ValueError('本目标必要原文尚未在当前判断会话实际交付；先read_review_evidence(target_id='+key+',cursor=0)按next_cursor续读')
        if key in saved:
            if saved[key]['input_sha256']!=supplied_sha:
                raise ValueError('复核意见已经保存，不覆盖或改档')
            incoming.add(key)
            continue
        if row['verdict'] not in {'supported','contradicted','uncertain'}:
            raise ValueError('复核意见未登记')
        text(row['reason'], 1000)
        if not isinstance(row['refs'], list) or not row['refs']:
            raise ValueError('复核须引用本会话实际读取的来源')
        target = target_map[key]
        inventory = protocol.groups(evidence)
        if target['kind'] == 'group':
            allowed = set(inventory[target['value']['group_id']])
        elif target['kind'] in {'task','observation','claim'}:
            task_id = target['value']['id'] if target['kind'] == 'task' else target['value']['task_id']
            allowed = {alias for group_id, disposition in protocol.state(parent).items()
                       if disposition['task_id'] == task_id for alias in inventory[group_id]}
        elif target['kind']=='challenge':
            allowed=set(target['value']['event_ids'])
            if target['value'].get('source_kind')=='input':
                allowed.update(alias for ids in protocol.same_request_responses(evidence,target['value']['event_ids'][:4]).values() for alias in ids)
        else:
            allowed = set(evidence.aliases)
        if row['verdict'] in {'contradicted','uncertain'}:
            # 新发现的反例可以阻断结论；不能借它为原任务的supported分数背书。
            allowed=set(evidence.aliases)
        if target['kind'] in {'task','observation','claim'}:
            task_id=target['value']['id'] if target['kind']=='task' else target['value']['task_id']
            original=Evidence(parent)
            try:
                task=next(task for task in protocol.load(parent/'task-agent-staged.json')['analysis']['tasks'] if task['id']==task_id)
                allowed.update(evidence.reverse.get(original.cite(ref)['event_id'],original.cite(ref)['event_id']) for ref in [*task['goal_refs'],*task['outcome_refs'],*[ref for fact in task['process'] for ref in fact['refs']]])
            finally:original.close()
            if target['kind']=='claim':
                from .candidate_task_claims import construction_events
                initial=protocol.load(parent/'task-agent-staged.json')
                allowed.update(evidence.reverse[event] for event in construction_events(evidence,initial.get('claim_support',{}),task_id))
            if target['kind']=='observation' and target['value']['facet_code']=='E13':
                from .candidate_task_claims import construction_events
                from .candidate_review_claims import result as own_claims
                initial=protocol.load(parent/'task-agent-staged.json')
                allowed.update(evidence.reverse[event] for event in construction_events(evidence,own_claims(directory,initial),task_id))
        for ref in row['refs']:
            proof = evidence.cite(ref)
            if evidence.reverse.get(proof['event_id'],proof['event_id']) not in allowed:
                raise ValueError('复核引用不属于本目标相关来源，不能借其他任务认可当前判断：target_id='
                                 +key+' event_id='+evidence.reverse.get(proof['event_id'],proof['event_id']))
        if target['kind'] == 'observation':
            facts={fact['id']:fact for fact in task['process']}
            row=dict(row,decision=candidate_payload.decision(target['value']['facet_code'],row['decision'],facts))
            state,level=candidate_decision.derive(target['value']['facet_code'],row['decision'])
            events={evidence.aliases.get(alias,alias) for alias in allowed}
            parent_analysis=protocol.load(parent/'task-agent-staged.json')['analysis']
            person_events={evidence.aliases.get(attr['event_id'],attr['event_id']) for attr in parent_analysis['input_attributions'] if attr['kind'] in {'person_instruction','mixed'}}
            candidate_decision.validate_references(evidence,row['decision'],allowed=events,person_events=person_events,material_events={evidence.aliases.get(a['event_id'],a['event_id']) for a in parent_analysis['input_attributions'] if a['kind'] in {'person_instruction','mixed','provided_material'}})
            from .candidate_review_claims import guard as claim_guard
            claim_guard(directory,protocol.load(parent/'task-agent-staged.json'),target['value'],state,level)
            same = state == target['value']['state'] and level == target['value']['level']
        else:
            state=level=None
            if row['decision'] is not None:
                raise ValueError('来源和任务复核不填写能力decision')
        if target['kind'] in {'group','challenge'} and row['verdict'] == 'supported':
            checked=protocol.groups(evidence)[target['value']['group_id']][:1] if target['kind']=='group' else target['value']['event_ids']
            missing = [alias for alias in checked
                       if evidence._row(alias)['chars'] and not evidence._header(evidence._row(alias))['restricted'] and alias not in readable]
            if missing:
                raise ValueError('复核来源组仍有未交付的记录，不能认可处置')
        with evidence.citation_validation():
            verify_finding_delivery(evidence,row,exposed[key]['required_sources'],digest(str(directory.resolve())))
        # 先锁定独立判断，再离线比较；不把初评差异反馈给模型诱导它改到一致。
        saved[key] = dict(row, independent_state=state,independent_level=level,input_sha256=supplied_sha,
                          judgment_context_id=digest(str(directory.resolve())),
                         comparison_status=('matched' if same else 'disagreed') if target['kind'] == 'observation' else 'not_applicable')
        incoming.add(key)
    save(path, saved)
    return dict(saved=len(incoming), remaining=len(target_map)-len(saved))


def dispatch(directory, operation, args):
    directory = Path(directory)
    protocol.verify(directory)
    if (directory/'submitted.json').exists():
        raise ValueError('复核已冻结，不覆盖结果')
    evidence = Evidence(directory)
    try:
        if operation in {'claim_sources','claim_source_overview'}:
            from .candidate_task_sources import page as source_page,overview as source_overview
            fields(args,('task_id','cursor','expected_scope_sha256'))
            _,_,saved,_=inputs(directory)
            task=next((task for task in saved['analysis']['tasks'] if task['id']==args['task_id']),None)
            if task is None:raise ValueError('复核材料读取须使用原候选已存task_id')
            reader=source_overview if operation=='claim_source_overview' else source_page
            value=reader(evidence,task,{key:args[key] for key in ('cursor','expected_scope_sha256')})
            return protocol.record_read(directory,evidence,'task_claim_source_overview' if operation=='claim_source_overview' else 'task_claim_sources',args,value)
        if operation in {'task_claim','finish_claims','read_claims'}:
            from .candidate_review_claims import dispatch as claim_dispatch
            parent,_,saved,_=inputs(directory)
            return claim_dispatch(directory,evidence,parent,saved,
                {'task_claim':'claim','finish_claims':'finish','read_claims':'read'}[operation],args)
        if operation=='next_page':
            fields(args,())
            return next_page(directory,evidence)
        if operation=='progress':
            fields(args,())
            _,_,_,targets=inputs(directory)
            staged=protocol.load(directory/'candidate-review-staged.json') if (directory/'candidate-review-staged.json').exists() else {}
            result=dict(total_targets=len(targets),saved_findings=len(staged),
                        next_cursor=next((index for index,target in enumerate(targets) if target['id'] not in staged),None),records=[])
            return protocol.record_read(directory,evidence,'candidate_review_progress',args,result)
        if operation == 'page':
            return page(directory, evidence, args)
        if operation == 'target_evidence':
            return read_target_evidence(directory,evidence,args)
        if operation == 'record_search':
            from .candidate_record_search import dispatch as search_record
            return search_record(directory, evidence, args)
        if operation == 'group':
            return protocol.dispatch(directory, 'group', args)
        if operation == 'batch':
            return protocol.dispatch(directory,'batch',args)
        if operation=='context':
            fields(args,('event_id','cursor','scope') if 'scope' in args else ('event_id','cursor'))
            if type(args['cursor']) is not int or args['cursor']<0:
                raise ValueError('上下文游标无效')
            return protocol.record_read(directory,evidence,'task_context',dict(args,review_context=True),protocol.task_context(evidence,args['event_id'],args['cursor'],args.get('scope')))
        if operation=='execution_sources':
            from .candidate_agent import dispatch as candidate_dispatch
            return candidate_dispatch(directory,operation,args)
        if operation=='challenge':
            fields(args,('target_id','cursor'))
            _,_,_,targets=inputs(directory)
            target=next((target for target in targets if target['id']==args['target_id'] and target['kind']=='challenge'),None)
            if target is None or type(args['cursor']) is not int or args['cursor']<0:
                raise ValueError('抽查来源或游标无效')
            aliases=target['value']['event_ids'];cursor=args['cursor']
            result=dict(records=[],next_cursor=None);index=cursor
            for alias in aliases[cursor:]:
                pieces=protocol.edge_records(evidence,alias,200)
                candidate=dict(records=result['records']+pieces,next_cursor=index+1 if index+1<len(aliases) else None)
                if len(json.dumps(candidate_wire.encode(candidate),ensure_ascii=False).encode())>22000:
                    if not result['records']:raise ValueError('单条抽查来源超过容量，需定向补读')
                    break
                result=candidate;index+=1
            result['next_cursor']=index if index<len(aliases) else None
            return protocol.record_read(directory,evidence,'task_context',args,result)
        if operation == 'read':
            fields(args, ('event_id','start','max_chars'))
            return protocol.record_read(directory,evidence,'read',args,evidence.read(**args))
        if operation == 'records':
            from .candidate_record_batch import read
            return read(directory, evidence, args)
        if operation == 'findings':
            progress=save_findings(directory, evidence, args)
            return next_page(directory,evidence,progress=progress) if protocol.compact_contract(directory) else progress
        if operation == 'save_page':
            fields(args,('findings','next_cursor'))
            ids={row['target_id'] for row in args['findings']}
            staged=protocol.load(directory/'candidate-review-staged.json') if (directory/'candidate-review-staged.json').exists() else {}
            matched=False
            for file in (directory/'reads').glob('candidate-task_context-*.json'):
                proof=protocol.load(file)
                targets={row['target_id'] for row in proof['result'].get('targets',[])}
                if (targets and ids<=targets and targets<=set(staged)|ids and proof['result'].get('next_cursor')==args['next_cursor']
                        and digest(proof['result'])==proof['result_sha256'] and evidence._exposed(proof['result_sha256'])):
                    matched=True
            if not matched:
                raise ValueError('保存并续读须处置本页全部目标，next_cursor须原样引用本页回执')
            progress=save_findings(directory,evidence,dict(findings=args['findings']))
            if args['next_cursor'] is None:
                return progress
            return page(directory,evidence,dict(cursor=args['next_cursor']))
        if operation != 'finish':
            raise ValueError('未知候选复核操作')
        fields(args, ('limitations',))
        if not isinstance(args['limitations'], list):
            raise ValueError('复核限制须为列表')
        for limit in args['limitations']:
            text(limit, 700)
        _, report, parent_saved, targets = inputs(directory)
        path = directory/'candidate-review-staged.json'
        findings = protocol.load(path) if path.exists() else {}
        if set(findings) != {target['id'] for target in targets}:
            raise ValueError('复核目标尚未全部处置，保持技术待完成')
        exposed=delivered_targets(directory,evidence)
        with evidence.citation_validation():
            for target_id,finding in findings.items():
                if target_id not in exposed:
                    raise ValueError('复核必要原文的交付证明不完整，不能完成')
                verify_finding_delivery(evidence,finding,exposed[target_id]['required_sources'],finding.get('judgment_context_id'))
        from .candidate_review_claims import guard as claim_guard, result as own_claims
        for target in targets:
            if target['kind']=='observation':
                finding=findings[target['id']]
                claim_guard(directory,parent_saved,target['value'],finding['independent_state'],finding['independent_level'])
        conflicts = [key for key,row in findings.items() if row['verdict'] != 'supported' or row['comparison_status'] == 'disagreed']
        parent,_,_,_=inputs(directory)
        unresolved=protocol.load(parent/'candidate-selection.json')['unresolved_navigation_groups']
        conflicts.extend('unresolved_navigation:'+key for key in unresolved)
        conflicts.extend('unresolved_execution:'+key for key in protocol.load(parent/'candidate-selection.json').get('unresolved_execution_tasks',[]))
        value = dict(version=protocol.VERSION, report_sha256=report['sha256'], findings=list(findings.values()),
                     status='needs_review' if conflicts else 'sampled_separate_session_model_agreement', conflicts=conflicts,
                     production_import_allowed=False, limitations=args['limitations'],
                     source_screening_unresolved=unresolved,review_scope=report['review_sampling'],
                     interpretation='另起会话的模型复核不构成独立人工真值，也不自动授权正式生产切换。')
        if 'claim_support' in parent_saved:value['claim_support']=own_claims(directory,parent_saved)
        save(directory/'submitted.json', value)
        save(directory/'validation.json', dict(candidate_sha256=digest(value)))
        return dict(state=value['status'], conflicts=len(conflicts), production_import_allowed=False)
    finally:
        evidence.close()


if __name__ == '__main__':
    if len(sys.argv)==3 and sys.argv[1]=='--tool-focus':
        print(json.dumps(submission_focus(Path(sys.argv[2])),ensure_ascii=False))
    else:
        request = json.load(sys.stdin)
        print(json.dumps(dispatch(Path(sys.argv[1]), request['operation'], request['args']), ensure_ascii=False))
