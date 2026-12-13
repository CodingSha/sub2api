"""单独解释覆盖与案例敏感性；不修改现有评分，不生成统计置信度。"""
from copy import deepcopy
from fractions import Fraction

from .quality_rule import LEVEL_SCORES
from .task_quality_scores import aggregate


def analyze(items, *, source_complete=True):
    base = aggregate(items, source_complete=source_complete)
    facets = [dict(item_code=item['item_code'], **facet) for item in base['items'] for facet in item['facets']]
    tasks = sorted({row['task_id'] for item in items for row in item['quality_score']['observations']})
    removed = []
    for task in tasks:
        copy = deepcopy(items)
        for item in copy:
            item['quality_score']['observations'] = [row for row in item['quality_score']['observations'] if row['task_id'] != task]
        calculation = aggregate(copy, source_complete=source_complete)['calculation']
        removed.append(dict(task_id=task, calculation=calculation))
    adjacent = []; experiments = 0
    for item in items:
        for index, row in enumerate(item['quality_score']['observations']):
            if row['state'] != 'scored':
                continue
            for level in (row['level']-1, row['level']+1):
                if level not in LEVEL_SCORES:
                    continue
                experiments += 1
                copy = deepcopy(items)
                target = next(value for value in copy if value['item_code'] == item['item_code'])
                target['quality_score']['observations'][index]['level'] = level
                calculation = aggregate(copy, source_complete=source_complete)['calculation']
                adjacent.append(dict(task_id=row['task_id'], facet_code=row['facet_code'],
                                     original_level=row['level'], hypothetical_level=level, exact=calculation['exact']))
    exact = base['calculation']['exact']
    deviations = [abs(Fraction(row['exact'])-Fraction(exact)) for row in adjacent if exact is not None and row['exact'] is not None]
    ordinary = [abs(Fraction(row['exact'])-Fraction(exact)) for row in adjacent if exact is not None and row['exact'] is not None
                and row['original_level'] >= 2 and row['hypothetical_level'] >= 2]
    responsibility_boundary = [abs(Fraction(row['exact'])-Fraction(exact)) for row in adjacent if exact is not None and row['exact'] is not None
                               and (row['original_level'] <= 1) != (row['hypothetical_level'] <= 1)]
    return dict(version='zhiyongli-assessment-support-20261206.2', calculation=base['calculation'],
                facets=facets, missing_facets=[row['code'] for row in facets if row['exact'] is None],
                missing_items=[row['item_code'] for row in base['items'] if row['exact'] is None],
                single_task_facets=[row['code'] for row in facets if row['observed_tasks'] == 1],
                leave_one_task_out=removed,
                adjacent_level_sensitivity=dict(experiments=experiments, evaluated_calculations=len(adjacent),
                    maximum_absolute_total_change=str(max(deviations)) if deviations else None,
                    ordinary_quality_maximum_change=str(max(ordinary)) if ordinary else None,
                    responsibility_boundary_maximum_change=str(max(responsibility_boundary)) if responsibility_boundary else None),
                conclusion_scope='本周期已观察到的AI使用表现；证据覆盖、跨场景稳定性与表现分分别解释',
                limitations=['敏感性是假设扰动，不是更改真实等级或估计误判概率；0/1级还须另有归责证据，必要缺口规则的假设影响单列。',
                             '同任务、同会话或重复来源可能相关，不把观察条数当作独立样本，不计算无依据的置信区间。',
                             '无分保留缺失，不推导为低能力；本次不设最低任务数量或自动重分权重。'])
