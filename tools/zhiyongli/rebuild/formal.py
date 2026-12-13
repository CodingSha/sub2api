"""将有完整执行回执的报告封装为正式合同；不修改事实、评价或分数。"""
import copy
import json
from pathlib import Path

from .execution import audit
from .inventory import save
from .rules import ASPECT_CANDIDATE, rubric
from .scores import monthly_assessment, weekly
from .timeline import digest

VERSION = 'zhiyongli-process-report-20261129.3'


class AssessmentPending(ValueError):
    """候选只有技术待完成项，允许保留已有评分并从检查点继续。"""


def build(directory, *, closing_directory=None, provisional=False):
    directory = Path(directory)
    if (directory/'candidate-policy.json').exists():
        raise ValueError('隔离候选不能封装为正式生产报告')
    ledger = audit(directory)
    if not ledger['ready_for_semantic_review']:
        raise ValueError('正式报告要求评审已完整结束')
    report = json.loads((directory / 'report.json').read_text())
    candidate = json.loads((directory / 'submitted.json').read_text())
    if report['source']['candidate_sha256'] != digest(candidate):
        raise ValueError('报告不是本次已核候选')
    original = copy.deepcopy(report)
    from .quality_rule import active, rubric as quality_rubric
    from ..plan.runtime import active as plan_active, frozen, rubric as plan_rubric, REPORT_VERSION
    is_plan=plan_active(directory)
    expected = plan_rubric(frozen(directory)) if is_plan else quality_rubric() if active(directory) else rubric(ASPECT_CANDIDATE)
    if report['rule'] != expected or report['sha256'] != digest({k: v for k, v in report.items() if k != 'sha256'}):
        raise ValueError('规则或报告正文已改变')
    current = directory
    replay=directory/'finish-replay.json'
    if replay.exists():current=Path(json.loads(replay.read_text())['parent'])
    visited = set()
    repair = None
    while True:
        if current.resolve() in visited:
            raise ValueError('执行继承形成循环')
        visited.add(current.resolve())
        state = json.loads((current / 'run-state.json').read_text())
        budget_path=current/'execution-budget.json'
        budget=json.loads(budget_path.read_text()) if budget_path.exists() else {}
        if budget.get('contract_repair'):
            from .contract_repair import validate as validate_repair
            found=budget['contract_repair'];validate_repair(found)
            if repair is not None and repair!=found:raise ValueError('报告不能叠加历史缺陷恢复额度')
            repair=found
        if state.get('model') != 'deepseek-v4.1-flash-local' or state.get('runtime_version') != '1.6.1':
            raise ValueError('执行模型或Pi版本漂移')
        for n in range(1, state['requests'] + 1):
            payload = json.loads((current / f'request-{n}.json').read_text())['payload']
            if payload.get('model') != state['model'] or (payload.get('reasoning_effort') or payload.get('reasoning', {}).get('effort')) != 'high':
                raise ValueError('实际请求未固定模型和high')
        parent = current / 'resume-parent.json'
        if not parent.exists():
            break
        current = Path(json.loads(parent.read_text())['directory'])
    if not report['coverage'].get('source_complete') and closing_directory is None and not provisional:
        raise ValueError('来源未完整，不能生成正式报告')
    if any(row.get('blocking') or row['state'] in {'data_pending', 'needs_review'} for row in report['items']):
        raise AssessmentPending('仍有技术未完成或争议分项')
    period = report['period']
    options = dict(source_complete=True, expected_items=[row['item_code'] for row in expected['items']])
    is_month = period['start'][8:10] == '01' and period['end'][8:10] == '01'
    if is_plan:
        from .plan_report import verify
        calculation=verify(directory,report,candidate)
    elif active(directory):
        from .task_quality_scores import aggregate
        calculation = aggregate(report['items'],source_complete=report['coverage']['source_complete'],is_month=is_month)['calculation']
    else:
        calculation = (monthly_assessment(report['items'], period['start'][:10], period['end'][:10], **options)
                       if is_month else weekly(report['items'], **options))
    if calculation != report['calculation']:
        raise ValueError('原报告算分不一致')
    if provisional:
        if closing_directory is not None:raise ValueError('准备核验不能同时封口')
        return report
    if closing_directory is not None:
        if not active(directory):raise ValueError('封口复用只支持当前逐任务质量规则')
        from .closure_reuse import close_report
        report = close_report(report, directory, Path(closing_directory), ledger)
    report.update(version=REPORT_VERSION if is_plan else VERSION, status='validated', model_settings=dict(reasoning_effort='high'),
                  execution_proof=dict(ledger_sha256=digest(ledger), runtime='pi', runtime_version='1.6.1',
                                       requests=ledger['cumulative_requests']))
    if repair:
        if not 100<ledger['cumulative_requests']<=112:raise ValueError('历史合同恢复累计额度不符')
        report['execution_proof']['contract_repair']={k:v for k,v in repair.items() if k!='parent_directory'}
    report['period'] = dict(report['period'], scope_kind='production_period')
    report.pop('sha256')
    report['sha256'] = digest(report)
    save((Path(closing_directory) if closing_directory is not None else directory) / 'formal-report.json', report)
    if original != json.loads((directory / 'report.json').read_text()):
        raise ValueError('封装不能修改原研究报告')
    return report
