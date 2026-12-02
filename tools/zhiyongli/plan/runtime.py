"""管理员登记的只读方案及作业快照；不加载包内可执行代码。"""
import json
import os
from pathlib import Path
from .contract import load,validate,identity,digest

SNAPSHOT='review-plan.json'
REPORT_VERSION='zhiyongli-plan-report-v1'


def registered(rule):
    root=os.environ.get('ZHIYONGLI_PLAN_REGISTRY')
    if not root:raise ValueError('方案登记目录未配置')
    if not isinstance(rule,str) or not rule.startswith('plan:'):raise ValueError('方案标识无效')
    # 文件名由完整规则身份的摘要定位，避免路径拼接与目录遍历。
    path=Path(root)/(digest(rule)+'.json')
    plan=load(path,ready=True)
    if identity(plan)!=rule:raise ValueError('登记方案身份不符')
    return plan


def selected(default):
    rule=os.environ.get('ZHIYONGLI_REVIEW_PLAN',default)
    if rule!=default:registered(rule)
    return rule


def active(directory):
    return (Path(directory)/SNAPSHOT).exists()


def frozen(directory):
    value=json.loads((Path(directory)/SNAPSHOT).read_text())
    if set(value)!={'rule_id','sha256','plan'}:raise ValueError('方案快照结构不符')
    validate(value['plan'],ready=True)
    if identity(value['plan'])!=value['rule_id'] or digest(value['plan'])!=value['sha256']:
        raise ValueError('方案快照身份或摘要不符')
    return value['plan']


def bind(directory,rule):
    from ..rebuild.inventory import save
    directory=Path(directory);plan=registered(rule)
    value=dict(rule_id=rule,sha256=digest(plan),plan=plan)
    if active(directory):
        if frozen(directory)!=plan:raise ValueError('冻结方案与登记版本不一致，不能更换检查点规则')
    elif any((directory/name).exists() for name in ['run-state.json','quality-rule.json','task-agent-staged.json','production-state.json']):
        raise ValueError('既有作业不能改绑方案')
    else:save(directory/SNAPSHOT,value)
    return plan


def rubric(plan):
    return dict(rule_id=identity(plan),sha256=digest(plan),name=plan['name'],version=plan['version'],
        weights={d['code']:d['weight'] for d in plan['dimensions']},
        items=[dict(item_code=i['code'],dimension_code=i['dimension'],name=i['name'],criterion=i['criterion']) for i in plan['items']],
        quality_facets={f['code']:dict(item_code=f['item'],name=f['name'],criterion=f['criterion'],anchors=f['anchors']) for f in plan['facets']},
        plan=plan)
