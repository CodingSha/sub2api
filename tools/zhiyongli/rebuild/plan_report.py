"""方案报告的封装复核；实际执行与窗口证明仍由公共formal服务负责。"""
from ..plan.runtime import frozen,registered,rubric
from ..plan.contract import identity,digest
from ..plan.calculator import calculate
from .evidence import Evidence
from .analysis import validate
from .plan_agent import checked_observations,require_rules


def verify(directory,report,candidate):
    plan=frozen(directory)
    if registered(identity(plan))!=plan or report['rule']!=rubric(plan):raise ValueError('报告未使用登记冻结方案')
    if candidate['analysis']['case_id']!=report['source']['case_id']:raise ValueError('方案事实与来源不符')
    evidence=Evidence(directory)
    try:
        if evidence.allowed:require_rules(directory,evidence)
        validate(candidate['analysis'],evidence,partial=True)
        rows=[]
        for item in candidate['items']:
            source=item['quality_score']['observations']
            keys=('task_id','facet_code','state','level','reason','fact_ids','context_fact_ids','evidence_state','evidence_note','limitations')
            checked=checked_observations(plan,dict(analysis=candidate['analysis']),item['item_code'],[{k:r[k] for k in keys} for r in source])
            if checked!=source:raise ValueError('方案判断与原事实不符')
            rows.extend(checked)
        if [i['item_code'] for i in candidate['items']]!=[i['item_code'] for i in report['items']] or set(i['item_code'] for i in candidate['items'])!={i['code'] for i in plan['items']}:
            raise ValueError('方案分项不完整')
        period=report['period']
        result=calculate(plan,rows,source_complete=report['coverage']['source_complete'],is_month=period['start'][8:10]=='01' and period['end'][8:10]=='01')
        for expected,actual in zip(result['items'],report['items']):
            # 报告分项顺序由保存顺序决定，按编号匹配而非假定模型顺序。
            actual=next(i for i in report['items'] if i['item_code']==expected['code'])
            if actual['dimension_code']!=expected['dimension'] or actual['quality_score']['exact']!=expected['exact'] or actual['score']!=(float(expected['score']) if expected['score'] is not None else None):
                raise ValueError('方案分项计算不一致')
        if result['calculation']!=report['calculation']:raise ValueError('方案总分计算不一致')
        return result['calculation']
    finally:evidence.close()
