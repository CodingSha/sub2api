"""核验真实初评及独立复核的完整证据；尚不登记正式规则或写入生产。"""
import argparse
from copy import deepcopy
import json
from pathlib import Path
from tools.zhiyongli.candidate_jsonl import events as jsonl_events

from tools.zhiyongli.rebuild import candidate_protocol as protocol, candidate_review, candidate_decision, candidate_payload
from tools.zhiyongli.rebuild.evidence import Evidence
from tools.zhiyongli.rebuild.execution import audit
from tools.zhiyongli.rebuild.inventory import file_fingerprint, save
from tools.zhiyongli.rebuild.timeline import digest


VERSION = 'zhiyongli-reviewed-evidence-20261207.2'
FINDING_FIELDS = ('target_id', 'verdict', 'decision', 'reason', 'refs')
QUALITY_FIELDS = ('task_id', 'facet_code', 'fact_ids', 'context_fact_ids', 'decision',
                  'reason', 'evidence_state', 'evidence_note', 'limitations', 'responsibility', 'excellence')
OBSERVATION_MATERIAL = {'task_id', 'task_title', 'facet_code', 'criterion', 'facts', 'behavior_gate',
                        'task_context', 'stage_policy', 'capabilities'}


def load(path):
    return json.loads(path.read_text())


def execution_chain(directory, *, require_provider_tools=False, require_http_body=False,
                    include_adjudication=False):
    """逐段对账；仅显式证明零本地提交的5xx可保留未知成本后继续。"""
    rows = []; seen = set(); current = directory.resolve(); files = {}; implementation = None; recoveries = {}; capacity_proof=None
    while True:
        if current in seen:
            raise ValueError('执行继承形成循环')
        seen.add(current)
        if any((current/name).exists() for name in ('program-only.json', 'finish-replay.json', 'derived-period.json',
                                                   'fact-revision-parent.json', 'review-inheritance.json')):
            raise ValueError('发布证据只接受原生完整执行，不接纳程序重放或修订替身')
        state = load(current/'run-state.json'); ledger = audit(current, persist=False)
        repair_files=[name for name in ('capacity-recovery.json','hint-recovery.json') if (current/name).exists()]
        if len(repair_files)>1:
            raise ValueError('同一原错误不能叠加两种程序恢复')
        if repair_files:
            repair_file=repair_files[0]
            if capacity_proof is None:
                if repair_file=='hint-recovery.json':
                    from .rebuild.candidate_hint_recovery import verify_frozen_recovery
                else:
                    from .rebuild.candidate_capacity_recovery import verify_frozen_recovery
                proof,reservation=verify_frozen_recovery(current)
                capacity_proof=dict(proof=proof,proof_sha256=digest(proof),
                    continuation_context_id=digest(proof['root_recovery_directory']))
                files.update(proof['files'])
                files[str(reservation)]=file_fingerprint(reservation)['sha256']
            if load(current/repair_file)!=dict(capacity_proof['proof'],sha256=capacity_proof['proof_sha256']):
                raise ValueError('容量故障恢复证明在继承中漂移')
            files[str(current/repair_file)]=file_fingerprint(current/repair_file)['sha256']
        capacity=capacity_proof if capacity_proof and str(current)==capacity_proof['proof']['parent'] else None
        capacity_prefix=capacity_proof and str(current)in{r['directory']for r in capacity_proof['proof']['segments']}
        if (current/'transport-recovery.json').exists():
            from .candidate_transport_recovery import verify_recovery
            proof,reservation=verify_recovery(current)
            parent=Path(proof['parent']).resolve()
            if parent in recoveries:raise ValueError('同一传输失败不能有多个恢复分支')
            recoveries[parent]=dict(proof=proof,proof_sha256=digest(proof),continuation_context_id=digest(str(current)))
            for path in (current/'transport-recovery.json',reservation):
                files[str(path)]=file_fingerprint(path)['sha256']
        transport=recoveries.get(current)
        output_failure=transport and transport['proof']['upstream_generation_outcome']=='known_truncated'
        pause = None
        if state['state']=='paused' or (state['state']=='needs_review' and state['requests']==0):
            from .reviewed_pause import continuation
            if not rows or capacity or transport or protocol.VERSION != 'zhiyongli-evidence-candidate-20261210.116':
                raise ValueError('窗口暂停不能替代已完成的评审')
            pause = continuation(current, Path(rows[-1]['directory']))
        if require_provider_tools and state.get('provider_tool_deltas_recorded') is not True:
            raise ValueError('本版完整证据缺少SDK拼接前工具参数片段记录开关')
        if require_http_body and state.get('http_body_recorded') is not True:
            raise ValueError('本版完整证据缺少SSE解析前HTTP正文记录开关')
        if (state.get('runtime') != 'pi' or state.get('runtime_version') != '1.6.1'
                or state.get('model') != 'deepseek-v4.1-flash-local' or state.get('reasoning_effort') != 'high'
                or state.get('request_limit') != 100 or (pause is None and not 0 < state['requests'] <= 100)
                or ledger['unknown_requests'] != (1 if transport and not output_failure else 0)
                or ledger['known_failures'] != (1 if output_failure else 0) or ledger['issues']
                or ledger['cumulative_requests'] != state.get('resume_requests', 0)+state['requests']):
            raise ValueError('原生执行身份、请求终态或累计预算不符')
        phases = {'candidate_assessment', 'candidate_independent_review'}
        if include_adjudication:
            phases.add('candidate_adjudication')
        if state['phase'] not in phases:
            raise ValueError('执行阶段不属于候选初评或独立复核')
        boundary=None;stage=None
        if state['state']=='time_budget_exhausted':
            from .rebuild.execution import time_boundary
            boundary=time_boundary(current,state)
        if state['state']=='stage_checkpoint':
            from .rebuild.execution import stage_boundary
            stage=stage_boundary(current,state)
        if not pause and state['state'] not in {'completed', 'context_budget_exhausted','time_budget_exhausted','stage_checkpoint'} and not (
                transport and state['state'] in {'needs_receipt_review','output_limit'} or capacity and state['state']=='needs_review'):
            raise ValueError('执行含未完成故障，不能封装')
        budget = load(current/'execution-budget.json'); manifest = load(current/'manifest.json')
        if (budget != dict(case_id=manifest['case_id'], phase=state['phase'], max_requests=100)
                or state.get('execution_budget_sha256') != file_fingerprint(current/'execution-budget.json')['sha256']
                or load(current/'execution-policy.json') != dict(require_model_exposure=True)):
            raise ValueError('真实预算或模型交付合同被改变')
        snapshot = load(current/'implementation-manifest.json')
        if implementation is None:
            implementation = snapshot['files']
        if implementation != snapshot['files'] and not (capacity_prefix and snapshot['files']==capacity_proof['proof']['old_implementation']
                and implementation==capacity_proof['proof']['new_implementation']):
            raise ValueError('初评和复核没有沿同一冻结实现执行')
        contract = {'candidate_assessment':'candidate_contract.cjs',
                    'candidate_independent_review':'candidate_review_contract.cjs',
                    'candidate_adjudication':'candidate_resolution_contract.cjs'}[state['phase']]
        if state.get('contract_sha256') != snapshot['files'][contract]:
            raise ValueError('实际执行的工具合同与冻结实现不符')
        for name, sha in snapshot['files'].items():
            if file_fingerprint(current/'implementation/tools/zhiyongli/rebuild'/name)['sha256'] != sha:
                raise ValueError('冻结实现被改变')
        artifacts = ['run-state.json', 'execution-policy.json', 'execution-budget.json', 'implementation-manifest.json',
                     'manifest.json']
        if boundary is not None:artifacts.append('time-boundary.json')
        if pause:
            artifacts.extend(['events.ndjson',f"assistant-{state['requests']+1}.json"])
            if not state['requests']:artifacts.append('review-required.json')
        if stage is not None:artifacts.extend(['stage-boundary.json',*stage['files']])
        if (current/'prior-source-hints.json').exists():artifacts.append('prior-source-hints.json')
        if transport:
            artifacts.extend(transport['proof']['files'])
        for request in ledger['requests']:
            number = request['number']; payload = load(current/f'request-{number}.json')['payload']
            failed=transport and number==transport['proof']['failed_request']
            if ((payload.get('reasoning_effort') or payload.get('reasoning', {}).get('effort')) != 'high'
                    or not failed and (request['status'] != 'completed' or request['http'] != 200 or not request['response_id'])):
                raise ValueError('实际HTTP或模型请求证明不完整')
            if load(current/f'assistant-{number}.json') != load(current/f'response-{number}.json'):
                raise ValueError('会话工具提交与真实响应回执不一致')
            artifacts.extend(f'{prefix}-{number}.json' for prefix in ('request', 'response', 'http', 'assistant'))
            if failed:continue  # 原错误正文及零工具提交已由verify_recovery重新核验，不改写为成功SSE。
            if state.get('provider_tool_deltas_recorded'):
                from .candidate_provider_tools import verify as verify_provider_tools
                artifacts.extend(path.name for path in verify_provider_tools(current,number,load(current/f'response-{number}.json')))
            if state.get('http_body_recorded'):
                from .candidate_http_body import verify as verify_http_body
                artifacts.extend(path.name for path in verify_http_body(current, number))
        parent_path = current/'resume-parent.json'
        if parent_path.exists():
            parent_note = load(parent_path); parent = Path(parent_note['directory']).resolve()
            parent_state = load(parent/'run-state.json')
            used = parent_state.get('resume_requests', 0)+parent_state['requests']
            if parent_note['cumulative_requests'] != used or state.get('resume_requests', 0) != used:
                raise ValueError('上下文或复核恢复清零了已用预算')
            artifacts.append('resume-parent.json')
        elif state.get('resume_requests', 0):
            raise ValueError('继承用量缺少原执行链')
        if 'inherited_tool_errors' in state:
            expected=(parent_state.get('tool_errors',0) if parent_path.exists() and parent_state['phase']==state['phase'] else 0)
            errors=sum(event.get('type')=='tool_execution_end' and bool(event.get('isError'))
                       for event in jsonl_events(current/'events.ndjson',files))
            corrected=state.get('corrected_program_tool_errors',0)
            if corrected and (not capacity_proof or capacity_prefix or state['phase']!='candidate_assessment'
                    or corrected!=capacity_proof['proof']['corrected_program_tool_errors']
                    or state.get('effective_tool_errors')!=state['tool_errors']-corrected):
                raise ValueError('程序容量故障归因缺少原生证明或发生漂移')
            if capacity:corrected=capacity['proof']['corrected_program_tool_errors']
            if (state.get('inherited_tool_errors')!=expected or state.get('new_tool_errors')!=errors
                    or state.get('tool_errors')!=expected+errors or not 0<=state['tool_errors']-corrected<10):
                raise ValueError('同阶段工具错误次数被重置、漏记或已达止损')
        for name in artifacts:
            path = current/name; files[str(path)] = file_fingerprint(path)['sha256']
        rows.append(dict(directory=str(current), context_id=digest(str(current)), phase=state['phase'],
                         state=state['state'], requests=state['requests'], inherited_requests=state.get('resume_requests', 0),
                         cumulative_requests=ledger['cumulative_requests'], ledger_sha256=digest(ledger),
                         **(dict(tool_errors=state['tool_errors'],inherited_tool_errors=state['inherited_tool_errors'],new_tool_errors=state['new_tool_errors']) if 'inherited_tool_errors' in state else {}),
                         **(dict(corrected_program_tool_errors=corrected,effective_tool_errors=state['tool_errors']-corrected) if 'inherited_tool_errors' in state and corrected else {}),
                         **(dict(program_capacity_repair=capacity) if capacity else {}),
                         **(dict(window_pause=pause) if pause else {}),
                         **(dict(stage_checkpoint=stage) if stage is not None else {}),
                         **(dict(transport_failure=transport) if transport else {}),
                         **(dict(checkpoint_boundary=boundary) if boundary is not None else {})))
        if not parent_path.exists():
            break
        current = parent
    rows.reverse()
    for index,row in enumerate(rows):
        if 'program_capacity_repair'in row and (index+1==len(rows)or rows[index+1]['context_id']!=row['program_capacity_repair']['continuation_context_id']
                or rows[index+1]['phase']!=row['phase']):
            raise ValueError('容量故障缺少同阶段唯一恢复执行')
        if 'transport_failure' in row and (index+1==len(rows) or rows[index+1]['context_id']!=row['transport_failure']['continuation_context_id']
                or rows[index+1]['phase']!=row['phase']):
            raise ValueError('传输失败缺少同阶段的唯一后续执行')
    if rows[-1]['cumulative_requests'] > 100 or sum(row['requests'] for row in rows) != rows[-1]['cumulative_requests']:
        raise ValueError('完整执行链累计用量不一致或超过100次')
    return rows, files, implementation


def model_findings(rows):
    """找到模型原始工具参数，不以事后改写的意见文件代替真实提交。"""
    submitted = {}
    for row in rows:
        if row['phase'] != 'candidate_independent_review':
            continue
        directory = Path(row['directory'])
        for number in range(1, row['requests']+1):
            for call in load(directory/f'response-{number}.json').get('content', []):
                if call.get('type') != 'toolCall' or call.get('name') not in {'save_review_findings', 'save_review_page'}:
                    continue
                for finding in call.get('arguments', {}).get('findings', []):
                    submitted[(row['context_id'], digest(finding))] = finding
    return submitted


def verify_initial_quality_calls(rows, saved, evidence, files):
    """初评结果必须来自实际成功执行的模型调用；逐项绑定原文的原判断会话。"""
    from tools.zhiyongli.rebuild.quality_agent import capability
    from tools.zhiyongli.rebuild import candidate_agent
    from tools.zhiyongli.rebuild import candidate_grading
    expected={};empty=set();codes=set();expected_cases={}
    for row in rows:
        if row['phase']!='candidate_assessment':continue
        directory=Path(row['directory']);events=directory/'events.ndjson'
        files[str(events)]=file_fingerprint(events)['sha256']
        ended={}
        for event in jsonl_events(events,files):
            if event.get('type')!='tool_execution_end':continue
            key=event['toolCallId']
            if key in ended:raise ValueError('初评工具调用完成记录重复')
            ended[key]=event
        for number in range(1,row['requests']+1):
            for call in load(directory/f'response-{number}.json').get('content',[]):
                if call.get('type')!='toolCall' or call.get('name') not in {'save_quality_batch','save_quality_item',*candidate_grading.TOOLS}:continue
                event=ended.get(call.get('id'))
                if event is None or event.get('toolName')!=call['name']:
                    raise ValueError('初评评分缺少实际成功执行记录')
                if event.get('isError') is not False:continue
                args=deepcopy(call['arguments'])
                if call['name'] in candidate_grading.TOOLS:args=candidate_grading.verified_batch(call['name'],args,directory,files)
                if call['name']=='save_quality_batch' or call['name'] in candidate_grading.TOOLS:
                    items=[dict(item,observations=[dict(value,task_id=args['task_id']) for value in item['observations']],
                                capability_cases=[dict(value,task_id=args['task_id']) for value in item.get('capability_cases',[])])
                           for item in args['items']]
                else:items=[args]
                for item in items:
                    expanded=candidate_payload.quality(item,saved);code=expanded['item_code'];codes.add(code)
                    if not expanded['observations']:empty.add(code)
                    # 旧冻结实现无此合同；新实现须独立重验原始触发提交，不能只信保存后的案例。
                    if hasattr(candidate_agent,'check_capability_triggers'):
                        candidate_agent.check_capability_triggers(saved['analysis'],expanded['capability_cases'])
                    if hasattr(candidate_agent,'check_completed_steps'):
                        candidate_agent.check_completed_steps(evidence,saved['analysis'],expanded['capability_cases'])
                    cases=[capability(evidence,saved,value,**({'allow_generic_tool':True}
                           if value.get('capability_kind')=='tool' else {}),**({'select_case_refs':True} if any(
                             isinstance(ref,dict) for refs in [value['trigger_fact_ids'],value['definition_fact_ids'],value['execution_fact_ids'],
                               *[step['fact_ids'] for step in value['steps']]] for ref in refs) else {})) for value in expanded['capability_cases']]
                    if code=='E2':
                        # 沿既有合同复用此前E1已由模型提交的同任务案例，不把程序派生项误报为新判断。
                        tasks={value['task_id'] for value in expanded['observations']}
                        cases=[case for (old_code,_),case in expected_cases.items()
                               if old_code=='E1' and case['task_id'] in tasks]+cases
                    for case in cases:
                        key=(code,case['id'])
                        if key in expected_cases and expected_cases[key]!=case:
                            raise ValueError('初评原始模型提交改写能力案例')
                        required=[]
                        refs=[*case['trigger_refs'],*case['definition_refs'],*case['execution_refs'],
                              *(ref for step in case['steps'] for ref in step['refs'])]
                        for ref in refs:
                            proof=evidence.cite(ref)
                            if proof.get('quote'):
                                required.append(dict(event_id=proof['record_alias'],start=proof['start'],end=proof['end']))
                        if candidate_review.missing_sources(evidence,required,context_id=row['context_id']):
                            raise ValueError('初评能力案例原文未在原判断会话实际交付')
                        expected_cases[key]=case
                    for observation in expanded['observations']:
                        key=(code,observation['task_id'],observation['facet_code'])
                        if key in expected:raise ValueError('初评原始模型提交重复覆盖判据')
                        required=[]
                        for ref in candidate_decision.references(observation['decision']):
                            proof=evidence.cite(ref)
                            required.append(dict(event_id=proof['record_alias'],start=proof['start'],end=proof['end']))
                        if candidate_review.missing_sources(evidence,required,context_id=row['context_id']):
                            raise ValueError('初评依据未在原判断会话实际交付')
                        expected[key]={name:observation[name] for name in QUALITY_FIELDS}
    actual={};actual_empty=set();actual_codes=set();actual_cases={}
    for item in saved['items']:
        code=item['item_code'];actual_codes.add(code)
        if not item['quality_score']['observations']:actual_empty.add(code)
        for case in item.get('efficiency_cases',[]):
            key=(code,case['id'])
            if key in actual_cases:raise ValueError('初评保存的能力案例重复')
            actual_cases[key]=case
        for observation in item['quality_score']['observations']:
            key=(code,observation['task_id'],observation['facet_code'])
            if key in actual:raise ValueError('初评保存的判据重复')
            actual[key]={name:observation[name] for name in QUALITY_FIELDS}
            state,level=candidate_decision.derive(observation['facet_code'],observation['decision'])
            if (observation['state'],observation['level'])!=(state,level):
                raise ValueError('初评状态或等级不符合原始模型条件')
    if expected!=actual or empty!=actual_empty or codes!=actual_codes or expected_cases!=actual_cases:
        raise ValueError('初评保存结果与原始模型提交不一致')
    return len(expected)


def model_deliveries(rows, *, phase='candidate_independent_review'):
    """从实际请求正文重建工具材料交付，不单独信任exposures声明。"""
    delivered = {}
    def collect(value, hashes):
        if isinstance(value, str) and value.lstrip().startswith('{'):
            try:
                hashes.add(digest(json.loads(value)))
            except ValueError:
                pass
        elif isinstance(value, list):
            for child in value:
                collect(child, hashes)
        elif isinstance(value, dict):
            for child in value.values():
                collect(child, hashes)
    for row in rows:
        if row['phase'] != phase:
            continue
        hashes = set()
        for number in range(1, row['requests']+1):
            collect(load(Path(row['directory'])/f'request-{number}.json')['payload'], hashes)
        delivered[row['context_id']] = hashes
    return delivered


def verify_fact_revision_calls(rows, saved, evidence):
    """更正须来自原模型工具调用，且依据在该次调用前确已进入对应请求正文。"""
    history=saved.get('fact_revisions',[]);calls={};acknowledged=set()
    for row in rows:
        if row['phase']!='candidate_assessment':continue
        for number in range(1,row['requests']+1):
            for call in load(Path(row['directory'])/f'response-{number}.json').get('content',[]):
                if call.get('type')=='toolCall' and call.get('name')=='revise_unscored_fact':
                    key=(row['context_id'],digest(call['arguments']))
                    calls[key]=(row,number,call['arguments'])
                    for later in range(number+1,row['requests']+1):
                        messages=load(Path(row['directory'])/f'request-{later}.json')['payload'].get('messages',[])
                        for message in messages:
                            if message.get('role')!='tool' or message.get('tool_call_id')!=call['id']:continue
                            try:reply=json.loads(message['content'])
                            except (TypeError,ValueError):continue
                            if isinstance(reply,dict) and reply.get('state') in {'unscored_fact_revised','fact_revision_already_applied'}:
                                acknowledged.add(key[1])
    recorded={entry['request_sha256'] for entry in history}
    if not acknowledged<=recorded or not recorded<={key[1] for key in calls}:
        raise ValueError('事实更正留痕与实际模型工具调用不一致')
    if not history:return
    from .rebuild.candidate_fact_revision import verify
    from .rebuild.analysis import source_fact
    from .rebuild import candidate_wire
    verify(saved)
    for entry in history:
        row,number,args=calls.get((entry['context_id'],entry['request_sha256']),(None,None,None))
        if (row is None or args['task_id']!=entry['task_id'] or args['fact_id']!=entry['before']['id']
                or args['expected_fact_sha256']!=entry['before_sha256'] or args['reason']!=entry['reason']
                or args['correction_refs']!=entry['correction_refs']
                or source_fact(saved['analysis'],args['replacement'],evidence)!=entry['after']):
            raise ValueError('事实更正内容没有对应原模型参数和原文证明')
        delivered=model_deliveries([dict(row,requests=number)],phase='candidate_assessment').get(row['context_id'],set())
        pieces=[]
        for path in (evidence.directory/'reads').glob('*.json'):
            proof=load(path)
            if (proof['input'].get('context_directory')==row['directory'] and proof['result_sha256'] in delivered
                    and digest(proof['result'])==proof['result_sha256']):
                value=candidate_wire.decode(proof['result'])
                pieces.extend([value] if 'event_id' in value else value.get('records',[]))
        required=[]
        for ref in [*entry['after']['refs'],*entry['correction_refs']]:
            proof=evidence.cite(ref)
            required.append(dict(event_id=proof['record_alias'],start=proof['start'],end=proof['end']))
        required.extend(protocol.tool_tail_requirements(evidence,entry['after']['refs']))
        if candidate_review.missing_sources(evidence,required,pieces,context_id='unmatched-program-context'):
            raise ValueError('更正所需原文或工具终态没有在原调用前实际交付')


def metadata_wire_digest(value):
    """仅目录/进度摘要兼容JS把85.0序列化为85；原文和原回执摘要不改。"""
    def normalize(item):
        if isinstance(item,float) and item.is_integer():return int(item)
        if isinstance(item,list):return [normalize(child) for child in item]
        if isinstance(item,dict):return {key:normalize(child) for key,child in item.items()}
        return item
    return digest(normalize(value))


def verify_model_delivery(directory, evidence, delivered):
    for path in (directory/'reads').glob('*.json'):
        proof = load(path)
        if not evidence._exposed(proof['result_sha256']):
            continue
        context = proof['input'].get('context_directory')
        # 旧概览、进度及目录导航不声明阅读会话；目录预览不是正文阅读，只核真实发送、不授引用资格。
        if (not context and proof['input']['operation'] in {'task_overview','task_progress','task_catalog'}
                and proof['result'].get('records')==[]
                and not any(key in proof['result'] for key in ('event_id','spans','delivery_context'))
                and proof['input']['case_id']==evidence.manifest['case_id']
                and digest(proof['result'])==proof['result_sha256']
                and any(proof['result_sha256'] in hashes or metadata_wire_digest(proof['result']) in hashes
                        for hashes in delivered.values())):
            continue
        if (not context or proof['result'].get('delivery_context') != digest(context)
                or digest(proof['result']) != proof['result_sha256']
                or proof['result_sha256'] not in delivered.get(digest(context), set())):
            raise ValueError('交付声明没有对应会话的实际模型请求正文')


def delivered_pages(directory, evidence):
    pages = {}
    version=int(load(directory/protocol.MARKER)['version'].rsplit('.',1)[1])
    required=set(OBSERVATION_MATERIAL)
    if version>=57:required.add('required_outputs')
    if version>=62:required.add('reference_selectors')
    parent=Path(load(directory/'candidate-review-input.json')['parent'])
    has_claims='claim_support' in load(parent/'task-agent-staged.json')
    for path in (directory/'reads').glob('candidate-task_context-*.json'):
        proof = load(path)
        if digest(proof['result']) != proof['result_sha256'] or proof['input']['case_id'] != evidence.manifest['case_id']:
            raise ValueError('复核材料读取回执被改变')
        if not evidence._exposed(proof['result_sha256']) or not proof['result'].get('targets'):
            continue
        context = proof['input'].get('context_directory')
        if not context or proof['result'].get('delivery_context') != digest(context):
            raise ValueError('复核材料会话绑定缺失')
        for target in candidate_review.expand_materials(proof['result']):
            if target['kind'] == 'observation':
                material=target['material'];expected=set(required)
                if version>=59 and has_claims and material.get('facet_code')=='E13':
                    expected.add('independent_claim_check')
                if set(material)!=expected:
                    raise ValueError('判据复核材料混入初评结果或缺少合同字段')
                if 'reference_selectors' in material:
                    from tools.zhiyongli.rebuild.candidate_saved_facts import reference_selectors
                    if material['reference_selectors']!=reference_selectors(material['facts']):
                        raise ValueError('复核事实引用索引与原事实不一致')
            key = (digest(context), target['target_id'])
            if key in pages and pages[key] != target:
                # evidence_cursor可以因后续真实补读改变，材料和必要来源不能变。
                old = {k:v for k,v in pages[key].items() if k != 'evidence_cursor'}
                new = {k:v for k,v in target.items() if k != 'evidence_cursor'}
                if old != new:
                    raise ValueError('同会话复核目标或必要来源发生变化')
            pages[key] = target
    return pages


def verify_delivery(evidence, finding, required):
    context = finding['judgment_context_id']
    if not isinstance(context, str) or not context or candidate_review.missing_sources(evidence, required, context_id=context):
        raise ValueError('复核必要原文未在原判断会话实际交付')
    refs = [*finding['refs'], *(candidate_decision.references(finding['decision']) if finding['decision'] is not None else [])]
    for ref in refs:
        proof = evidence.cite(ref)
        source = dict(event_id=proof['record_alias'], start=proof.get('start', 0), end=proof.get('end', 0))
        if candidate_review.missing_sources(evidence, [source], context_id=context):
            raise ValueError('复核引用借用了其他会话的阅读证明')


def build(run, *, allow_disagreements=False):
    """生成私有核验包；仍须正式规则、后端独立复核及数据库验收。"""
    if type(allow_disagreements) is not bool:
        raise ValueError('分歧核验模式须显式声明')
    run = Path(run).resolve(); receipt_file_sha = file_fingerprint(run/'acceptance.json')['sha256']
    receipt = load(run/'acceptance.json')
    expected_state = 'needs_review' if allow_disagreements else 'sampled_separate_session_model_agreement'
    conflicts = receipt.get('conflicts')
    if (receipt.get('state') != expected_state or not isinstance(conflicts, list)
            or (not conflicts if allow_disagreements else conflicts != [])
            or len(set(conflicts)) != len(conflicts)
            or receipt.get('production_import_allowed') is not False or receipt.get('production_touched') is not False):
        raise ValueError('缺少完整且无未决分歧的原生初评与复核')
    parent = Path(receipt['assessment_directory']).resolve(); review = Path(receipt['review_directory']).resolve()
    protocol.verify(parent); protocol.verify(review)
    actual_parent, report, saved, targets = candidate_review.inputs(review)
    if actual_parent != parent or receipt['version'] != protocol.VERSION:
        raise ValueError('原生回执版本或初评目录不符')
    rows, files, implementation = execution_chain(review,require_provider_tools=True,require_http_body=True)
    files[str(run/'acceptance.json')] = receipt_file_sha
    phases = [row['phase'] for row in rows]
    boundary = phases.index('candidate_independent_review')
    if (boundary == 0 or any(phase != 'candidate_assessment' for phase in phases[:boundary])
            or any(phase != 'candidate_independent_review' for phase in phases[boundary:])
            or Path(rows[boundary-1]['directory']) != parent or rows[boundary-1]['state'] != 'completed'
            or rows[-1]['state'] != 'completed' or rows[-1]['cumulative_requests'] != receipt['cumulative_requests']
            or rows[boundary-1]['cumulative_requests'] != receipt['initial_requests']):
        raise ValueError('初评及独立复核的完整执行边界不符')
    result = load(review/'submitted.json'); staged = load(review/'candidate-review-staged.json')
    if (digest(result) != receipt['review_sha256'] or result['report_sha256'] != report['sha256']
            or receipt['candidate_report_sha256'] != report['sha256'] or result['conflicts'] != conflicts
            or result['status'] != receipt['state'] or result['production_import_allowed'] is not False):
        raise ValueError('原报告或复核正文没有绑定实际完成回执')
    target_map = {row['id']:row for row in targets}
    result_map = {row['target_id']:row for row in result['findings']}
    if len(target_map) != len(targets) or len(result_map) != len(result['findings']) or set(staged) != set(target_map) or staged != result_map:
        raise ValueError('复核目标缺失、重复或已存意见与完成正文不一致')
    selection = load(parent/'candidate-selection.json'); dispositions = protocol.state(parent)
    marker = report['candidate_protocol']
    if (marker['selection_sha256'] != digest(selection) or marker['source_dispositions_sha256'] != digest(dispositions)
            or selection['unresolved_navigation_groups'] or selection.get('unresolved_execution_tasks')):
        raise ValueError('选材仍有未决来源、执行关系或绑定变化')
    original = Evidence(parent)
    try:
        verify_fact_revision_calls(rows,saved,original)
        verify_model_delivery(parent,original,model_deliveries(rows,phase='candidate_assessment'))
        verify_initial_quality_calls(rows,saved,original,files)
        from .candidate_task_claim_evidence import verify as verify_task_claims
        verify_task_claims(parent,rows,saved,files)
        source_inventory = protocol.source_inventory(original)
        from .rebuild.candidate_item_selection import source_links_enabled,source_link_options,source_bindings,source_selection
        if source_links_enabled(selection['version']):
            tasks={task['id']:task for task in saved['analysis']['tasks']}
            options=source_link_options(original,tasks,dispositions,source_inventory['groups'])
            unselected={candidate for row in selection['unselected_candidates']for candidate in row['candidate_ids']}
            bindings,linked=source_bindings(selection['tasks'],unselected,options)
            mapped={row['task_id']for row in dispositions.values()if row['disposition']=='task'}
            if (set(bindings)!=set(tasks) or unselected!=mapped-linked or bindings!=selection['source_candidate_bindings']
                    or report['coverage'].get('source_candidate_selection')!=source_selection(selection)):
                raise ValueError('来源候选关联或报告披露不对应原始事实')
        execution_searches = {row['execution_search_receipt']:protocol.execution_search(parent, original, row['execution_search_receipt'])
                              for row in selection.get('execution_checks', [])}
        for name in execution_searches:
            path = parent/'reads'/protocol.resolve_receipt(parent, name, 'execution')
            files[str(path)] = file_fingerprint(path)['sha256']
    finally:
        original.close()
    for directory in (parent, review):
        for name in ('report.json', 'submitted.json', 'candidate-selection.json', 'source-dispositions.json',
                     'candidate-review-input.json', 'candidate-review-staged.json', 'task-agent-staged.json', 'candidate-inventory.json'):
            path = directory/name
            if path.exists():
                files[str(path)] = file_fingerprint(path)['sha256']
    original_calls = model_findings(rows); tasks = {row['id']:row for row in saved['analysis']['tasks']}; claim_citations={}
    if 'claim_support' in saved:
        from .rebuild.candidate_review_claims import result as own_claims
        actual=own_claims(review,saved)
        if result.get('claim_support')!=actual:raise ValueError('复核独立断言与最终正文不一致')
        verify_task_claims(review,rows,dict(analysis=saved['analysis'],items=[],claim_support=actual),files,
                           phase='candidate_independent_review')
    checked = []; actual_conflicts = set(); evidence = Evidence(review)
    try:
        receipt_snapshot = evidence._receipt_state()[0]
        verify_model_delivery(review, evidence, model_deliveries(rows))
        if 'claim_support' in saved:
            refs=[ref for task in tasks.values() for fact in task['process'] for ref in fact['refs']]
            for task_id,row in actual.items():
                refs.extend(tasks[task_id]['goal_refs'])
                for claim in row['claims'].values():
                    refs.extend(claim['artifact_refs'])
                    from .rebuild.candidate_construction_evidence import references as construction_refs
                    refs.extend(construction_refs(claim))
                    refs.extend(ref for part in claim['parts'] for key in ('artifact_refs','goal_refs','source_refs','scope_refs') for ref in part[key])
                    refs.extend(ref for part in claim['parts'] for ref in part.get('support_check',{}).get('refs',[]))
                refs.extend(ref for goal in row['completion']['coverage'] for ref in goal['goal_refs'])
            for ref in refs:
                proof=evidence.cite(ref);header=evidence._header(evidence._row(proof['event_id']))
                claim_citations[digest(proof)]=dict(protocol_role=header['protocol_role'],kind=header['kind'],proof=proof)
        pages = delivered_pages(review, evidence)
        with evidence.citation_validation():
            for key, finding in staged.items():
                target = target_map[key]; context = finding['judgment_context_id']
                page = pages.get((context, key)); original = original_calls.get((context, finding['input_sha256']))
                if page is None or original is None:
                    raise ValueError('意见缺少原判断会话的材料或真实模型提交')
                expected = deepcopy(original)
                if target['kind'] == 'observation':
                    task = tasks[target['value']['task_id']]
                    expected['decision'] = candidate_payload.decision(target['value']['facet_code'], expected['decision'],
                                                                     {fact['id']:fact for fact in task['process']})
                    state, level = candidate_decision.derive(target['value']['facet_code'], expected['decision'])
                    if (finding['independent_state'], finding['independent_level']) != (state, level):
                        raise ValueError('复核状态或等级不符合原始模型条件')
                    matched = (state, level) == (target['value']['state'], target['value']['level'])
                    if finding['comparison_status'] != ('matched' if matched else 'disagreed'):
                        raise ValueError('复核比较标记偏离独立状态或等级')
                    if not matched and not allow_disagreements:
                        raise ValueError('初评和独立复核仍有判档或适用性分歧')
                    if not matched or finding['verdict'] != 'supported':
                        actual_conflicts.add(key)
                elif finding['decision'] is not None or finding['independent_state'] is not None or finding['independent_level'] is not None or finding['comparison_status'] != 'not_applicable':
                    raise ValueError('非判据复核不能伪造能力判断')
                allowed_verdicts = {'supported','contradicted','uncertain'} if allow_disagreements and target['kind']=='observation' else {'supported'}
                if finding['verdict'] not in allowed_verdicts or expected != {name:finding[name] for name in FINDING_FIELDS}:
                    raise ValueError('复核意见不支持或偏离原始模型提交')
                verify_delivery(evidence, finding, page['required_sources'])
                checked.append(dict(target_id=key, kind=target['kind'], judgment_context_id=context,
                                    material_sha256=digest(page['material']), required_sources=page['required_sources']))
        if evidence._receipt_state()[0] != receipt_snapshot:
            raise ValueError('核验期间复核材料或交付回执发生变化')
    finally:
        evidence.close()
    if actual_conflicts != set(conflicts):
        raise ValueError('分歧清单没有逐项对应真实独立复核；来源分歧不能用判档裁定消除')
    if any(file_fingerprint(Path(name))['sha256'] != sha for name, sha in files.items()):
        raise ValueError('封装校验期间原执行、判断或来源绑定发生变化')
    value = dict(version=VERSION, candidate_version=protocol.VERSION,
                 state='reviewed_disagreements_verified' if allow_disagreements else 'reviewed_evidence_verified',
                 production_import_allowed=False, formal_registration_verified=False, semantic_correctness_verified=False,
                 verifier_sha256=file_fingerprint(Path(__file__))['sha256'],
                 candidate_report=report, independent_review=result, selection=selection, source_dispositions=dispositions,
                 initial_analysis=saved['analysis'], source_inventory=source_inventory, execution_searches=execution_searches,
                 target_evidence=checked, execution_chain=rows, execution_artifacts=files,
                 implementation_files=implementation, implementation_sha256=digest(implementation))
    if 'claim_support' in saved:value['independent_claim_citations']=claim_citations
    value['sha256'] = digest(value)
    return value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', type=Path, required=True); parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        raise ValueError('不覆盖已有证据包')
    value = build(args.run); save(args.output, value)
    print(json.dumps(dict(state=value['state'], targets=len(value['target_evidence']),
                          cumulative_requests=value['execution_chain'][-1]['cumulative_requests'], production_import_allowed=False)))


if __name__ == '__main__':
    main()
