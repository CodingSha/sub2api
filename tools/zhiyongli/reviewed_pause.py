"""只识别实际 Pi 发送前的窗口拒绝，不改写原始终态。"""
from pathlib import Path

from .candidate_jsonl import events
from .rebuild.candidate_protocol import load
from .rebuild.execution import audit
from .rebuild.inventory import file_fingerprint
from .rebuild.timeline import digest

MESSAGE = '当前停止发送新请求，已有检查点保留'
PHASES = {'candidate_assessment':'candidate_contract.cjs',
          'candidate_independent_review':'candidate_review_contract.cjs',
          'candidate_adjudication':'candidate_resolution_contract.cjs'}


def boundary(directory):
    directory = Path(directory).resolve()
    state = load(directory/'run-state.json')
    ledger = audit(directory,persist=False)
    count, used = state['requests'], state['cumulative_requests']
    if (type(count) is not int or type(used) is not int or not 0 <= count <= used < 100
            or state['phase'] not in PHASES or state['runtime'] != 'pi' or state['runtime_version'] != '1.6.1'
            or state['reasoning_effort'] != 'high' or state['request_limit'] != 100
            or state.get('pending_request') or state.get('business_submitted') or ledger['business_submitted']
            or not 0 <= state['tool_errors'] < 10 or state['tool_error_limit'] != 10
            or ledger['issues'] or ledger['unknown_requests'] or ledger['known_failures']
            or ledger['completed_requests'] != count or used != count + state['resume_requests']
            or state['assistant_end_reason'] != 'error' or state['assistant_messages'] != count+1):
        raise ValueError('窗口暂停时的执行身份、预算或请求终态不符')
    if count:
        if (state['state'],state['stop_cause']) != ('paused','window_paused') or (directory/'review-required.json').exists():
            raise ValueError('非窗口暂停或存在独立止损')
    elif ((state['state'],state['stop_cause']) != ('needs_review','needs_review')
          or state.get('tool_execution_failure') is not True or state['new_tool_errors'] != 0
          or load(directory/'review-required.json') != dict(state='needs_review',reason='执行初始化失败，尚未发送模型请求',error_type='Error')):
        raise ValueError('没有首个请求前的 Pi 停止记录')
    expected = {str(n) for n in range(1,count+1)}
    if set(state['request_receipts']) != expected:
        raise ValueError('请求回执数量不一致')
    for prefix in ('request','http','response','assistant'):
        names = {p.name for p in directory.glob(prefix+'-*.json') if p.stem[len(prefix)+1:].isdecimal()}
        numbers = expected | ({str(count+1)} if prefix == 'assistant' else set())
        if names != {f'{prefix}-{n}.json' for n in numbers}:
            raise ValueError('窗口边界存在额外或缺失的请求原件')
    for row in ledger['requests']:
        number = row['number']
        receipt = state['request_receipts'][str(number)]
        if (row['http'] != 200 or not row['response_id'] or receipt['state'] != 'completed'
                or receipt['response_id'] != row['response_id']
                or load(directory/f'assistant-{number}.json') != load(directory/f'response-{number}.json')):
            raise ValueError('暂停前存在未核清的真实响应')
    assistant = directory/f'assistant-{count+1}.json'
    denial = load(assistant)
    last = None
    for event in events(directory/'events.ndjson'):
        if event['type'] == 'turn_end':
            last = event['message']
    if (last != denial or denial['role'] != 'assistant' or denial['model'] != state['model']
            or denial.get('responseId') or denial['stopReason'] != 'error' or denial['errorMessage'] != MESSAGE
            or denial['content'] != [] or denial['usage']['totalTokens'] != 0):
        raise ValueError('原生事件未证明请求发送前被窗口拒绝')
    return dict(request_sent=False, requests=count, cumulative_requests=used,
                state_sha256=file_fingerprint(directory/'run-state.json')['sha256'],
                denial_sha256=file_fingerprint(assistant)['sha256'],
                events_sha256=file_fingerprint(directory/'events.ndjson')['sha256'])


def continuation(parent, child):
    proof = boundary(parent)
    note = load(child/'resume-parent.json')
    original = load(parent/'run-state.json')
    later = load(child/'run-state.json')
    if (note['directory'] != str(parent.resolve()) or note['files']['run-state.json'] != proof['state_sha256']
            or note['cumulative_requests'] != proof['cumulative_requests'] or note.get('abandoned_uncommitted_requests')
            or later['phase'] != original['phase'] or later['resume_requests'] != proof['cumulative_requests']
            or later['inherited_tool_errors'] != original['tool_errors']
            or load(child/'manifest.json') != load(parent/'manifest.json')):
        raise ValueError('暂停后未沿同一作业、阶段与账簿续接')
    return dict(proof, continuation_context_id=digest(str(child.resolve())))


def checkpoint(run, frozen):
    """在唯一模型锁内核对所有执行段；拒绝缺段、分叉和跨作业继承。"""
    from .rebuild import candidate_protocol as protocol
    from .v116_shadow_entry import runtime_files
    files = runtime_files(Path(__file__).resolve().parents[2])
    manifest = load(frozen/'manifest.json')
    segments = {p.parent for p in run.glob('*/run-state.json')}
    if segments != {p.parent for p in run.glob('*/execution-budget.json')} or run/'assessment' not in segments:
        raise ValueError('检查点缺少原始执行段')
    parents = {p:Path(load(p/'resume-parent.json')['directory']) for p in segments if (p/'resume-parent.json').exists()}
    leaves = segments-set(parents.values())
    if len(leaves) != 1 or set(segments)-set(parents) != {run/'assessment'}:
        raise ValueError('执行继承分叉或缺失')
    leaf, = leaves
    proof = boundary(leaf)
    current = leaf
    while current in segments:
        segments.remove(current)
        if current.resolve() != current or load(current/'manifest.json') != manifest:
            raise ValueError('检查点来源、路径或作业变化')
        protocol.verify(current)
        state = load(current/'run-state.json')
        ledger = audit(current,persist=False)
        budget = current/'execution-budget.json'
        if (state['phase'] not in PHASES or state['contract_sha256'] != files[PHASES[state['phase']]]
                or load(budget) != dict(case_id=manifest['case_id'],phase=state['phase'],max_requests=100)
                or state['execution_budget_sha256'] != file_fingerprint(budget)['sha256']
                or load(current/'implementation-manifest.json')['files'] != files
                or runtime_files(current/'implementation') != files
                or ledger['issues'] or ledger['unknown_requests'] or ledger['known_failures']
                or state['cumulative_requests'] != state['resume_requests']+state['requests']
                or state['request_limit'] != 100 or state.get('pending_request')):
            raise ValueError('暂停段的合同、实现或累计账簿不符')
        if current == run/'assessment':
            if segments or state['resume_requests'] != 0 or state['phase'] != 'candidate_assessment':
                raise ValueError('暂停链未完整回溯到初评')
            return leaf, proof
        parent = parents[current]
        if parent not in segments:
            raise ValueError('缺少同一作业内的父段')
        before = load(parent/'run-state.json')
        note = load(current/'resume-parent.json')
        if (note['cumulative_requests'] != before['cumulative_requests']
                or state['resume_requests'] != before['cumulative_requests']
                or note['files']['run-state.json'] != file_fingerprint(parent/'run-state.json')['sha256']
                or state['inherited_tool_errors'] != (before['tool_errors'] if before['phase']==state['phase'] else 0)):
            raise ValueError('暂停链重置或改变了已用请求或工具错误')
        if before['state'] in {'needs_review','paused'}:
            continuation(parent,current)
        current = parent
    raise ValueError('无法定位唯一暂停段')


def resume(run, frozen, runner, slot):
    from .rebuild import candidate_run, candidate_review, candidate_protocol as protocol
    from .rebuild.inventory import save
    parent, proof = checkpoint(run, frozen)
    phase = load(parent/'run-state.json')['phase']
    source = parent/'implementation/tools/zhiyongli/rebuild'
    target = run/('resume-'+digest(str(parent))[:20])
    candidate_run.recover(parent,target,1,preserve_implementation=True)
    if proof != boundary(parent):
        raise ValueError('复制期间暂停原件变化')
    final, ledger = candidate_run.phase(target,PHASES[phase],runner.runtime,runner.model_config,slot,source=source)
    if phase == 'candidate_adjudication':
        save(run/'resolution-result.json',dict(directory=str(final),cumulative_requests=ledger['cumulative_requests']))
        return None
    if phase == 'candidate_assessment':
        review = run/'review'
        candidate_review.prepare(final,review)
        save(review/'execution-budget.json',dict(case_id=load(review/'manifest.json')['case_id'],
            phase='candidate_independent_review',max_requests=100))
        final, ledger = candidate_run.phase(review,PHASES['candidate_independent_review'],runner.runtime,
                                             runner.model_config,slot,source=source)
    assessment, report, _, _ = candidate_review.inputs(final)
    result = load(final/'submitted.json')
    receipt = dict(version=protocol.VERSION,state=result['status'],conflicts=result['conflicts'],
        initial_requests=load(assessment/'run-state.json')['cumulative_requests'],
        cumulative_requests=ledger['cumulative_requests'],assessment_directory=str(assessment),
        review_directory=str(final),candidate_report_sha256=report['sha256'],review_sha256=digest(result),
        production_import_allowed=False,production_touched=False)
    save(run/'continued/acceptance.json',receipt)
    return receipt
