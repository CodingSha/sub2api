"""质量判据计分：模型判定表现，程序按任务、判据、分项逐级汇总。"""
from fractions import Fraction
from copy import deepcopy
from .scores import display,pack,rating

VERSION='pmje-quality-checks-20261130.1'
CALIBRATED_VERSION='pmje-quality-checks-20261130.2'
WEIGHTS={'P':Fraction(25,100),'M':Fraction(30,100),'J':Fraction(20,100),'E':Fraction(25,100)}
LEVEL_SCORES={0:0,1:40,2:70,3:85,4:100}
LEVEL_NAMES={0:'已证严重失效',1:'已证实质不足',2:'基本相称有效',3:'针对条件有效',4:'适用要求充分达成'}

# 等级按当前任务的适用要求判断，更多工具、复杂步骤及本人原创均不是升级条件。
FACETS={
 'E11':dict(item_code='E1',name='目标与能力匹配',criterion='实际采用的能力是否覆盖当前目标及关键要求',anchors=[
  '本人知情可控地持续使用明显冲突的能力，造成已证关键影响',
  '能力遗漏已知必需条件，造成可归责的实际返工或无效结果',
  '能力适合当前任务类型，并产生相关结果',
  '能力针对任务的关键要求准确匹配，例如所需数据来源、产物类型或处理方式',
  '全部适用关键要求均有对应能力及实际作用可核，无需的能力与步骤未被强加；简单任务也可达到']),
 'E12':dict(item_code='E1',name='使用方式与约束',criterion='调用、输入和使用范围是否适配已知条件，保持相称投入',anchors=[
  '本人知情可控地越过关键约束，造成已证严重影响',
  '输入或调用方式违反已知必需条件，实际影响任务且未妥处',
  '调用与输入能推进当前任务，范围基本相称',
  '调用实际利用必要上下文、参数或范围控制，减少已识别的误用或额外操作',
  '全部适用调用条件与范围控制均落实且结果可核，未引入无用操作；不要求额外比较、原创或手动点名']),
 'E13':dict(item_code='E1',name='当前阶段实际作用',criterion='能力在已观察的当前阶段是否真正承担所需工作',anchors=[
  '本人已知无效仍继续使用，造成可控且已证关键影响',
  '已证能力使用未完成必要作用且本人可控不足未处理',
  '已取得与任务相关的处理结果或完成当前阶段必要动作',
  '结果或已执行动作直接支撑当前阶段的关键要求，作用与原文能够对应',
  '当前可评阶段的全部适用要求均有实际效果可核，产物或反馈表明能力准确发挥作用；不要求后续阶段已经结束']),
 'E21':dict(item_code='E2',name='步骤与依赖承接',criterion='相互衔接的必要步骤能否由一次任务委托或有效约定组织推进',anchors=[
  '本人知情可控地安排错误依赖，造成已证关键影响',
  '已知必需步骤或交接遗漏，实际阻断推进且未妥处',
  '已执行相关多步操作，能够基本衔接推进',
  '步骤输出能作为后续输入，已执行的依赖与顺序适配任务',
  '全部适用阶段的交接、分支及收口均有清晰承接并实际运行；没有分支的简单流程无需额外增加分支']),
 'E22':dict(item_code='E2',name='重复交互的承接',criterion='流程是否实际承担原本需要反复说明、操作或跟踪的工作',anchors=[
  '本人知情可控地持续要求无效循环，造成已证关键影响',
  '可归责的重复交代或重复执行产生实际浪费且未处理',
  '一次指令带动一组相关操作，基本减少逐步操作',
  '委托或有效流程实际承接必要步骤，用户不必逐步重述或人工转接',
  '适用的准备、执行、检查或跟踪均由流程承接，必要人类决定仍保留；按当前阶段判断，不要求没有必要的后台任务']),
 'E23':dict(item_code='E2',name='必要控制与反馈',criterion='自动推进时是否保留本任务真正需要的检查、边界和反馈',anchors=[
  '本人知情可控地移除关键控制，造成已证严重影响',
  '已知必要控制缺失并造成实际影响，且可归责问题未处理',
  '基本边界与状态有依据，未把安排或发起说成完成',
  '关键检查、范围保护或反馈进入实际流程，结果有记录',
  '全部适用关键控制已经落实，检查结果或异常有相称处理并可追溯；无需为得分制造失败或追加不必要审批']),
}


def scoring_rubric(version):
    """保留旧刻度；新版本只校准良好完成与突出改善的边界。"""
    if version not in {VERSION,CALIBRATED_VERSION}:raise ValueError('质量规则版本未登记')
    facets=deepcopy(FACETS);names=dict(LEVEL_NAMES)
    if version==CALIBRATED_VERSION:
        names.update({3:'充分相称有效',4:'突出改善有据'})
        anchors={
            'E11':('能力覆盖当前适用关键要求，选择相称且作用可核；充分完成要求属于本级',
                   '能力选择相较常规适配做法带来突出的实际改善，已知原做法或任务基线、改善与影响均有依据；只选对工具或完整覆盖要求不够'),
            'E12':('必要输入、参数、范围及约束得到相称落实，当前阶段使用有效',
                   '特定调用方式或约束处理相较常规做法显著改善了准确性、可用性或避免的无效工作，改善已发生且可核；正常配置和遵守规范不单独成立'),
            'E13':('实际结果或已执行动作充分支撑当前阶段的关键要求，正常发挥作用',
                   '能力产生超出正常完成要求的突出实际收益，影响有原文可核，例如识别并解决足以改变结果的具体问题；正常返回、完成或零偏差本身不单独成立'),
            'E21':('当前适用步骤、依赖与交接相称衔接，能够有效推进',
                   '特定衔接或调整相较常规顺序消除了已证依赖阻塞、错误传播或关键交接成本，实际改善突出；步骤多、顺序正确或全流程完整不单独成立'),
            'E22':('流程有效承接当前所需的重复操作和人工转接，并保留必要人类决定',
                   '相较已有或有据的常规路径，流程实际消除了明确的重复操作或交接负担并保持效果，收益突出可核；一次指令带动多步或泛称省时不单独成立'),
            'E23':('本任务必要检查、边界和反馈得到相称落实，正常问题有适当处理',
                   '特定控制实际识别并消除了关键缺陷、误判或失效影响，较常规检查产生突出的可靠性改善；有独立校验、流程完整或检查通过本身不单独成立'),
        }
        for code,(good,excellent) in anchors.items():facets[code]['anchors'][3:]=[good,excellent]
    return dict(version=version,facets=facets,level_names=names,level_scores=dict(LEVEL_SCORES))


def aggregate(observations):
    """每个任务每个判据恰好一次；同任务多能力不增加权重。"""
    keys=set()
    for row in observations:
        key=(row['task_id'],row['facet_code'])
        if key in keys or row['facet_code'] not in FACETS:raise ValueError('任务判据重复或未知')
        keys.add(key)
        if row['state'] not in {'scored','unobservable','not_applicable'}:raise ValueError('判据状态无效')
        level=row['level']
        if row['state']=='scored':
            if type(level) is not int or level not in LEVEL_SCORES:raise ValueError('表现等级须为0至4整数')
        elif level is not None:raise ValueError('缺证或不适用不能补分')
    output=[]
    for item_code in ['E1','E2']:
        facets=[];values=[];blocked=False;critical=False
        for code,definition in FACETS.items():
            if definition['item_code']!=item_code:continue
            rows=[row for row in observations if row['facet_code']==code]
            scores=[Fraction(LEVEL_SCORES[row['level']]) for row in rows if row['state']=='scored']
            gap=any(row['state']=='scored' and row['level']==0 for row in rows)
            value=min(scores) if gap else sum(scores,Fraction())/len(scores) if scores else None
            applicable=any(row['state']!='not_applicable' for row in rows)
            if applicable and value is None:blocked=True
            if value is not None:values.append(value)
            critical |= gap
            facets.append(dict(code=code,name=definition['name'],criterion=definition['criterion'],**pack(value),
                observed_tasks=len(scores),eligible_tasks=len(rows),unobservable_tasks=sum(r['state']=='unobservable' for r in rows),
                not_applicable_tasks=sum(r['state']=='not_applicable' for r in rows),
                minimum=display(min(scores)) if scores else None,maximum=display(max(scores)) if scores else None))
        value=min(values) if critical else sum(values,Fraction())/len(values) if values and not blocked else None
        output.append(dict(item_code=item_code,state='scored' if value is not None else 'unobservable',**pack(value),
            necessary_gap=critical,facets=facets))
    values=[Fraction(item['exact']) for item in output if item['exact'] is not None]
    gaps=[Fraction(item['exact']) for item in output if item['necessary_gap']]
    dimension=min(gaps) if gaps else sum(values,Fraction())/len(values) if values else None
    return dict(items=output,dimension=dict(code='E',**pack(dimension),scored_items=len(values),necessary_gap=bool(gaps)))


def total(dimensions,*,is_month=False,version=VERSION):
    if {row['code'] for row in dimensions}!=set(WEIGHTS) or len(dimensions)!=4:raise ValueError('须有且仅有四个维度')
    values={row['code']:Fraction(row['exact']) if row['exact'] is not None else None for row in dimensions}
    if any(value is not None and not 0<=value<=100 for value in values.values()):raise ValueError('维度超出0至100')
    value=sum((values[key]*weight for key,weight in WEIGHTS.items()),Fraction()) if all(v is not None for v in values.values()) else None
    return dict(version=version,status='scored' if value is not None else 'observation_only',**pack(value),
        rating=rating(value) if is_month else None,dimensions=dimensions,weights={key:str(weight) for key,weight in WEIGHTS.items()})
