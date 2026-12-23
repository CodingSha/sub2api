"""一次恢复2238的进度提示误拒；保留原请求、错误及全部证据，不采用失败提交。"""
import argparse
import copy
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from unittest.mock import patch

from . import candidate_protocol as protocol, task_agent
from .evidence import Evidence
from .execution import audit
from .inventory import file_fingerprint, save
from .production_runner import producer_alive, recover
from .resume import verify as verify_parents
from .timeline import digest
from ..candidate_http_body import verify as verify_http
from ..candidate_jsonl import events
from ..candidate_provider_tools import verify as verify_provider

VERSION = 'zhiyongli-progress-hint-recovery-20261223.1'
FILE = 'hint-recovery.json'
CASE = '42bfb96adb5e0af8a29753f0c378fd915eb91abadee37bcd8ff513618a6363cc'
CANDIDATE = 'zhiyongli-evidence-candidate-20261210.116'
RUNTIME_CHANGES = {'candidate_contract.cjs', 'candidate_execution_hints.cjs',
                   'probe_budget.cjs', 'production_runner.py', 'candidate_run.py'}


def _implementation(parent, source):
    before = protocol.load(parent/'implementation-manifest.json')['files']
    after = {p.name: file_fingerprint(p)['sha256'] for p in source.iterdir()
             if p.suffix in {'.py', '.cjs', '.mjs'}}
    after.update({'../plan/'+p.name: file_fingerprint(p)['sha256']
                  for p in (source.parent/'plan').glob('*.py') if not p.name.startswith('test_')})
    for name, sha in before.items():
        old = parent/'implementation/tools/zhiyongli/rebuild'/name
        if file_fingerprint(old)['sha256'] != sha:
            raise ValueError('原冻结源码已改变')
        if name not in RUNTIME_CHANGES and not (name.startswith('test_') or name.endswith('.test.cjs')):
            if after.get(name) != sha:
                raise ValueError('恢复不能改变证据、评分或来源合同：'+name)
    extra = set(after)-set(before)
    if extra-{'candidate_hint_recovery.py', 'test_candidate_hint_recovery.py'}:
        raise ValueError('恢复新增了未经限定的运行时')
    return before, after


def _deliveries(payload, receipts, *, repair=True):
    """仅剥离已知提示后比较完整JSON；不放宽引文或曝光合同。"""
    delivered = set()
    def walk(value):
        if isinstance(value, str) and value.lstrip().startswith('{'):
            try:
                body = json.loads(value)
            except ValueError:
                return
            if not isinstance(body, dict):
                return
            for receipt in receipts:
                original = receipt['result']
                if body == original:
                    delivered.add(receipt['result_sha256'])
                    continue
                if not repair:
                    continue
                if not isinstance(original, dict):
                    continue
                hint = body.get('next_step', '')
                prefix = (original.get('next_step') or '')+'\n'
                if not isinstance(hint, str) or not hint.startswith(prefix):
                    continue
                added = hint[len(prefix):]
                if not re.fullmatch(
                    r'持久检查点：已存导航处置\d+组，已存任务\d+个，未保存阅读锚点\d+个，累计已发送\d+/100次模型请求（不表示全部成功）。'
                    r'先保存当前已核的本人要求、实际反馈及结果边界，再补能改变判断的必要原文；不要等全期所有目标读完才save_task_process。'
                    r'恢复时以这些已存事实及实际剩余导航为准，不从全期目录重新开始。阅读不自动形成事实；未读不能冒称缺证，不为节省请求编造事实、代表性或评分。', added):
                    continue
                restored = dict(body)
                if 'next_step' in original:
                    restored['next_step'] = original['next_step']
                else:
                    restored.pop('next_step')
                if restored == original:
                    delivered.add(receipt['result_sha256'])
        elif isinstance(value, list):
            for child in value:
                walk(child)
        elif isinstance(value, dict):
            for child in value.values():
                walk(child)
    walk(payload)
    return delivered


def verify_failure(parent, source=None):
    parent = Path(parent).resolve()
    source = Path(source or Path(__file__).resolve().parent).resolve()
    state = protocol.load(parent/'run-state.json')
    manifest = protocol.load(parent/'manifest.json')
    ledger = audit(parent, persist=False)
    if (protocol.VERSION != CANDIDATE or manifest['case_id'] != CASE
            or state.get('state') != 'needs_review' or state.get('phase') != 'candidate_assessment'
            or state.get('pending_request') is not None or state.get('requests') != 20
            or state.get('resume_requests', 0) != 0 or state.get('tool_errors') != 10
            or state.get('new_tool_errors') != 10 or state.get('inherited_tool_errors') != 0
            or state.get('tool_error_limit') != 10 or state.get('request_limit') != 100
            or state.get('model') != 'deepseek-v4.1-flash-local'
            or state.get('runtime_version') != '1.6.1' or state.get('reasoning_effort') != 'high'
            or ledger['cumulative_requests'] != 20 or ledger['unknown_requests']
            or ledger['known_failures'] or ledger['issues']
            or producer_alive(state['producer_pid'], parent)):
        raise ValueError('仅接受2238原20次、10条已止损的提示误拒')
    absent = ['resume-parent.json', 'job.json', 'production-state.json', 'candidate-selection.json',
              'candidate-task-claims.json', 'task-agent-staged.json', 'source-dispositions.json',
              'submitted.json', 'report.json', FILE, 'capacity-recovery.json']
    if any((parent/name).exists() for name in absent):
        raise ValueError('提示恢复不接受任何已存事实、评分、提交或第二次恢复')
    if (protocol.load(parent/protocol.MARKER) != dict(version=CANDIDATE,
            manifest_sha256=digest(manifest), production_import_allowed=False)
            or protocol.load(parent/'execution-policy.json') != dict(require_model_exposure=True)
            or protocol.load(parent/'execution-budget.json') != dict(case_id=CASE,
                phase='candidate_assessment', max_requests=100)
            or state['execution_budget_sha256'] != file_fingerprint(parent/'execution-budget.json')['sha256']):
        raise ValueError('原来源、证据交付或预算合同不符')
    before, after = _implementation(parent, source)
    verify_parents(parent)
    files = {}
    # 包含未知附加文件和原冻结源码，准备后任何原现场变更都会拒绝恢复。
    for path in parent.rglob('*'):
        if path.is_file():
            files[str(path)] = file_fingerprint(path)['sha256']
    receipts = [protocol.load(p) for p in (parent/'reads').glob('*.json')]
    if any(digest(p['result']) != p['result_sha256'] or p['input']['case_id'] != CASE for p in receipts):
        raise ValueError('原读取回执不符')
    calls = {}
    delivered, original_delivered = {}, {}
    for number in range(1, 21):
        response = protocol.load(parent/f'response-{number}.json')
        if protocol.load(parent/f'assistant-{number}.json') != response:
            raise ValueError('原模型响应与工具调用不符')
        verify_http(parent, number)
        verify_provider(parent, number, response)
        payload = protocol.load(parent/f'request-{number}.json')['payload']
        delivered[number] = _deliveries(payload, receipts)
        original_delivered[number] = _deliveries(payload, receipts, repair=False)
        for call in response.get('content', []):
            if call.get('type') == 'toolCall':
                if call['id'] in calls:
                    raise ValueError('工具调用编号重复')
                calls[call['id']] = (number, call)
    starts = set()
    ends = {}
    for event in events(parent/'events.ndjson', files):
        if event.get('type') == 'tool_execution_start':
            starts.add(event['toolCallId'])
        if event.get('type') == 'tool_execution_end':
            key = event['toolCallId']
            if key not in calls or key in ends or event['toolName'] != calls[key][1]['name']:
                raise ValueError('工具终态重复或与原响应不符')
            ends[key] = event
    if starts != set(ends):
        raise ValueError('原工具调用未完整收口')
    corrected = []
    evidence = Evidence(parent)
    try:
        receipt_state = evidence._receipt_state
        for key, event in ends.items():
            if not event.get('isError'):
                if event['toolName'].startswith(('save_', 'freeze_', 'finish_')):
                    raise ValueError('不能继承已经成功的事实或判断提交')
                continue
            number, call = calls[key]
            if call['name'] != 'save_input_attributions':
                raise ValueError('存在非提示误拒工具错误')
            saved = task_agent.state(parent, evidence)
            writes = []
            with patch.object(task_agent, 'save', side_effect=lambda p, v: writes.append(str(p))):
                with tempfile.TemporaryDirectory(prefix='2238-hint-audit-') as temporary:
                    for repaired, exposed in ((False, original_delivered[number]), (True, delivered[number])):
                        replay = Path(temporary)/('corrected.json' if repaired else 'original.json')
                        save(replay, dict(case_id=CASE, result_sha256=sorted(exposed)))
                        def historical_receipts():
                            signature, paths, _, policy = receipt_state()
                            return (signature, digest(sorted(exposed))), [p for p in paths
                                if protocol.load(p)['result_sha256'] in exposed], [replay], policy
                        with patch.object(evidence, '_receipt_state', side_effect=historical_receipts), \
                                patch.object(evidence, '_exposed', side_effect=lambda sha: sha in exposed):
                            try:
                                task_agent.save_attributions(parent, evidence, copy.deepcopy(saved), call['arguments']['items'])
                            except ValueError as error:
                                if repaired or not any(text in str(error) for text in ('片段编号不在已交付原文', '元数据尚未交付')):
                                    raise ValueError('不属于可逐条证明的提示误拒') from error
                            else:
                                if not repaired:
                                    raise ValueError('按当次实际交付不能重现原错误')
            # mock仅离线校验；不将任何一次原失败提交写回恢复目录。
            corrected.append(dict(context_id=digest(str(parent)), request_number=number,
                tool_call_id=key, arguments_sha256=digest(call['arguments']),
                delivered_results_sha256=digest(sorted(exposed)), failed_arguments_adopted=False))
    finally:
        evidence.close()
    if len(corrected) != 10:
        raise ValueError('必须逐条证明原10条程序误拒')
    if any(file_fingerprint(Path(name))['sha256'] != sha for name, sha in files.items()):
        raise ValueError('离线核验期间原现场改变')
    return dict(version=VERSION, parent=str(parent), source_directory=str(source), case_id=CASE,
        old_version=CANDIDATE, new_version=CANDIDATE, cumulative_requests=20, request_limit=100,
        tool_errors=10, corrected_program_tool_errors=10, effective_tool_errors=0,
        segments=[dict(directory=str(parent), context_id=digest(str(parent)), requests=20,
            cumulative_requests=20, tool_errors=10, corrected_program_tool_errors=10)],
        corrected_calls=corrected, old_implementation=before, new_implementation=after, files=files,
        failed_arguments_adopted=False, saved_facts_adopted=False, production_import_allowed=False)


def prepare(parent, target, source=None):
    parent, target = Path(parent).resolve(), Path(target).resolve()
    proof = verify_failure(parent, source)
    if target.exists() or target == parent or target.is_relative_to(parent):
        raise ValueError('恢复目录不能覆盖原现场或已有恢复')
    reservation = parent.parent/'hint-recoveries'/(digest(str(parent))+'.json')
    reservation.parent.mkdir(exist_ok=True, mode=0o700)
    with reservation.open('x') as stream:
        json.dump(dict(parent=str(parent), target=str(target), state='preparing'), stream)
    recover(parent, target, 1)
    proof['root_recovery_directory'] = str(target)
    save(target/FILE, dict(proof, sha256=digest(proof)))
    save(reservation, dict(parent=str(parent), target=str(target), state='prepared', proof_sha256=digest(proof)))
    return proof


def verify_recovery(directory):
    directory = Path(directory).resolve()
    saved = protocol.load(directory/FILE)
    root = Path(saved['root_recovery_directory']).resolve()
    proof = verify_failure(saved['parent'], saved['source_directory'])
    proof['root_recovery_directory'] = str(root)
    if saved != dict(proof, sha256=digest(proof)):
        raise ValueError('提示恢复证明与原错误、源码或账簿不符')
    reservation = Path(proof['parent']).parent/'hint-recoveries'/(digest(proof['parent'])+'.json')
    if protocol.load(reservation) != dict(parent=proof['parent'], target=str(root),
            state='prepared', proof_sha256=digest(proof)):
        raise ValueError('提示恢复缺少唯一登记')
    verify_parents(directory)
    current, seen = directory, set()
    while current != root:
        if current in seen:
            raise ValueError('提示恢复链循环')
        seen.add(current)
        current = Path(protocol.load(current/'resume-parent.json')['directory']).resolve()
    note = protocol.load(root/'resume-parent.json')
    if note['directory'] != proof['parent'] or note['cumulative_requests'] != 20:
        raise ValueError('提示恢复未继承原20次用量')
    for name in ('manifest.json', 'execution-budget.json', 'execution-policy.json'):
        if file_fingerprint(root/name)['sha256'] != proof['files'][str(Path(proof['parent'])/name)]:
            raise ValueError('提示恢复改变了原合同')
    return proof, reservation


def verify_frozen_recovery(directory):
    directory = Path(directory).resolve()
    saved = protocol.load(directory/FILE)
    source = Path(saved['source_directory']).resolve()
    if file_fingerprint(source/Path(__file__).name)['sha256'] != saved['new_implementation'][Path(__file__).name]:
        raise ValueError('提示恢复的冻结核验器已改变')
    checked = subprocess.run([sys.executable, '-B', '-m', 'tools.zhiyongli.rebuild.candidate_hint_recovery', str(directory)],
        cwd=source.parents[2], capture_output=True, text=True, timeout=60, check=True)
    proof = {k: v for k, v in saved.items() if k != 'sha256'}
    if json.loads(checked.stdout) != dict(version=VERSION, corrected_program_tool_errors=10, proof_sha256=digest(proof)):
        raise ValueError('冻结核验器未确认同一提示恢复')
    return proof, Path(proof['parent']).parent/'hint-recoveries'/(digest(proof['parent'])+'.json')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    args = parser.parse_args()
    proof, _ = verify_recovery(args.directory)
    print(json.dumps(dict(version=VERSION, corrected_program_tool_errors=10, proof_sha256=digest(proof))))
