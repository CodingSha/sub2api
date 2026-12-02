"""动态维度方案合同；数据、调度与资源不属于作者可覆盖的字段。"""
from fractions import Fraction
import hashlib
import json
from pathlib import Path
import re

FORMAT = 'zhiyongli-review-plan-v1'
ALGORITHM = 'hierarchical-v1'
ROOT_FIELDS = {'format_version','id','version','name','purpose','status','dimensions','items',
               'facets','levels','scoring','review','report','provenance','decisions'}


def digest(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()


def number(value):
    if not isinstance(value,str) or not re.fullmatch(r'\d{1,20}(?:/\d{1,20}|\.\d{1,12})?',value):
        raise ValueError('计分数字须为有界非负数字符串')
    try:return Fraction(value)
    except ZeroDivisionError as error:raise ValueError("计分数字分母不能为0") from error


def fields(value,required):
    if not isinstance(value,dict) or set(value)!=set(required):
        raise ValueError('字段不符：'+','.join(sorted(set(required))))


def text(value):
    if not isinstance(value,str) or not value.strip() or len(value)>16000:
        raise ValueError('说明必须是非空且有界的文本')


def rows(value,key):
    if not isinstance(value,list) or not 1<=len(value)<=128:raise ValueError('规则列表为空或过长')
    result={}
    for row in value:
        code=row[key]
        if not isinstance(code,str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_-]{0,39}',code) or code in result:
            raise ValueError('规则编号无效或重复')
        result[code]=row
    return result


def weights(children):
    values=[number(row['weight']) for row in children]
    if not values or any(v<=0 for v in values) or sum(values)!=1:
        raise ValueError('同级权重须为正数且合计1')


def hierarchy(plan):
    dimensions=rows(plan['dimensions'],'code');items=rows(plan['items'],'code');facets=rows(plan['facets'],'code')
    for dimension in dimensions.values():
        fields(dimension,('code','name','description','weight'));text(dimension['name']);text(dimension['description'])
        weights([row for row in items.values() if row['dimension']==dimension['code']])
    weights(dimensions.values())
    for item in items.values():
        fields(item,('code','dimension','name','criterion','weight'))
        if item['dimension'] not in dimensions:raise ValueError('子项维度未声明')
        text(item['name']);text(item['criterion'])
        weights([row for row in facets.values() if row['item']==item['code']])
    for facet in facets.values():
        fields(facet,('code','item','name','criterion','weight','anchors'))
        if facet['item'] not in items:raise ValueError('判据子项未声明')
        text(facet['name']);text(facet['criterion'])
    return dimensions,items,facets


def levels(plan,facets):
    if not isinstance(plan['levels'],list) or not 2<=len(plan['levels'])<=12:raise ValueError('须声明2至12个表现等级')
    ids=set();previous=Fraction(-1)
    for level in plan['levels']:
        fields(level,('id','name','score'))
        if type(level['id']) is not int or not 0<=level['id']<=20 or level['id'] in ids:raise ValueError('等级编号无效')
        score=number(level['score'])
        if not previous<score<=100:raise ValueError('等级分值须递增且不超过100')
        previous=score;ids.add(level['id']);text(level['name'])
    for facet in facets.values():
        if set(facet['anchors'])!={str(i) for i in ids}:raise ValueError('每个判据须覆盖全部等级锚点')
        for anchor in facet['anchors'].values():text(anchor)
    return ids


def scoring(plan,ids):
    value=plan['scoring']
    fields(value,('algorithm','task_aggregation','facet_aggregation','dimension_aggregation',
                  'missing_dimensions','minimum_coverage','critical_levels','weekly','monthly','ratings'))
    if value['algorithm']!=ALGORITHM:raise ValueError('算法未登记，需提供适配实现及验证后才能执行')
    if value['task_aggregation'] not in {'mean','median','minimum'}:raise ValueError('任务汇总方法不支持')
    for key in ('facet_aggregation','dimension_aggregation'):
        if value[key] not in {'weighted_mean','minimum'}:raise ValueError('层级汇总方法不支持')
    if value['missing_dimensions'] not in {'require_all','covered_weight'}:raise ValueError('缺证政策未登记')
    if not 0<number(value['minimum_coverage'])<=1:raise ValueError('覆盖门槛须在0至1之间')
    if not isinstance(value['critical_levels'],list) or any(type(i) is not int or i not in ids for i in value['critical_levels']):
        raise ValueError('必要缺口等级未声明')
    if value['weekly']!='period_evidence' or value['monthly']!='period_evidence':
        raise ValueError('v1周/月按本期证据汇总，其他周期算法须先登记')
    previous=Fraction(101)
    if not isinstance(value['ratings'],list) or not 1<=len(value['ratings'])<=20:raise ValueError('评级区间为空或过多')
    for band in value['ratings']:
        fields(band,('min','label'));text(band['label']);minimum=number(band['min'])
        if not minimum<previous or minimum>100:raise ValueError('评级起点须递减')
        previous=minimum
    if previous!=0:raise ValueError('评级须覆盖0分')


def validate(plan,*,ready=False):
    fields(plan,ROOT_FIELDS)
    if plan['format_version']!=FORMAT:raise ValueError('方案合同版本不支持')
    if not re.fullmatch(r'[a-z][a-z0-9-]{0,47}',plan['id']):raise ValueError('方案ID无效')
    if not isinstance(plan['version'],str) or len(plan['version'])>48 or not re.fullmatch(r'\d+\.\d+\.\d+(?:-[a-z0-9.-]+)?',plan['version']):raise ValueError('方案版本无效')
    for key in ('name','purpose'):text(plan[key])
    if plan['status'] not in {'draft','ready'}:raise ValueError('方案状态无效')
    _,_,facets=hierarchy(plan);ids=levels(plan,facets);scoring(plan,ids)
    fields(plan['review'],('instructions','evidence_requirements','max_tasks_per_item'))
    text(plan['review']['instructions'])
    if not isinstance(plan['review']['evidence_requirements'],list) or not plan['review']['evidence_requirements']:
        raise ValueError('缺少证据要求')
    for rule in plan['review']['evidence_requirements']:text(rule)
    if type(plan['review']['max_tasks_per_item']) is not int or not 1<=plan['review']['max_tasks_per_item']<=4:
        raise ValueError('每子项代表任务上限为1至4')
    fields(plan['report'],('summary_instructions','evidence_instructions'))
    for instruction in plan['report'].values():text(instruction)
    provenance(plan['provenance'])
    if not isinstance(plan['decisions'],list):raise ValueError('待确认清单格式不符')
    pending=[]
    for decision in plan['decisions']:
        fields(decision,('id','question','proposal','status'))
        for key in ('id','question','proposal'):text(decision[key])
        if decision['status'] not in {'pending','confirmed'}:raise ValueError('作者决策状态无效')
        if decision['status']=='pending':pending.append(decision['id'])
    if (ready or plan['status']=='ready') and (plan['status']!='ready' or pending):
        raise ValueError('方案尚有作者待确认事项，不能登记为正式可执行版本')
    minimum_requests=len(plan['items'])+(len(json.dumps(plan,ensure_ascii=False,indent=2))+4999)//5000+5
    if (ready or plan['status']=='ready') and minimum_requests>100:
        raise ValueError('方案仅保存分项与读取规则的最低请求量已超过现有100次预算，须简化或先登记执行策略')
    return dict(valid=True,ready=plan['status']=='ready' and not pending,sha256=digest(plan),pending=pending)


def provenance(sources):
    if not isinstance(sources,list) or not sources:raise ValueError('必须保留设计来源')
    for source in sources:
        fields(source,('path','sha256','section'));text(source['section'])
        path=Path(source['path'])
        if path.is_absolute() or '..' in path.parts or '\\' in source['path']:raise ValueError('设计来源须使用包内相对定位')
        if not re.fullmatch(r'[0-9a-f]{64}',source['sha256']):raise ValueError('来源摘要无效')


def load(path,*,ready=False):
    path=Path(path)
    if path.is_dir():path=path/'plan.json'
    if path.stat().st_size>2*1024*1024:raise ValueError('方案超过2MiB上限')
    value=json.loads(path.read_text());validate(value,ready=ready)
    return value


def identity(plan):
    return 'plan:'+plan['id']+'@'+plan['version']
