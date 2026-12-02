"""方案声明层级的精确计分；同一任务判据只计一次，缺证不补分。"""
from decimal import Decimal, ROUND_HALF_UP, localcontext
from fractions import Fraction
from statistics import median
from .contract import validate,number,identity


def packed(value):
    if value is None:return dict(exact=None,score=None)
    with localcontext() as context:
        context.prec=70
        score=str((Decimal(value.numerator)/Decimal(value.denominator)).quantize(Decimal('0.1'),rounding=ROUND_HALF_UP))
    return dict(exact=str(value),score=score)


def reduce(values,method,*,gap=False):
    if not values:return None
    if gap or method=='minimum':return min(value for value,_ in values)
    if method=='median':return median([value for value,_ in values])
    if method=='mean':return sum(value for value,_ in values)/len(values)
    denominator=sum(weight for _,weight in values)
    return sum(value*weight for value,weight in values)/denominator


def observations(plan,judgments):
    facets={f['code']:f for f in plan['facets']};levels={l['id']:number(l['score']) for l in plan['levels']}
    seen=set();grouped={code:[] for code in facets}
    for row in judgments:
        key=row['task_id'],row['facet_code']
        if not isinstance(key[0],str) or not key[0] or key in seen or key[1] not in facets:raise ValueError('任务判据未知或重复')
        seen.add(key)
        if row['state'] not in {'scored','unobservable','not_applicable'}:raise ValueError('判断状态无效')
        if row['state']=='scored':
            if type(row['level']) is not int or row['level'] not in levels:raise ValueError('表现等级未登记')
        elif row['level'] is not None:raise ValueError('缺证或不适用不能补分')
        grouped[key[1]].append(row)
    return grouped,levels


def calculate(plan,judgments,*,source_complete=True,is_month=False):
    validate(plan);policy=plan['scoring'];grouped,levels=observations(plan,judgments)
    facets=[]
    for definition in plan['facets']:
        rows=grouped[definition['code']];scored=[r for r in rows if r['state']=='scored']
        gap=any(r['level'] in policy['critical_levels'] for r in scored)
        value=reduce([(levels[r['level']],Fraction(1)) for r in scored],policy['task_aggregation'],gap=gap)
        facets.append(dict(code=definition['code'],item=definition['item'],**packed(value),necessary_gap=gap,
                           observed_tasks=len(scored),eligible_tasks=len(rows),
                           unobservable_tasks=sum(r['state']=='unobservable' for r in rows),
                           not_applicable_tasks=sum(r['state']=='not_applicable' for r in rows)))
    items=layer(plan['items'],facets,'item','facet_aggregation',policy,plan['facets'])
    dimensions=layer(plan['dimensions'],items,'dimension','dimension_aggregation',policy,plan['items'])
    covered=[(Fraction(d['exact']),number(definition['weight'])) for definition,d in zip(plan['dimensions'],dimensions) if d['exact'] is not None]
    coverage=sum(weight for _,weight in covered)
    eligible=len(covered)==len(dimensions) if policy['missing_dimensions']=='require_all' else coverage>=number(policy['minimum_coverage'])
    score=reduce(covered,'weighted_mean') if eligible and source_complete else None
    rating=next((band['label'] for band in policy['ratings'] if score is not None and score>=number(band['min'])),None) if is_month else None
    status='data_pending' if not source_complete else 'scored' if score is not None else 'observation_only'
    return dict(facets=facets,items=items,calculation=dict(version=identity(plan),status=status,**packed(score),
                rating=rating,dimensions=dimensions,covered_weight=str(coverage),
                missing_dimensions=[d['code'] for d in dimensions if d['exact'] is None]))


def layer(definitions,children,parent_key,method_key,policy,child_definitions):
    result=[];weights={r['code']:number(r['weight']) for r in child_definitions}
    for definition in definitions:
        selected=[row for row in children if row.get(parent_key)==definition['code'] and row['exact'] is not None]
        gap=any(row['necessary_gap'] for row in selected)
        value=reduce([(Fraction(row['exact']),weights[row['code']]) for row in selected],policy[method_key],gap=gap)
        row=dict(code=definition['code'],**packed(value),necessary_gap=gap)
        if 'dimension' in definition:row['dimension']=definition['dimension']
        else:row['scored_items']=len(selected)
        result.append(row)
    return result
