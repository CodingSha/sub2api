"""绑定候选断言的原生提交、实际交付和评分先后；不证明模型语义正确。"""
from pathlib import Path
import json
from .candidate_jsonl import events as jsonl_events

from .rebuild import candidate_task_claims as claims, candidate_decision, candidate_payload, candidate_grading
from .rebuild.evidence import Evidence
from .rebuild.inventory import file_fingerprint
from .rebuild.timeline import digest


def verify(parent, rows, saved, files, *, phase='candidate_assessment'):
    from . import candidate_claim_evidence
    from .candidate_claim_evidence import verify_before_call
    for path in (Path(__file__),Path(candidate_claim_evidence.__file__)):
        files[str(path)]=file_fingerprint(path)['sha256']
    parent=Path(parent);values=claims.state(parent,saved);calls={};scores=[];order=0
    for row in rows:
        if row['phase']!=phase:continue
        directory=Path(row['directory']);ended={}
        for event in jsonl_events(directory/'events.ndjson',files):
            if event.get('type')=='tool_execution_end':
                if event['toolCallId'] in ended:raise ValueError('断言工具执行终态重复')
                ended[event['toolCallId']]=event
        for number in range(1,row['requests']+1):
            for call in claims.protocol.load(directory/f'response-{number}.json').get('content',[]):
                score_tools=({'save_review_page','save_review_findings'} if phase=='candidate_independent_review'
                             else {'save_quality_batch','save_quality_item',*candidate_grading.TOOLS})
                if call.get('type')!='toolCall' or call.get('name') not in {'save_task_claim','finish_task_claims',*score_tools}:continue
                event=ended.get(call['id'])
                if event is None or event.get('toolName')!=call['name']:raise ValueError('断言或评分提交缺少真实工具终态')
                if event.get('isError') is not False:continue
                order+=1;args=call['arguments']
                if call['name'] in {'save_task_claim','finish_task_claims'}:
                    calls.setdefault((row['context_id'],call['name'],digest(args)),(directory,number,order,args))
                elif phase=='candidate_independent_review':
                    for finding in args['findings']:
                        pieces=finding['target_id'].split(':')
                        if len(pieces)!=4 or pieces[0]!='observation' or pieces[3]!='E13':continue
                        task_id,code=pieces[2:];facts={f['id']:f for t in saved['analysis']['tasks'] if t['id']==task_id for f in t['process']}
                        scores.append((dict(task_id=task_id,facet_code=code,
                            decision=candidate_payload.decision(code,finding['decision'],facts)),order))
                else:
                    if call['name'] in candidate_grading.TOOLS:args=candidate_grading.verified_batch(call['name'],args,directory,files)
                    items=([dict(item,observations=[dict(o,task_id=args['task_id']) for o in item['observations']]) for item in args['items']]
                           if call['name']=='save_quality_batch' or call['name'] in candidate_grading.TOOLS else [args])
                    for item in items:
                        for observation in candidate_payload.quality(item,saved)['observations']:
                            scores.append((observation,order))
    tasks={task['id']:task for task in saved['analysis']['tasks']};finished={}
    expected_claims={digest(dict(task_id=task_id,claim=claims.input_claim(parent,claim)))
                     for task_id,row in values.items() for claim in row['claims'].values()}
    if expected_claims!={sha for (_,name,sha) in calls if name=='save_task_claim'}:
        raise ValueError('已成功提交的断言与最终保存范围不一致，不能丢弃不利断言')
    for task_id,row in values.items():
        completion=row.get('completion')
        if completion is None:raise ValueError('断言未收口，不能封装')
        path=parent/claims.FILE;files[str(path)]=file_fingerprint(path)['sha256']
        finished[task_id]=[]
        for claim in row['claims'].values():
            args=dict(task_id=task_id,claim=claims.input_claim(parent,claim))
            matched=calls.get((claim['judgment_context_id'],'save_task_claim',digest(args)))
            if matched is None:raise ValueError('断言没有对应原始成功模型提交')
            directory,number,position,_=matched;evidence=Evidence(directory)
            try:
                normalized=claims.normalize(evidence,tasks[task_id],args['claim'])
                refs=[*tasks[task_id]['goal_refs'],*claim['artifact_refs']]
                from .rebuild.candidate_construction_evidence import references as construction_refs
                refs.extend(construction_refs(claim))
                refs.extend(ref for part in claim['parts'] for key in ('artifact_refs','goal_refs','source_refs','scope_refs') for ref in part[key])
                refs.extend(ref for part in claim['parts'] for ref in part['support_check']['refs'])
                required=[]
                for ref in refs:
                    proof=evidence.cite(ref);required.append(dict(event_id=proof['record_alias'],start=proof['start'],end=proof['end']))
                for event in {ref['event_id'] for ref in claim['artifact_refs']}:
                    source=evidence._row(event)
                    if 0<source['chars']<=4000 and not claims.protocol.focused_review(directory):
                        required.append(dict(event_id=evidence.reverse[source['id']],start=0,end=source['chars']))
                required.extend(claims.heading_requirements(evidence,refs))
                if 'construction' in claim:
                    from .rebuild.candidate_construction_evidence import validate as validate_construction
                    required.extend(validate_construction(evidence,tasks[task_id],normalized)['required_sources'])
                if claims.revision_required(evidence,78):
                    from .rebuild.candidate_task_sources import build,requirements
                    scope=build(evidence,tasks[task_id])
                    if scope!=claims.frozen_source_scope(directory,tasks[task_id]):
                        raise ValueError('原生断言的来源范围不同于冻结选材')
                    if not claims.protocol.focused_review(directory):required.extend(requirements(scope))
                verify_before_call(directory,number,required,phase=phase)
            finally:evidence.close()
            finished.setdefault(task_id,[]).append(position)
        matched=calls.get((completion['judgment_context_id'],'finish_task_claims',completion['input_sha256']))
        if matched is None:raise ValueError('断言收口没有对应原始成功模型提交')
        directory,number,position,args=matched
        if args!=dict(task_id=task_id,coverage=completion['coverage'],limitations=completion['limitations']) or any(p>=position for p in finished[task_id]):
            raise ValueError('断言收口没有发生在全部断言保存之后')
        if {key for key,claim in row['claims'].items() if not claims.is_context(claim)}!={ref['claim_id'] for entry in completion['coverage'] for ref in entry['part_refs']}:
            raise ValueError('断言收口未覆盖全部已存断言组')
        finished[task_id]=position
    for observation,position in scores:
        if claims.protocol.focused_review(parent) and observation['facet_code']!='E13':
            continue
        state,level=candidate_decision.derive(observation['facet_code'],observation['decision'])
        claims.guard(parent,saved,observation,state,level)
        if observation['task_id'] not in finished or finished[observation['task_id']]>=position:
            raise ValueError('评分先于本任务的产物核查收口，后补依据不能追认')
    if saved.get('claim_support',{})!=values:raise ValueError('候选断言检查点未绑定最终正文')
    return sum(len(row['claims']) for row in values.values())
