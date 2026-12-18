"""独立绑定分歧意见、实际模型提交与阅读证明；不冒充最终同版发布证据。"""
from copy import deepcopy
import json
from pathlib import Path
from .candidate_jsonl import events as jsonl_events

from .candidate_release_evidence import model_deliveries, verify_model_delivery
from .rebuild import candidate_resolution as resolution, candidate_protocol as protocol, candidate_payload, candidate_decision
from .rebuild.candidate_review import verify_finding_delivery
from .rebuild.evidence import Evidence
from .rebuild.execution import audit
from .rebuild.inventory import file_fingerprint
from .rebuild.timeline import digest


load=protocol.load


def verify(directory):
    directory=Path(directory).resolve();packet=resolution.inputs(directory)
    if not (directory/'submitted.json').exists():raise ValueError('分歧处理尚未完整提交')
    result=load(directory/'submitted.json');saved=load(directory/resolution.STAGED)
    if (result['status']!='resolution_proposal_complete' or result['unresolved']
            or saved!={r['target_id']:r for r in result['findings']}
            or set(saved)!={t['id'] for t in packet['targets']}
            or result['packet_sha256']!=packet['sha256']
            or result['parent_report_sha256']!=packet['report_sha256'] or result['review_sha256']!=packet['review_sha256']
            or load(directory/'validation.json')!=dict(candidate_sha256=digest(result))):
        raise ValueError('分歧提交未完整或保存意见与提交不一致')
    rows=[];files={};seen=set();current=directory;calls={};checkpoints={};implementations=[]
    while True:
        if current in seen:raise ValueError('分歧执行继承形成循环')
        seen.add(current)
        if any((current/name).exists() for name in ('program-only.json','finish-replay.json','derived-period.json')):
            raise ValueError('程序替身不能冒充真实模型分歧证据')
        state=load(current/'run-state.json');ledger=audit(current,persist=False)
        if (state.get('runtime')!='pi' or state.get('runtime_version')!='1.6.1' or state.get('reasoning_effort')!='high'
                or state.get('request_limit')!=100 or ledger['unknown_requests'] or ledger['issues']
                or ledger['cumulative_requests']!=state['requests']+state.get('resume_requests',0)):
            raise ValueError('分歧执行身份、请求终态或累计用量不符')
        if state['state']=='paused' or (state['state']=='needs_review' and state['requests']==0):
            from .reviewed_pause import continuation
            if not rows:raise ValueError('窗口暂停不能替代裁定完成')
            continuation(current,Path(rows[-1]['directory']))
        elif state['state'] not in {'completed','context_budget_exhausted','time_budget_exhausted','stage_checkpoint','output_limit','needs_review'}:
            raise ValueError('执行仍在途或缺少已知终态')
        context=digest(str(current));events={}
        eventfile=current/'events.ndjson'
        if eventfile.exists():
            for event in jsonl_events(eventfile,files):
                if event.get('type')!='tool_execution_end':continue
                key=event['toolCallId']
                if key in events:raise ValueError('模型工具执行终态重复')
                events[key]=event
        if state['requests']:
            snapshot=load(current/'implementation-manifest.json');implementations.append(snapshot['files'])
            contract={'candidate_assessment':'candidate_contract.cjs','candidate_independent_review':'candidate_review_contract.cjs',
                      'candidate_adjudication':'candidate_resolution_contract.cjs'}.get(state['phase'])
            if contract is None or state.get('contract_sha256')!=snapshot['files'].get(contract):raise ValueError('真实执行合同不属于冻结实现')
            for name,sha in snapshot['files'].items():
                path=current/'implementation/tools/zhiyongli/rebuild'/name
                if file_fingerprint(path)['sha256']!=sha:raise ValueError('原冻结实现已改变')
        for number in range(1,state['requests']+1):
            request=load(current/f'request-{number}.json');response=load(current/f'response-{number}.json')
            if ((request['payload'].get('reasoning_effort') or request['payload'].get('reasoning',{}).get('effort'))!='high'
                    or load(current/f'assistant-{number}.json')!=response):raise ValueError('真实请求推理强度或响应与会话提交不一致')
            if state['phase']!='candidate_adjudication':continue
            for call in response.get('content',[]):
                if call.get('type')!='toolCall' or call.get('name') not in {'save_resolution_findings','save_resolution_requirement'}:continue
                event=events.get(call.get('id'))
                if event is None or event.get('toolName')!=call['name']:raise ValueError('分歧意见缺少实际工具执行终态')
                if event.get('isError') is not False:continue
                args=call['arguments']
                if call['name']=='save_resolution_findings':
                    for finding in args['findings']:calls[(context,digest(finding))]=finding
                else:checkpoints[(context,args['target_id'],args['index'],digest(args['requirement']))]=args['requirement']
        for p in current.glob('*.json'):files[str(p)]=file_fingerprint(p)['sha256']
        if eventfile.exists():files[str(eventfile)]=file_fingerprint(eventfile)['sha256']
        for folder in ('reads','exposures'):
            for p in (current/folder).glob('*.json'):files[str(p)]=file_fingerprint(p)['sha256']
        rows.append(dict(directory=str(current),context_id=context,phase=state['phase'],requests=state['requests'],
            cumulative_requests=ledger['cumulative_requests'],state=state['state'],known_failures=ledger['known_failures']))
        parentfile=current/'resume-parent.json'
        if not parentfile.exists():
            if state.get('resume_requests',0):raise ValueError('继承用量缺少来源')
            break
        note=load(parentfile);parent=Path(note['directory']).resolve();parent_state=load(parent/'run-state.json')
        if note['cumulative_requests']!=parent_state['requests']+parent_state.get('resume_requests',0) or state.get('resume_requests',0)!=note['cumulative_requests']:
            raise ValueError('分歧执行重置了已用预算')
        for name,sha in note['files'].items():
            if file_fingerprint(parent/name)['sha256']!=sha:raise ValueError('分歧恢复绑定的父执行原件已改变')
        current=parent
    if sum(r['requests'] for r in rows)!=rows[0]['cumulative_requests'] or rows[0]['cumulative_requests']>100:
        raise ValueError('完整继承链用量不一致或超出100次')
    delivery=model_deliveries(rows,phase='candidate_adjudication');evidence=Evidence(directory)
    targets={t['id']:t for t in packet['targets']};condition_rows=load(directory/resolution.REQUIREMENTS) if (directory/resolution.REQUIREMENTS).exists() else {}
    try:
        verify_model_delivery(directory,evidence,delivery)
        for key,row in saved.items():
            target=targets[key];context=row['judgment_context_id'];raw=calls.get((context,row['input_sha256']))
            if raw is None:raise ValueError('保存的分歧意见没有对应真实成功模型提交')
            origin=next((r for r in rows if r['context_id']==context),None)
            origin_evidence=Evidence(Path(origin['directory']))
            try:material=resolution.delivered(Path(origin['directory']),origin_evidence).get(key)
            finally:origin_evidence.close()
            if material is None or {k:v for k,v in material.items() if k!='requirement_checkpoints'}!=target:
                raise ValueError('分歧目标材料没有在原判断会话实际交付或已改变')
            expected=deepcopy(raw)
            if target['kind']=='observation':
                facts={f['id']:f for f in target['task']['process']}
                expected['decision']=candidate_payload.decision(target['facet_code'],expected['decision'],facts)
            if expected!={name:row[name] for name in raw}:raise ValueError('分歧保存字段偏离原始模型参数')
            required_sources=target.get('required_sources',target.get('value',{}).get('required_sources',[]))
            verify_finding_delivery(evidence,row,[*required_sources,*resolution.artifact_windows(packet,evidence)],context)
            if target['kind']=='observation' and 'requirement_checkpoints_sha256' in row:
                values=condition_rows.get(key,[])
                if digest(values)!=row['requirement_checkpoints_sha256'] or [r['requirement'] for r in values]!=row['decision']['requirements']:
                    raise ValueError('分歧条件检查点与最终判断不一致')
                for index,condition in enumerate(values):
                    original=checkpoints.get((condition['judgment_context_id'],key,index,condition['input_sha256']))
                    if original is None:raise ValueError('条件检查点缺少真实成功模型提交')
                    normalized=deepcopy(original)
                    if normalized['condition']=='@core':normalized['condition']=candidate_decision.policy()['required_core'][target['facet_code']]
                    normalized['support_refs']=candidate_payload.references(normalized['support_refs'],facts)
                    if normalized!=condition['requirement']:raise ValueError('条件检查点偏离原始模型参数')
                    verify_finding_delivery(evidence,dict(refs=normalized['support_refs'],decision=None),
                        [*required_sources,*resolution.artifact_windows(packet,evidence)],condition['judgment_context_id'])
        if any(file_fingerprint(Path(p))['sha256']!=sha for p,sha in files.items()):raise ValueError('核验期间执行原件发生变化')
    finally:evidence.close()
    same=bool(implementations) and all(v==implementations[0] for v in implementations)
    return dict(version='zhiyongli-resolution-evidence-20261208.1',state='research_resolution_model_calls_verified',
        resolution_sha256=digest(result),targets=len(saved),condition_checkpoints=sum(len(v) for v in condition_rows.values()),
        cumulative_requests=rows[0]['cumulative_requests'],known_failed_requests=sum(r['known_failures'] for r in rows),
        same_implementation_chain=same,segments=list(reversed(rows)),files_sha256=files,
        full_reviewed_evidence_verified=False,semantic_correctness_verified=False,production_import_allowed=False)
