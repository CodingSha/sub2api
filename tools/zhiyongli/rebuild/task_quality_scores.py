"""全四维逐任务判据计分，所有中间值使用精确分数。"""
from fractions import Fraction

from .quality_rule import ITEM_CODES, LEVEL_SCORES, VERSION, rubric
from .quality_scores import total
from .scores import display, pack


def aggregate(items, *, source_complete=True, is_month=False):
    if len(items) != 8 or {row['item_code'] for row in items} != set(ITEM_CODES):
        raise ValueError('八个子项必须完整且唯一')
    definitions = rubric()['quality_facets']
    output = []
    for item in items:
        code = item['item_code']
        observations = item['quality_score']['observations']
        seen = set()
        facets = []
        for row in observations:
            identity = row['task_id'], row['facet_code']
            if identity in seen or row['facet_code'] not in definitions or definitions[row['facet_code']]['item_code'] != code:
                raise ValueError('任务判据重复或不属于本子项')
            seen.add(identity)
            if row['state'] not in {'scored', 'unobservable', 'not_applicable'}:
                raise ValueError('任务判据状态无效')
            if row['state'] == 'scored':
                if type(row['level']) is not int or row['level'] not in LEVEL_SCORES:
                    raise ValueError('等级必须为0至4整数')
            elif row['level'] is not None:
                raise ValueError('缺证或不适用不能补等级')
        for key, definition in definitions.items():
            if definition['item_code'] != code:
                continue
            rows = [row for row in observations if row['facet_code'] == key]
            scored = [row for row in rows if row['state'] == 'scored']
            values = [Fraction(LEVEL_SCORES[row['level']]) for row in scored]
            gap = any(row['level'] <= 1 for row in scored)
            value = min(values) if gap else sum(values, Fraction()) / len(values) if values else None
            facets.append(dict(code=key, name=definition['name'], criterion=definition['criterion'], **pack(value),
                               observed_tasks=len(scored), eligible_tasks=len(rows),
                               unobservable_tasks=sum(row['state'] == 'unobservable' for row in rows),
                               not_applicable_tasks=sum(row['state'] == 'not_applicable' for row in rows),
                               minimum=display(min(values)) if values else None, maximum=display(max(values)) if values else None,
                               necessary_gap=gap))
        values = [Fraction(row['exact']) for row in facets if row['exact'] is not None]
        gap = any(row['necessary_gap'] for row in facets)
        value = min(values) if gap else sum(values, Fraction()) / len(values) if values else None
        output.append(dict(item_code=code, **pack(value), necessary_gap=gap, facets=facets))
    dimensions = []
    for code in 'PMJE':
        children = [row for row in output if row['item_code'].startswith(code) and row['exact'] is not None]
        values = [Fraction(row['exact']) for row in children]
        gap = any(row['necessary_gap'] for row in children)
        value = min(values) if gap else sum(values, Fraction()) / len(values) if values else None
        dimensions.append(dict(code=code, **pack(value), scored_items=len(values), necessary_gap=gap))
    calculation = total(dimensions, is_month=is_month, version=VERSION)
    if not source_complete or any(row.get('blocking') for row in items):
        calculation.update(status='data_pending', exact=None, score=None, rating=None)
    return dict(items=output, calculation=calculation)
