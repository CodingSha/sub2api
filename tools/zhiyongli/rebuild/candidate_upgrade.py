"""显式续接评分合同相同的本地失败检查点，保留原失败与全部累计成本。"""
from pathlib import Path

from . import candidate_protocol as protocol,candidate_run
from .execution import audit
from .inventory import save,file_fingerprint
from .production_runner import recover
from .replay_scheduler import local_lock
from .timeline import digest
from .resume import verify as verify_parents


VERSION='zhiyongli-compatible-assessment-upgrade-20261209.1'
CARRY_FILES=('analysis.py','evidence.py','timeline.py','task_agent.py','quality_agent.py','quality_rule.py',
    'task_quality_scores.py','candidate_decision.py','candidate_payload.py','candidate_grading.py',
    'candidate_grading_contract.cjs','candidate_fact_revision.py')


def compatibility(parent,source=None):
    """只继承已存P/M/J；不追认未提交输出、旧产物核查或复核。"""
    parent=Path(parent).resolve();source=Path(source or Path(__file__).resolve().parent)
    marker=protocol.load(parent/protocol.MARKER);manifest=protocol.load(parent/'manifest.json')
    if (protocol.VERSION!='zhiyongli-evidence-candidate-20261209.98'
            or marker.get('version') not in {'zhiyongli-evidence-candidate-20261209.96','zhiyongli-evidence-candidate-20261209.97'}
            or marker.get('production_import_allowed') is not False or marker.get('manifest_sha256')!=digest(manifest)
            or any((parent/name).exists()for name in ('job.json','production-state.json','submitted.json','report.json','candidate-review-input.json'))):
        raise ValueError('只接收未发布且未完成的96/97本地初评检查点')
    state=protocol.load(parent/'run-state.json');ledger=audit(parent,persist=False)
    if (state.get('state')!='output_limit' or state.get('phase')!='candidate_assessment' or state.get('pending_request')
            or ledger['unknown_requests'] or ledger['issues'] or ledger['known_failures']!=1
            or not 0<ledger['cumulative_requests']<100 or state.get('request_limit')!=100
            or not 0<=state.get('tool_errors',0)<10):
        raise ValueError('只续接最后一次已知输出容量失败；未知、账簿异常或预算耗尽不自动恢复')
    verify_parents(parent)
    chain=[];current=parent;seen=set()
    while True:
        if current in seen:raise ValueError('原执行链形成循环')
        seen.add(current);native=protocol.load(current/'run-state.json');entry=audit(current,persist=False)
        if (native.get('runtime_version')!='1.6.1' or native.get('reasoning_effort')!='high' or native.get('phase')!='candidate_assessment'
                or native.get('request_limit')!=100 or entry['unknown_requests'] or entry['issues']
                or current!=parent and entry['known_failures']
                or any(row['http']!=200 or not row['response_id']for row in entry['requests'])):
            raise ValueError('旧执行链含未核清请求或执行身份不符')
        chain.append((current,native,entry))
        link=current/'resume-parent.json'
        if not link.exists():break
        current=Path(protocol.load(link)['directory']).resolve()
    used=0;errors=0
    for directory,native,entry in reversed(chain):
        if native.get('resume_requests',0)!=used or entry['cumulative_requests']!=used+len(entry['requests']):
            raise ValueError('原执行链的累计预算不连续')
        if native.get('inherited_tool_errors',0)!=errors or native.get('tool_errors',0)<errors:
            raise ValueError('原执行链的工具错误次数被清零')
        used=entry['cumulative_requests'];errors=native.get('tool_errors',0)
    response=protocol.load(parent/f"response-{state['requests']}.json")
    if (response.get('stopReason')!='length' or not response.get('content')
            or any(part.get('type')!='thinking' for part in response['content'])
            or any(row['status']!='completed' for row in ledger['requests'][:-1])
            or ledger['requests'][-1]['status']!='output_limit'):
        raise ValueError('失败输出不是未提交的纯推理，不能自动采用或丢弃其中主张')
    claims=protocol.load(parent/'candidate-task-claims.json')if(parent/'candidate-task-claims.json').exists()else{}
    saved=protocol.load(parent/'task-agent-staged.json')
    if claims or saved.get('claim_support') or any(row['facet_code'][0]not in 'PMJ'
            for item in saved['items']for row in item['quality_score']['observations']):
        raise ValueError('仅复用旧P/M/J判断；产物核查、E或复核须另行证明兼容')
    carry={name:file_fingerprint(source/name)['sha256']for name in CARRY_FILES}
    for directory,_,_ in chain:
        frozen=directory/'implementation/tools/zhiyongli/rebuild';snapshot=protocol.load(directory/'implementation-manifest.json')['files']
        if any(file_fingerprint(frozen/name)['sha256']!=sha for name,sha in snapshot.items()):raise ValueError('原冻结实现已改变')
        if any(snapshot.get(name)!=sha for name,sha in carry.items()):raise ValueError('评分或原文合同发生变化，不能自动复用旧判断')
    preserved={name:file_fingerprint(parent/name)['sha256']for name in ('manifest.json','task-index.json','task-index.sqlite',
        'candidate-selection.json','task-agent-staged.json','execution-budget.json','execution-policy.json',protocol.MARKER)}
    return dict(version=VERSION,parent=str(parent),parent_version=marker['version'],candidate_version=protocol.VERSION,
        case_id=manifest['case_id'],inherited_requests=ledger['cumulative_requests'],request_limit=100,
        inherited_tool_errors=state['tool_errors'],historical_known_output_failures=1,compatible_scoring_files=carry,
        preserved_files=preserved,parent_state_sha256=file_fingerprint(parent/'run-state.json')['sha256'],
        parent_implementation_sha256=file_fingerprint(parent/'implementation-manifest.json')['sha256'],
        adopted_failed_output=False,formal_compatibility_verified=False,production_import_allowed=False)


def prepare(parent,output,source=None):
    note=compatibility(parent,source);parent=Path(parent).resolve();output=Path(output).resolve()
    if output.exists()or output==parent or output.is_relative_to(parent):raise ValueError('续接必须使用新的独立目录')
    output.mkdir(parents=True,mode=0o700);case=output/'assessment'
    recover(parent,case,protocol.load(parent/'resume-parent.json').get('resume_count',0)+1 if(parent/'resume-parent.json').exists()else 1)
    for name,sha in note['preserved_files'].items():
        if file_fingerprint(case/name)['sha256']!=sha:raise ValueError('继承时改写了来源、选择、原判断或预算')
    (case/protocol.MARKER).rename(case/'candidate-policy.inherited.json')
    protocol.initialize(case)
    note['directory']=str(case);note['sha256']=digest(note)
    save(case/'candidate-upgrade.json',note);save(output/'upgrade.json',note)
    return case,note


def run(parent,output,runtime,model_config):
    """新执行保持原来源、31等已用次数和失败；完整发布核验仍单独进行。"""
    parent=Path(parent).resolve();output=Path(output).resolve()
    with local_lock(output.parent/'candidate-model-slot.lock')as slot:
        case,note=prepare(parent,output);original=case
        try:
            case,initial=candidate_run.phase(case,'candidate_contract.cjs',runtime,model_config,slot)
            review=output/'review';candidate_run.prepare_review(case,review)
            save(review/'execution-budget.json',dict(case_id=note['case_id'],phase='candidate_independent_review',max_requests=100))
            review,ledger=candidate_run.phase(review,'candidate_review_contract.cjs',runtime,model_config,slot,
                source=original/'implementation/tools/zhiyongli/rebuild')
            result=protocol.load(review/'submitted.json')
            receipt=dict(version=protocol.VERSION,state=result['status'],conflicts=result['conflicts'],
                cumulative_requests=ledger['cumulative_requests'],assessment_directory=str(case),review_directory=str(review),
                candidate_report_sha256=protocol.load(case/'report.json')['sha256'],production_import_allowed=False)
        except Exception as error:
            summary=candidate_run.execution_summary(output)
            receipt=dict(version=protocol.VERSION,state='technical_pending',error_type=type(error).__name__,
                failure=candidate_run.classify(error,execution_segments=summary['execution_segments']),**summary,production_import_allowed=False)
            save(output/'acceptance.json',dict(receipt,inherited_requests=note['inherited_requests'],historical_known_output_failures=1,upgrade_sha256=note['sha256']))
            raise
        finally:
            if any(file_fingerprint(parent/name)['sha256']!=sha for name,sha in note['preserved_files'].items()):
                raise ValueError('原来源或检查点已改变')
        receipt.update(inherited_requests=note['inherited_requests'],historical_known_output_failures=1,upgrade_sha256=note['sha256'])
        save(output/'acceptance.json',receipt)
        return receipt
