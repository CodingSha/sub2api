"""核验单次原文断言研究的真实提交与交付；不授予评分或正式发布资格。"""
from pathlib import Path
import json
from .candidate_jsonl import events as jsonl_events

from .candidate_release_evidence import model_deliveries,verify_model_delivery
from .rebuild import candidate_claim_support as claims
from .rebuild import candidate_wire
from .rebuild.candidate_review import missing_sources
from .rebuild.evidence import Evidence
from .rebuild.execution import audit
from .rebuild.inventory import file_fingerprint
from .rebuild.timeline import digest


load=claims.protocol.load


def verify_before_call(directory,number,required,*,phase='candidate_claim_support'):
    """只认可判断请求及此前的实际输入；后续补读不能追认先前未读。"""
    directory=Path(directory).resolve()
    context=digest(str(directory));row=dict(directory=str(directory),phase=phase,requests=number,context_id=context)
    delivered=model_deliveries([row],phase=phase)[context];pieces=[]
    for path in (directory/'reads').glob('*.json'):
        proof=load(path)
        if (Path(proof['input'].get('context_directory','')).resolve()==directory and proof['result_sha256'] in delivered
                and digest(proof['result'])==proof['result_sha256']):
            body=candidate_wire.decode(proof['result']);pieces.extend([body] if 'event_id' in body else body.get('records',[]))
    for window in required:
        cursor=window['start']
        for piece in sorted((p for p in pieces if p.get('event_id')==window['event_id'] and 'spans' in p),key=lambda p:p['start']):
            if piece['start']>cursor:break
            cursor=max(cursor,piece['end'])
        if cursor<window['end']:raise ValueError('必要原文没有在该断言提交之前进入实际模型请求，后续补读不能追认')


def verify(directory):
    directory=Path(directory).resolve();packet=claims.inputs(directory)
    if (directory/'program-only.json').exists():raise ValueError('程序夹具不能冒充真实断言研究')
    result=load(directory/'submitted.json');saved=load(directory/claims.STAGED)
    state=load(directory/'run-state.json');ledger=audit(directory,persist=False)
    if (result['status']!='claim_support_audited' or result['packet_sha256']!=packet['sha256']
            or result['score_changes_allowed'] is not False or result['production_import_allowed'] is not False
            or result['semantic_correctness_verified'] is not False
            or {r['id']:r for r in result['claims']}!=saved or len(result['claims'])!=len(saved)
            or load(directory/'validation.json')!=dict(candidate_sha256=digest(result))
            or not ledger['ready_for_semantic_review'] or ledger['unknown_requests'] or ledger['known_failures'] or ledger['issues']):
        raise ValueError('断言研究未完整结束或提交绑定不符')
    if (state.get('runtime')!='pi' or state.get('runtime_version')!='1.6.1' or state.get('reasoning_effort')!='high'
            or state.get('phase')!='candidate_claim_support' or state.get('request_limit')!=100
            or state.get('resume_requests')!=packet['inherited_requests']):raise ValueError('断言研究的真实执行身份或预算不符')
    snapshot=load(directory/'implementation-manifest.json')
    if state.get('contract_sha256')!=snapshot['files'].get('candidate_claim_contract.cjs'):raise ValueError('断言研究合同不属于真实冻结实现')
    for name,sha in snapshot['files'].items():
        if file_fingerprint(directory/'implementation/tools/zhiyongli/rebuild'/name)['sha256']!=sha:raise ValueError('断言研究冻结实现已改变')
    if load(directory/'execution-policy.json')!=dict(require_model_exposure=True):raise ValueError('断言研究不能放松真实模型交付合同')
    budget=load(directory/'execution-budget.json')
    if (budget!=dict(case_id=packet['case_id'],phase='candidate_claim_support',max_requests=100)
            or state.get('execution_budget_sha256')!=file_fingerprint(directory/'execution-budget.json')['sha256']):raise ValueError('断言研究预算与来源不一致')
    if any(r['status']!='completed' or r['http']!=200 or not r['response_id'] for r in ledger['requests']):raise ValueError('断言研究HTTP请求或响应身份不完整')
    events={};files={}
    for event in jsonl_events(directory/'events.ndjson',files):
        if event.get('type')!='tool_execution_end':continue
        if event['toolCallId'] in events:raise ValueError('断言工具执行终态重复')
        events[event['toolCallId']]=event
    raw_claims={};finishes=[];context=digest(str(directory))
    allowed_tools={'read_claim_material','read_record','search_record_text','save_claim_support','finish_analysis'}
    for number in range(1,state['requests']+1):
        request=load(directory/f'request-{number}.json')['payload'];response=load(directory/f'response-{number}.json')
        if ((request.get('reasoning_effort') or request.get('reasoning',{}).get('effort'))!='high'
                or load(directory/f'assistant-{number}.json')!=response):raise ValueError('断言研究请求或原始响应不符')
        names={tool['function']['name'] for tool in request.get('tools',[])}
        if names!=allowed_tools:raise ValueError('断言研究混入旧评分工具或缺少约定工具')
        for call in response.get('content',[]):
            if call.get('type')!='toolCall':continue
            if call['name'] not in allowed_tools:raise ValueError('断言研究执行了未授权工具')
            if call['name'] not in {'save_claim_support','finish_analysis'}:continue
            event=events.get(call['id'])
            if event is None or event.get('toolName')!=call['name']:raise ValueError('断言提交缺少真实工具终态')
            if event.get('isError') is not False:continue
            if call['name']=='save_claim_support':raw_claims.setdefault(digest(call['arguments']),(call['arguments'],number))
            else:finishes.append(call['arguments'])
    if not any(v['coverage']==result['coverage'] and v['limitations']==result['limitations'] for v in finishes):
        raise ValueError('断言收口没有对应原始模型参数')
    rows=[dict(directory=str(directory),phase='candidate_claim_support',requests=state['requests'],context_id=context)]
    evidence=Evidence(directory)
    try:
        verify_model_delivery(directory,evidence,model_deliveries(rows,phase='candidate_claim_support'))
        if missing_sources(evidence,[*packet['goal_windows'],*packet['artifact_windows']],context_id=context):raise ValueError('实际问题和答复未完整进入判断会话')
        for row in saved.values():
            matched=raw_claims.get(row['input_sha256']);raw,number=matched if matched else (None,None)
            if raw is None or row['judgment_context_id']!=context or raw!={k:row[k] for k in claims.CLAIM_FIELDS}:
                raise ValueError('已存断言没有对应真实成功模型提交')
            claims.refs(evidence,row['artifact_refs'],{w['event_id'] for w in packet['artifact_windows']})
            claims.refs(evidence,row['goal_refs'],{w['event_id'] for w in packet['goal_windows']},packet['goal_windows'])
            for key in ('source_refs','scope_refs'):claims.refs(evidence,row[key],set(packet['source_aliases']))
            required=[*packet['goal_windows'],*packet['artifact_windows']]
            references=[ref for key in ('artifact_refs','goal_refs','source_refs','scope_refs') for ref in row[key]]
            for ref in references:
                proof=evidence.cite(ref);required.append(dict(event_id=proof['record_alias'],start=proof['start'],end=proof['end']))
            required.extend(claims.source_context(evidence,references))
            verify_before_call(directory,number,required)
        for row in result['coverage']:
            claims.refs(evidence,row['goal_refs'],{w['event_id'] for w in packet['goal_windows']},packet['goal_windows'])
    finally:evidence.close()
    # 单独对齐所有继承段；旧输出截断保留为失败，不因新诊断完成而追认。
    segments=[];seen=set();current=directory
    while True:
        if current in seen:raise ValueError('断言研究的预算继承形成循环')
        seen.add(current);s=load(current/'run-state.json');v=audit(current,persist=False)
        if v['unknown_requests'] or v['issues'] or v['cumulative_requests']!=s['requests']+s.get('resume_requests',0):raise ValueError('断言研究继承链有未知请求或账簿错误')
        segments.append(dict(directory=str(current),phase=s['phase'],state=s['state'],requests=s['requests'],cumulative_requests=v['cumulative_requests'],known_failures=v['known_failures']))
        for p in current.glob('*.json'):files[str(p)]=file_fingerprint(p)['sha256']
        for folder in ('reads','exposures'):
            for p in (current/folder).glob('*.json'):files[str(p)]=file_fingerprint(p)['sha256']
        if (current/'events.ndjson').exists():files[str(current/'events.ndjson')]=file_fingerprint(current/'events.ndjson')['sha256']
        note_path=current/'resume-parent.json'
        if not note_path.exists():
            if s.get('resume_requests',0):raise ValueError('用量继承缺少父执行')
            break
        note=load(note_path);parent=Path(note['directory']).resolve();parent_state=load(parent/'run-state.json')
        if s.get('resume_requests',0)!=note['cumulative_requests'] or note['cumulative_requests']!=parent_state['requests']+parent_state.get('resume_requests',0):raise ValueError('断言研究清零了原用量')
        for name,sha in note['files'].items():
            if file_fingerprint(parent/name)['sha256']!=sha:raise ValueError('原执行继承绑定发生变化')
        current=parent
    if sum(s['requests'] for s in segments)!=ledger['cumulative_requests'] or ledger['cumulative_requests']>100:raise ValueError('断言研究累计用量不一致或超过100')
    claims.inputs(directory)
    if any(file_fingerprint(Path(p))['sha256']!=sha for p,sha in files.items()):raise ValueError('核验期间原件发生变化')
    return dict(version='zhiyongli-claim-evidence-20261208.1',state='claim_model_calls_verified',claims=len(saved),
        result_sha256=digest(result),cumulative_requests=ledger['cumulative_requests'],new_requests=state['requests'],
        known_failed_requests_in_chain=sum(s['known_failures'] for s in segments),segments=list(reversed(segments)),files_sha256=files,
        score_changes_allowed=False,full_reviewed_evidence_verified=False,semantic_correctness_verified=False,production_import_allowed=False)
