"""本机冻结来源候选执行器：共享100次累计预算，完成初评和另起会话复核。"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import signal
import sys
import subprocess

from . import candidate_protocol as protocol
from .candidate_review import prepare as prepare_review
from .execution import audit
from .inventory import save, file_fingerprint
from .candidate_faults import classify
from .quality_rule import VERSION
from .replay_scheduler import local_lock
from .production_runner import recover
from .task_index import build as build_index
from .timeline import digest


def recoverable_output_limit(directory, state, ledger):
    """输出已收口且没有半截工具调用时，允许换同版上下文继续。"""
    return (state.get('state') == 'output_limit'
            and state.get('stop_cause') == 'output_limit'
            and not state.get('pending_request')
            and not state.get('business_submitted')
            and not (Path(directory) / 'submitted.json').exists()
            and recoverable_known_failures(directory, ledger))


def launch(directory, contract, runtime, model_config, slot, *, source=None):
    source = Path(source or Path(__file__).resolve().parent)
    command = [shutil.which('node') or 'node', str(source/'pi_probe.mjs'), '--runtime', str(runtime),
               '--model-config', str(model_config), '--output', str(directory), '--contract', str(source/contract)]
    with (directory/'launch.log').open('a') as log:
        child = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT, pass_fds=(slot.fileno(),),
                                 start_new_session=True, env=dict(os.environ, ZHIYONGLI_REBUILD_PYTHON=sys.executable))
        try:
            # 候选由发送前阶段边界与请求空闲时限收口，不能强杀仍正常输出的在途请求。
            code = child.wait()
        except BaseException:
            try:
                os.killpg(child.pid, signal.SIGTERM)
                child.wait(timeout=10)
            except ProcessLookupError:
                pass
            except subprocess.TimeoutExpired:
                os.killpg(child.pid, signal.SIGKILL); child.wait()
            raise
    if code:
        state = protocol.load(directory/'run-state.json') if (directory/'run-state.json').exists() else {}
        raise RuntimeError('候选执行未完成：'+state.get('state','startup_failed'))
    ledger = audit(directory, persist=False)
    if not ledger['ready_for_semantic_review']:
        raise ValueError('候选模型执行回执未完整')
    state = protocol.load(directory/'run-state.json')
    if state.get('runtime_version') != '1.6.1' or state.get('reasoning_effort') != 'high' or ledger['cumulative_requests'] > 100:
        raise ValueError('候选执行身份或累计预算不符')
    for request in directory.glob('request-*.json'):
        payload = protocol.load(request)['payload']
        if payload.get('model') != 'deepseek-v4.1-flash-local' or (payload.get('reasoning_effort') or payload.get('reasoning',{}).get('effort')) != 'high':
            raise ValueError('候选实际模型请求漂移')
    return ledger


def phase(directory, contract, runtime, model_config, slot, *, source=None):
    """仅在业务阶段、上下文或时限的未发送边界轮换；原事实与累计预算保持。"""
    original=directory; current=directory
    previous_used = -1
    # 恢复次数由100次累计预算约束；不能另用4段上下文提前截断大窗口。
    for attempt in range(100):
        try:
            return current,launch(current,contract,runtime,model_config,slot,source=source)
        except RuntimeError:
            state_path=current/'run-state.json'
            state=protocol.load(state_path) if state_path.exists() else {}
            if state.get('state') not in {'context_budget_exhausted','time_budget_exhausted','stage_checkpoint'}:
                if state.get('state') != 'output_limit' or not recoverable_output_limit(current, state, audit(current, persist=False)):
                    raise
            if state['state']=='stage_checkpoint':
                from .execution import stage_boundary
                stage_boundary(current,state)
            if state['state']=='time_budget_exhausted':
                from .execution import time_boundary
                time_boundary(current,state)
            ledger=audit(current,persist=False)
            if (ledger['unknown_requests'] or not recoverable_known_failures(current, ledger) or ledger['issues']
                    or ledger['cumulative_requests']>=100 or ledger['cumulative_requests']<=previous_used):
                raise
            previous_used=ledger['cumulative_requests']
            target=original.parent/(original.name+'-context-'+str(attempt+2))
            recover(current,target,attempt+1,preserve_implementation=True)
            # 恢复仍使用本次首次启动冻结的代码，不能随工作区改动漂移。
            source=original/'implementation/tools/zhiyongli/rebuild'
            current=target
            print(json.dumps(dict(phase='stage_rotation' if state['state']=='stage_checkpoint' else 'context_rotation',inherited_requests=ledger['cumulative_requests'])),flush=True)
    raise RuntimeError('候选上下文轮换次数用完，保持技术待完成')


def recoverable_known_failures(directory, ledger):
    """只接受已留证、无半截工具调用的输出截断；其他失败仍禁止自动续跑。"""
    if ledger['unknown_requests'] or ledger['issues']:
        return False
    failures=[row for row in ledger['requests'] if row['status'] in {'output_limit','provider_failure'}]
    if any(row['status'] != 'output_limit' for row in failures):
        return not failures
    proofs=[]
    for path in Path(directory).glob('output-limit-boundary*.json'):
        try:
            proof=protocol.load(path)
        except (OSError, ValueError, TypeError):
            return False
        if proof.get('version') != 'zhiyongli-output-limit-boundary-20261213.1' or proof.get('request_sent') is not True:
            return False
        if proof.get('partial_tool_call') is True or proof.get('pending_request') is not None:
            return False
        proofs.append(proof)
    return len(proofs) >= len(failures)


def execution_summary(output):
    """技术停止也保留实际用量与终态；不能因无报告而漏记请求。"""
    segments=[]
    for path in sorted(output.glob('*/run-state.json')):
        ledger=audit(path.parent,persist=False)
        state=protocol.load(path)
        segments.append(dict(directory=str(path.parent),state=ledger['native_state'],
            cumulative_requests=ledger['cumulative_requests'],new_requests=len(ledger['requests']),
            tool_errors=state.get('tool_errors',0),tool_error_limit=state.get('tool_error_limit'),stop_cause=state.get('stop_cause'),
            **({key:state[key] for key in ('corrected_program_tool_errors','effective_tool_errors')} if state.get('corrected_program_tool_errors') else {}),
            unknown_requests=ledger['unknown_requests'],known_failures=ledger['known_failures'],issues=ledger['issues']))
    return dict(cumulative_requests=max((row['cumulative_requests'] for row in segments),default=0),
                execution_segments=segments)


def continue_case(previous, output, runtime, model_config, *, hint_recovery=False):
    """仅续接已知上下文停止；旧失败、源码、原事实和累计预算全部保留。"""
    previous,output,runtime,model_config=[Path(p).resolve() for p in (previous,output,runtime,model_config)]
    validate_output(output,previous)
    protocol.verify(previous)
    state=protocol.load(previous/'run-state.json')
    if hint_recovery:
        from .candidate_hint_recovery import verify_failure
        verify_failure(previous)
    elif state.get('state') not in {'context_budget_exhausted','time_budget_exhausted','stage_checkpoint'} or (previous/'submitted.json').exists():
        raise ValueError('只允许续接尚未提交的上下文或时限边界，不重跑已完成或其他失败')
    if state['state']=='time_budget_exhausted':
        from .execution import time_boundary
        time_boundary(previous,state)
    if state['state']=='stage_checkpoint':
        from .execution import stage_boundary
        stage_boundary(previous,state)
    ledger=audit(previous,persist=False)
    if ledger['unknown_requests'] or ledger['known_failures'] or ledger['issues'] or ledger['cumulative_requests']>=100:
        raise ValueError('原回执未清楚或预算耗尽，禁止续发')
    source=Path(__file__).resolve().parent if hint_recovery else previous/'implementation/tools/zhiyongli/rebuild'
    for name,sha in protocol.load(previous/'implementation-manifest.json')['files'].items():
        if file_fingerprint(previous/'implementation/tools/zhiyongli/rebuild'/name)['sha256']!=sha:
            raise ValueError('原冻结实现已变化，禁止恢复')
    output.mkdir(parents=True,mode=0o700)
    save(output/'continuation.json',dict(parent=str(previous),inherited_requests=ledger['cumulative_requests'],
        frozen_implementation_sha256=hashlib.sha256((previous/'implementation-manifest.json').read_bytes()).hexdigest(),
        reason='2238一次提示误拒恢复，原20次及10条错误保留，不采用失败提交' if hint_recovery else
               '候选协调器取消4段上下文截断，评分实现不变，累计上限仍为100'))
    with local_lock(output.parent/'candidate-model-slot.lock') as slot:
        try:
            original=output/'assessment'
            if hint_recovery:
                from .candidate_hint_recovery import prepare
                prepare(previous, original, source)
            else:
                recover(previous,original,1,preserve_implementation=True)
            case,initial=phase(original,'candidate_contract.cjs',runtime,model_config,slot,source=source)
            review=output/'review';prepare_review(case,review)
            save(review/'execution-budget.json',dict(case_id=protocol.load(review/'manifest.json')['case_id'],
                phase='candidate_independent_review',max_requests=100))
            review,reviewed=phase(review,'candidate_review_contract.cjs',runtime,model_config,slot,
                source=original/'implementation/tools/zhiyongli/rebuild')
            result=protocol.load(review/'submitted.json')
            receipt=dict(version=protocol.VERSION,state=result['status'],conflicts=result['conflicts'],
                initial_requests=initial['cumulative_requests'],cumulative_requests=reviewed['cumulative_requests'],
                assessment_directory=str(case),review_directory=str(review),
                candidate_report_sha256=protocol.load(case/'report.json')['sha256'],review_sha256=digest(result),
                production_import_allowed=False,production_touched=False)
        except Exception as error:
            summary=execution_summary(output)
            summary['cumulative_requests']=max(ledger['cumulative_requests'],summary['cumulative_requests'])
            receipt=dict(version=protocol.VERSION,state='technical_pending',error_type=type(error).__name__,
                failure=classify(error,execution_segments=summary['execution_segments']),**summary,production_import_allowed=False,production_touched=False)
            save(output/'acceptance.json',receipt)
            raise
    save(output/'acceptance.json',receipt)
    return receipt



def validate_output(output, *sources):
    if output.exists() or any(output==source or output in source.parents or source in output.parents for source in sources):
        raise ValueError('输出必须是新的隔离目录，不能位于来源目录内或覆盖冻结来源')
    roots=(Path('/state'),Path('/data/zhiyongli/state'))
    if any(output==root or root in output.parents for root in roots):
        raise ValueError('本机候选禁止写生产状态根目录')


def run(frozen, output, runtime, model_config, *, prior_report=None, prior_manifest=None):
    frozen, output, runtime, model_config = [Path(path).resolve() for path in (frozen, output, runtime, model_config)]
    validate_output(output,frozen)
    before = hashlib.sha256((frozen/'manifest.json').read_bytes()).hexdigest()
    output.mkdir(parents=True, mode=0o700)
    case = output/'assessment'; case.mkdir(mode=0o700)
    shutil.copyfile(frozen/'manifest.json', case/'manifest.json')
    protocol.initialize(case)
    build_index(case)
    if prior_report is not None or prior_manifest is not None:
        if prior_report is None or prior_manifest is None:raise ValueError('取证位置须同时绑定原报告和原冻结来源')
        from .candidate_prior_sources import prepare
        prepare(case,prior_report,prior_manifest)
    save(case/'quality-rule.json', dict(rule_id=VERSION))
    save(case/'execution-budget.json', dict(case_id=protocol.load(case/'manifest.json')['case_id'],phase='candidate_assessment', max_requests=100))
    if not protocol.load(case/'manifest.json')['records']:
        manifest = protocol.load(case/'manifest.json')
        if not manifest.get('source_complete',True):
            receipt=dict(version=protocol.VERSION,state='source_pending',production_import_allowed=False,production_touched=False)
        else:
            from . import quality_agent, task_agent, candidate_agent
            from .evidence import Evidence
            from .quality_rule import ITEM_CODES
            evidence=Evidence(case)
            try:
                save(case/'implementation-manifest.json',dict(mode='source_empty', files={name:file_fingerprint(Path(__file__).with_name(name))['sha256']
                     for name in ('candidate_run.py','candidate_agent.py','candidate_protocol.py','candidate_decision.py','assessment_support.py','quality_agent.py','quality_rule.py','task_quality_scores.py')}))
                save(case/'source-dispositions.json', {})
                saved=task_agent.state(case,evidence)
                save(case/'candidate-selection.json',dict(version=protocol.VERSION,source_dispositions_sha256=digest({}),
                     analysis_sha256=digest(saved['analysis']),inventory_sha256=protocol.source_inventory(evidence)['sha256'],
                     source_occurrence_bindings={},unresolved_navigation_groups=[],independent_challenges=dict(samples=[],frame_size=0,audit_budget=8),tasks=[],counter_checks=[],unselected_candidates=[],completion_source='source_empty'))
                from .candidate_item_selection import source_links_enabled
                if source_links_enabled(protocol.VERSION):
                    selection=protocol.load(case/'candidate-selection.json')
                    save(case/'candidate-selection.json',dict(selection,source_candidate_bindings={}))
                for code in ITEM_CODES:
                    quality_agent.save_item(case,evidence,task_agent.state(case,evidence),dict(item_code=code,observations=[],capability_cases=[]))
                candidate_agent.dispatch(case,'quality_finish',dict(summary='既定范围采集成功但来源为零，程序说明，不生成能力分或评级。',limitations=[]))
            finally:
                evidence.close()
            report=protocol.load(case/'report.json')
            report.update(semantic_validation='not_required_empty_source',execution_proof=dict(runtime='source_empty',requests=0))
            report.pop('sha256');report['sha256']=digest(report);save(case/'report.json',report)
            receipt=dict(version=protocol.VERSION,state='source_empty',cumulative_requests=0,production_import_allowed=False,production_touched=False)
        save(output/'acceptance.json',receipt)
        return receipt
    with local_lock(output.parent/'candidate-model-slot.lock') as slot:
        try:
            print(json.dumps(dict(phase='assessment', state='started')), flush=True)
            original_case=case
            case,initial = phase(case, 'candidate_contract.cjs', runtime, model_config, slot)
            review = output/'review'
            prepare_review(case, review)
            save(review/'execution-budget.json', dict(case_id=protocol.load(review/'manifest.json')['case_id'],phase='candidate_independent_review', max_requests=100))
            print(json.dumps(dict(phase='review', inherited_requests=initial['cumulative_requests'])), flush=True)
            review,reviewed = phase(review, 'candidate_review_contract.cjs', runtime, model_config, slot,
                                   source=original_case/'implementation/tools/zhiyongli/rebuild')
            result = protocol.load(review/'submitted.json')
            receipt = dict(version=protocol.VERSION, state=result['status'], conflicts=result['conflicts'],
                           initial_requests=initial['cumulative_requests'], cumulative_requests=reviewed['cumulative_requests'],
                           assessment_directory=str(case), review_directory=str(review),
                           candidate_report_sha256=protocol.load(case/'report.json')['sha256'],
                           review_sha256=digest(result), production_import_allowed=False, production_touched=False)
        except Exception as error:
            summary=execution_summary(output)
            receipt = dict(version=protocol.VERSION, state='technical_pending', error_type=type(error).__name__,
                           failure=classify(error,execution_segments=summary['execution_segments']), alert_delivery='not_configured',
                           **summary,
                           production_import_allowed=False, production_touched=False)
            save(output/'acceptance.json', receipt)
            raise
        finally:
            if hashlib.sha256((frozen/'manifest.json').read_bytes()).hexdigest() != before:
                raise ValueError('冻结来源清单在候选执行中发生改变')
    save(output/'acceptance.json', receipt)
    return receipt


def recheck(parent, previous_review, output, runtime, model_config):
    """复核协议修订另起会话，继承前轮全部请求，不重评或覆盖原候选。"""
    parent,previous_review,output,runtime,model_config=[Path(path).resolve() for path in (parent,previous_review,output,runtime,model_config)]
    validate_output(output,parent,previous_review)
    output.mkdir(parents=True,mode=0o700)
    with local_lock(output.parent/'candidate-model-slot.lock') as slot:
        prepare_review(parent,output/'review',previous_review=previous_review)
        before=protocol.load(previous_review/'run-state.json')['cumulative_requests']
        review=output/'review'
        save(review/'execution-budget.json',dict(case_id=protocol.load(review/'manifest.json')['case_id'],phase='candidate_independent_review',max_requests=100))
        print(json.dumps(dict(phase='recheck',inherited_requests=before)),flush=True)
        review,ledger=phase(review,'candidate_review_contract.cjs',runtime,model_config,slot)
        result=protocol.load(review/'submitted.json')
        receipt=dict(version=protocol.VERSION,state=result['status'],conflicts=result['conflicts'],
                     previous_cumulative_requests=before,cumulative_requests=ledger['cumulative_requests'],
                     new_requests=ledger['cumulative_requests']-before,production_import_allowed=False,production_touched=False)
        save(output/'acceptance.json',receipt)
        return receipt


def continue_review(previous_review, output, runtime, model_config):
    """续接尚未提交的独立复核检查点；不要求上一轮已有submitted.json。"""
    previous_review, output, runtime, model_config = [Path(path).resolve()
        for path in (previous_review, output, runtime, model_config)]
    validate_output(output, previous_review)
    protocol.verify(previous_review)
    state = protocol.load(previous_review/'run-state.json')
    if state.get('state') not in {'context_budget_exhausted', 'time_budget_exhausted', 'stage_checkpoint'} \
            or (previous_review/'submitted.json').exists():
        raise ValueError('只允许续接尚未提交的复核检查点')
    if state['state'] == 'stage_checkpoint':
        from .execution import stage_boundary
        stage_boundary(previous_review, state)
    elif state['state'] == 'time_budget_exhausted':
        from .execution import time_boundary
        time_boundary(previous_review, state)
    ledger = audit(previous_review, persist=False)
    if ledger['unknown_requests'] or ledger['known_failures'] or ledger['issues'] or ledger['cumulative_requests'] >= 100:
        raise ValueError('复核检查点账簿未清楚或预算已耗尽，禁止续发')
    output.mkdir(parents=True, mode=0o700)
    with local_lock(output.parent/'candidate-model-slot.lock') as slot:
        review = output/'review'
        recover(previous_review, review, 1, preserve_implementation=True)
        review, reviewed = phase(review, 'candidate_review_contract.cjs', runtime, model_config, slot,
                                 source=previous_review/'implementation/tools/zhiyongli/rebuild')
        result = protocol.load(review/'submitted.json')
        receipt = dict(version=protocol.VERSION, state=result['status'], conflicts=result['conflicts'],
                       previous_cumulative_requests=ledger['cumulative_requests'],
                       cumulative_requests=reviewed['cumulative_requests'],
                       review_directory=str(review), review_sha256=digest(result),
                       production_import_allowed=False, production_touched=False)
    save(output/'acceptance.json', receipt)
    return receipt


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    source=parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--frozen',type=Path)
    source.add_argument('--candidate',type=Path)
    source.add_argument('--resume-case',type=Path)
    source.add_argument('--resume-hint-error',type=Path)
    parser.add_argument('--previous-review',type=Path)
    for name in ('output','runtime','model-config'):
        parser.add_argument('--'+name, type=Path, required=True)
    args = parser.parse_args()
    if args.candidate and not args.previous_review:
        parser.error('复核修订必须提供--previous-review继承全部已用预算')
    result=(continue_case(args.resume_hint_error,args.output,args.runtime,args.model_config,hint_recovery=True) if args.resume_hint_error else
            continue_case(args.resume_case,args.output,args.runtime,args.model_config) if args.resume_case else
            recheck(args.candidate,args.previous_review,args.output,args.runtime,args.model_config) if args.candidate
            else run(args.frozen,args.output,args.runtime,args.model_config))
    print(json.dumps(result,ensure_ascii=False))
