"""新周期算分：分项综合判断由模型给出，缺维不补零，程序使用精确分数。"""
from datetime import date,timedelta
from fractions import Fraction


VERSION='pmje-complete-dimensions-20261127.1'
WEIGHTS={'P':Fraction(20,100),'M':Fraction(35,100),'J':Fraction(30,100),'E':Fraction(15,100)}
BANDS={0,20,40,60,70,80,90,100}
STATES={'scored','no_opportunity','unobservable','unattributed','needs_review','data_pending','linked'}


def display(value):
    if value is None:return None
    value=Fraction(value)
    # 分数非负，整数运算完成十进制四舍五入，不经二进制float。
    tenths=(value.numerator*20+value.denominator)//(2*value.denominator)
    return str(tenths//10)+'.'+str(tenths%10)


def rating(value):
    if value is None:return None
    value=Fraction(value)
    if not 0<=value<=100:raise ValueError('总分超出合法范围')
    return 'L'+str(1+sum(value>=threshold for threshold in (60,70,80,90)))


def pack(value):
    return dict(exact=str(value) if value is not None else None,score=display(value))


def weekly(items,*,source_complete,critical_pending=False,expected_items=None):
    """不平均任务分；这里接收每个子项在全期的一次判断。"""
    if type(source_complete) is not bool or type(critical_pending) is not bool:raise ValueError('来源状态缺少明确布尔值')
    if not isinstance(items,list):raise ValueError('分项结果须为数组')
    codes=set();numeric={key:[] for key in WEIGHTS};gaps={key:[] for key in WEIGHTS}
    for item in items:
        code=item['item_code']
        if not isinstance(code,str) or len(code)<2 or code[0] not in WEIGHTS or code in codes:
            raise ValueError('分项编号无效或重复')
        codes.add(code)
        state=item['state']
        if state not in STATES:raise ValueError('分项状态未登记')
        if type(item['necessary_gap']) is not bool:raise ValueError('必要缺口标记无效')
        if state!='scored':
            if item.get('score') is not None or item['necessary_gap']:raise ValueError('未评项不能含分数或已证缺口')
            critical_pending |= item.get('blocking',False)
            continue
        score=item['score']
        if type(score) is not int or score not in BANDS:raise ValueError('周分项不是固定档位')
        if item['necessary_gap'] != (score<=40):raise ValueError('低档与未处理必要缺口状态不一致')
        numeric[code[0]].append(Fraction(score))
        if item['necessary_gap']:gaps[code[0]].append(Fraction(score))
    if expected_items is not None and codes!=set(expected_items):raise ValueError('周期分项缺失或混用规则')
    dimensions={key:min(gaps[key]) if gaps[key] else sum(numeric[key],Fraction())/len(numeric[key])
                if numeric[key] else None for key in WEIGHTS}
    status='data_pending' if not source_complete or critical_pending else 'scored' if all(v is not None for v in dimensions.values()) else 'observation_only'
    total=sum((dimensions[key]*weight for key,weight in WEIGHTS.items()),Fraction()) if status=='scored' else None
    return dict(version=VERSION,status=status,**pack(total),rating=None,
                dimensions=[dict(code=key,**pack(value),scored_items=len(numeric[key]),necessary_gap=bool(gaps[key]))
                            for key,value in dimensions.items()])


def monthly_assessment(items,month_start,month_end,*,source_complete,critical_pending=False,expected_items=None):
    """整月事实的一次综合判断；不平均周总分，不依赖三个完整周总分。"""
    start,end=date.fromisoformat(month_start),date.fromisoformat(month_end)
    if start.day!=1 or end!=(start.replace(day=28)+timedelta(days=4)).replace(day=1):
        raise ValueError('整月综合须使用完整自然月范围')
    result=weekly(items,source_complete=source_complete,critical_pending=critical_pending,expected_items=expected_items)
    result.update(version='pmje-month-whole-evidence-20261129.1',
                  rating=rating(result['exact']) if result['status']=='scored' else None,
                  qualification=dict(policy='four_dimensions_observed',formal_week_gate=False,
                      missing_dimensions=[row['code'] for row in result['dimensions'] if row['exact'] is None]))
    return result


def monthly(periods,month_start,month_end,*,formal_week_ids,gap_dispositions,critical_pending=False,expected_items=None):
    """候选月度周期约定：片段独立核对，资格仍需至少3个正式完整周，不平均周总分。"""
    start,end=date.fromisoformat(month_start),date.fromisoformat(month_end)
    if start.day!=1 or end.day!=1 or end!=(start.replace(day=28)+timedelta(days=4)).replace(day=1):
        raise ValueError('月范围必须为完整自然月')
    if type(critical_pending) is not bool:raise ValueError('月度待核状态须为布尔值')
    cursor=start;values={};gaps={key:[] for key in WEIGHTS};coverage=[];week_keys=set()
    source_complete=True;codes=set(expected_items or [])
    seen_gap_keys=set()
    for period in periods:
        a,b=date.fromisoformat(period['start']),date.fromisoformat(period['end'])
        boundary=min(end,a+timedelta(days=7-a.weekday()))
        if a!=cursor or b!=boundary:raise ValueError('月度期间须为连续自然周与月份的交集')
        cursor=b;days=(b-a).days
        week_keys.add((a-timedelta(days=a.weekday())).isoformat())
        if type(period['source_complete']) is not bool:raise ValueError('期间来源状态须明确')
        source_complete &= period['source_complete']
        observed=set()
        for item in period['items']:
            code=item['item_code']
            if not isinstance(code,str) or len(code)<2 or code in observed or code[0] not in WEIGHTS:raise ValueError('月度分项无效或重复')
            observed.add(code);codes.add(code)
            if item['state'] not in STATES:raise ValueError('月度分项状态未登记')
            if item['state']!='scored':
                if item.get('score') is not None or item['necessary_gap']:raise ValueError('月内未评项不能补分')
                critical_pending |= item.get('blocking',False)
                continue
            score=item['score']
            if type(score) is not int or score not in BANDS or type(item['necessary_gap']) is not bool:
                raise ValueError('月内片段须采用相同档位和明确缺口状态')
            if item['necessary_gap'] != (score<=40):raise ValueError('月内低档缺口标记不符')
            values.setdefault(code,[]).append((Fraction(score),days,a.isoformat(),b.isoformat()))
            if item['necessary_gap']:
                key=a.isoformat()+':'+code;seen_gap_keys.add(key)
                disposition=gap_dispositions.get(key)
                if not disposition or disposition.get('status') not in {'unresolved','recovered'} or not disposition.get('evidence_checked'):
                    critical_pending=True
                elif disposition['status']=='unresolved':gaps[code[0]].append(Fraction(score))
                else:
                    recovered=date.fromisoformat(disposition['recovered_on'])
                    if not a<=recovered<end:raise ValueError('恢复不能倒填或使用月外行为')
        if expected_items is not None and observed!=set(expected_items):raise ValueError('月内期间分项缺失或混版')
        coverage.append(dict(start=a.isoformat(),end=b.isoformat(),days=days,source_complete=period['source_complete']))
    if cursor!=end:raise ValueError('月度来源未覆盖完整范围')
    if set(gap_dispositions)-seen_gap_keys:raise ValueError('缺口处置引用了不存在的月内缺口')
    dimensions={};output_items=[]
    for code in sorted(codes):
        parts=values.get(code,[])
        value=sum((score*days for score,days,_,_ in parts),Fraction())/sum(p[1] for p in parts) if parts else None
        output_items.append(dict(item_code=code,**pack(value),covered_days=sum(p[1] for p in parts),
                                 components=[dict(start=a,end=b,days=days,exact=str(score)) for score,days,a,b in parts]))
    for key in WEIGHTS:
        numbers=[Fraction(item['exact']) for item in output_items if item['item_code'].startswith(key) and item['exact'] is not None]
        dimensions[key]=min(gaps[key]) if gaps[key] else sum(numbers,Fraction())/len(numbers) if numbers else None
    valid_weeks=set(formal_week_ids)
    if len(valid_weeks)!=len(formal_week_ids) or any(key not in week_keys or date.fromisoformat(key).weekday()!=0 for key in valid_weeks):
        raise ValueError('正式周ID须唯一且与本月期间对应；不能凭任意标识凑资格')
    status='data_pending' if not source_complete or critical_pending else 'scored' if len(valid_weeks)>=3 and all(v is not None for v in dimensions.values()) else 'observation_only'
    total=sum((dimensions[key]*weight for key,weight in WEIGHTS.items()),Fraction()) if status=='scored' else None
    return dict(version=VERSION+'-month-fragments-candidate',status=status,**pack(total),rating=rating(total),
                formal_weeks=len(valid_weeks),coverage=coverage,items=output_items,
                dimensions=[dict(code=key,**pack(value),necessary_gap=bool(gaps[key])) for key,value in dimensions.items()])
