"""整月证据与已审定期间完全相同时复用判断；没有新的模型调用。"""
import copy
import hashlib
import json
from pathlib import Path

from .inventory import save
from .timeline import digest


NOTE='derived-period.json'
MATERIAL=('version','rubric','facts','input_attributions','tasks','goal_facts','fact_constraints',
          'fact_reviews','quality_issues','outcome_facts','task_associations')


def verify(directory):
    path=directory/NOTE
    if not path.exists():return
    for name,signature in json.loads(path.read_text())['files'].items():
        source=Path(name)
        if not source.is_file() or hashlib.sha256(source.read_bytes()).hexdigest()!=signature:
            raise ValueError('复用依据或月度材料已改变，不能沿用旧判断')


def prepare(parent,directory):
    from .execution import audit
    from .period import packet,result_for
    if (directory/'submitted.json').exists() or (directory/'run-state.json').exists():
        raise ValueError('目标周期已有执行或候选，不能覆盖或绕过未知请求')
    ledger=audit(parent)
    if ledger['runtime'] not in {'pi','dsh'} or not ledger['ready_for_semantic_review'] or ledger['unknown_requests']:
        raise ValueError('只复用已完整结束且回执核清的原生评审')
    previous=packet(parent);current=packet(directory)
    if current.get('assessment_kind')!='month_whole_evidence_candidate':raise ValueError('此复用入口只生成整月候选')
    if any(previous.get(key)!=current.get(key) for key in MATERIAL):raise ValueError('规则、事实或复查已变化，不能复用期间判断')
    old_manifest=json.loads((parent/'manifest.json').read_text());new_manifest=json.loads((directory/'manifest.json').read_text())
    if old_manifest.get('period',{}).get('worktime_scope')!=new_manifest.get('period',{}).get('worktime_scope'):
        raise ValueError('工作时段合同不同，不能沿用旧周期判断')
    if old_manifest['records']!=new_manifest['records'] or old_manifest['timeline']!=new_manifest['timeline']:
        raise ValueError('整月来源集合或顺序不同，不能复用期间判断')
    original=json.loads((parent/'submitted.json').read_text())
    if original['packet_sha256']!=digest(previous):raise ValueError('父候选未绑定原周期材料')
    if any(row['necessary_gap'] for row in original['items']):
        raise ValueError('已知必要缺口须先核对月末处置，不能直接沿用期间分数')
    candidate=copy.deepcopy(original)
    calculation=result_for(directory,current,candidate['items'])
    candidate.update(case_id=current['case_id'],packet_sha256=digest(current),period=current['period'],
        calculation=calculation,
        summary='本月来源记录与已审定期间完全一致，保留逐项评价与证据边界。'+
                ({'data_pending':'仍有待复核内容，本月不形成总分及评级。',
                  'observation_only':'可评维度保留，缺维不形成月总分及评级。',
                  'scored':'月总分与评级按整月四维资格计算。'}[calculation['status']]))
    candidate['reuse']=dict(kind='identical_month_evidence',parent_candidate_sha256=digest(original),new_model_requests=0)
    files={str(path.resolve()):hashlib.sha256(path.read_bytes()).hexdigest() for path in (
        parent/'manifest.json',parent/'period-packet.json',parent/'submitted.json',parent/'implementation-manifest.json',
        directory/'manifest.json',directory/'period-packet.json',directory/'period-packet-sha.json')}
    save(directory/NOTE,dict(parent=str(parent.resolve()),files=files,candidate_sha256=digest(candidate),
        parent_candidate_sha256=digest(original),limitation='判断来自已核清的父阶段；本阶段为确定性复用，没有重新发送模型请求。'))
    save(directory/'submitted.json',candidate)
    save(directory/'validation.json',dict(candidate_sha256=digest(candidate),structural_validation='validated_identical_evidence_reuse'))
    save(directory/'implementation-manifest.json',dict(kind='deterministic_period_reuse',
        file_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),parent_implementation_sha256=ledger['implementation_manifest_sha256']))
    return audit_reuse(directory)


def audit_reuse(directory):
    from .execution import audit
    if (directory/'run-state.json').exists():raise ValueError('复用周期出现原生执行记录，不能忽略其请求状态')
    verify(directory);note=json.loads((directory/NOTE).read_text());parent=audit(Path(note['parent']))
    candidate=json.loads((directory/'submitted.json').read_text())
    if digest(candidate)!=note['candidate_sha256']:raise ValueError('复用候选与派生记录不一致')
    if not parent['ready_for_semantic_review'] or parent['candidate_sha256']!=note['parent_candidate_sha256']:
        raise ValueError('父评审不再满足复用条件')
    result=dict(version='zhiyongli-period-reuse-20261129.1',runtime='deterministic_reuse',model=parent['model'],
        native_state='reused',phase='period_judgment_reuse',requests=[],cumulative_requests=0,completed_requests=0,
        known_failures=0,unknown_requests=0,issues=[],business_submitted=True,candidate_sha256=digest(candidate),
        ready_for_semantic_review=True,parent_execution=dict(directory=note['parent'],runtime=parent['runtime'],
            cumulative_requests=parent['cumulative_requests'],candidate_sha256=parent['candidate_sha256']),
        implementation_manifest_sha256=digest(json.loads((directory/'implementation-manifest.json').read_text())),
        limitation=note['limitation'])
    save(directory/'execution-ledger.json',result);return result
