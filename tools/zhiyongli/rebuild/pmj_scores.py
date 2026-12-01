"""P/M/J质量判据校准：模型判断观察，程序按任务和子项计算。"""
from copy import deepcopy
from fractions import Fraction

from .quality_scores import LEVEL_NAMES, LEVEL_SCORES, total as quality_total
from .scores import display, pack

VERSION = 'pmj-quality-checks-20261130.1'

# 只保留当前正式报告中的六个子项；不在本轮悄悄增加P3/M3/J3。
FACETS = {
    'P1': dict(item_code='P', name='目标与边界', criterion='目标、阶段、约束和可接受结果是否明确、准确、相称', anchors=[
        '本人明知目标或边界冲突仍继续，造成已证关键影响',
        '缺少本人可知且必要的目标、阶段或边界，已造成可归责的返工或无效结果',
        '目标、阶段或结果基本可定位，能够推进当前任务',
        '目标、阶段、约束和可接受结果充分相称，当前要求可直接执行和核对',
        '相较常规表达，目标与边界的突出澄清实际消除了关键歧义、错误路径或返工，改善及影响有原文证明；具体和完整本身不够',
    ]),
    'P2': dict(item_code='P', name='信息适配', criterion='提供或选用的信息、来源和材料是否适合任务，内容与适用范围是否有据', anchors=[
        '本人明知信息不适用仍使用，造成已证关键影响',
        '缺少必要材料或提供明显不适配信息，已造成可归责的实际影响',
        '提供或选用的信息与当前任务相关，足以支持基本推进',
        '信息、来源和材料与任务及范围准确对应，适用性能够核对，足以支撑当前阶段',
        '相较常规材料准备，特定信息或来源实际发现并解决关键适配问题，改变了结果或避免了关键错误，改善及影响有原文证明；提供文件或链接本身不够',
    ]),
    'M1': dict(item_code='M', name='方法与分工', criterion='方法、委托、职责和交接是否贴合实际条件', anchors=[
        '本人明知方法或分工冲突仍继续，造成已证关键影响',
        '缺少必要方法、职责或交接，已造成可归责的推进阻断或返工',
        '方法、委托或分工基本合理，能够推进当前任务',
        '方法、职责、交接和交付范围与条件相称，并在当前阶段实际执行',
        '相较常规协作安排，特定方法或分工实际消除了关键瓶颈、错误传播或交接成本，改善及影响有原文证明；方法写得详细不够',
    ]),
    'M2': dict(item_code='M', name='推进与反馈控制', criterion='前提、依赖、阶段衔接及反馈后的调整是否相称有效', anchors=[
        '本人明知路径失效仍继续，造成已证关键影响',
        '未处理本人可知的关键反馈、依赖或失效路径，已造成实际影响',
        '能够根据基本反馈推进任务并完成必要调整',
        '依据具体反馈及时调整路径、控制依赖和阶段衔接，当前推进有效且可追溯',
        '相较常规跟进，特定干预实际识别并消除了关键失效、阻塞或无效投入，结果影响有原文证明；纠正次数多不够',
    ]),
    'J1': dict(item_code='J', name='判断与结果处置', criterion='比较、取舍、采用或修正是否有实际依据，事实与假设是否分清', anchors=[
        '本人明知判断无依据仍采用，造成已证关键影响',
        '事实、假设或取舍混淆，已造成可归责的实际影响且未处理',
        '对当前问题作出有依据的基本判断或结果处置',
        '比较、取舍、采用或修正有具体依据，事实与假设分清，处置范围相称',
        '相较常规判断，特定取舍实际解决决定性不确定性、避免关键错误或改变结果，改善及影响有原文证明；表达清楚或接受建议本身不够',
    ]),
    'J2': dict(item_code='J', name='核验行为与设计', criterion='检查行动或设计是否针对关键要求、疑点，是否具有判别力', anchors=[
        '本人明知关键要求未核验仍继续，造成已证关键影响',
        '遗漏本人可知的必要核验，已造成可归责的实际影响',
        '有与当前任务相关的基本核验行动或设计',
        '核验针对具体关键主张或疑点，能够追索原始依据并产生判别性结果',
        '相较常规检查，特定核验实际揭示隐藏故障、错误前提或关键不一致，并改变处置或结果，改善及影响有原文证明；检查多或独立复核本身不够',
    ]),
}


def rubric():
    facets = deepcopy(FACETS)
    names = dict(LEVEL_NAMES)
    names.update({3: '充分相称有效', 4: '突出改善有据'})
    return dict(version=VERSION, facets=facets, level_names=names, level_scores=dict(LEVEL_SCORES))


def aggregate(observations):
    seen = set()
    for row in observations:
        key = (row['task_id'], row['facet_code'])
        if key in seen or row['facet_code'] not in FACETS:
            raise ValueError('任务判据重复或未知')
        seen.add(key)
        state = row['state']
        if state not in {'scored', 'unobservable', 'not_applicable'}:
            raise ValueError('判据状态无效')
        if state == 'scored' and (type(row['level']) is not int or row['level'] not in LEVEL_SCORES):
            raise ValueError('表现等级须为0至4整数')
        if state != 'scored' and row['level'] is not None:
            raise ValueError('缺证或不适用不能补分')

    item_values = {}
    item_details = []
    for code, definition in FACETS.items():
        rows = [row for row in observations if row['facet_code'] == code]
        scores = [Fraction(LEVEL_SCORES[row['level']]) for row in rows if row['state'] == 'scored']
        critical = any(row['level'] == 0 for row in rows if row['state'] == 'scored')
        value = min(scores) if critical else (sum(scores, Fraction()) / len(scores) if scores else None)
        item_code = definition['item_code']
        if value is not None:
            item_values.setdefault(item_code, []).append(value)
        item_details.append(dict(
            code=code, name=definition['name'], criterion=definition['criterion'],
            **pack(value), observed_tasks=len(scores), eligible_tasks=len(rows),
            unobservable_tasks=sum(row['state'] == 'unobservable' for row in rows),
            not_applicable_tasks=sum(row['state'] == 'not_applicable' for row in rows),
            minimum=display(min(scores)) if scores else None,
            maximum=display(max(scores)) if scores else None,
        ))

    items = []
    for item_code in ('P', 'M', 'J'):
        values = item_values.get(item_code, [])
        details = [row for row in item_details if FACETS[row['code']]['item_code'] == item_code]
        critical = any(
            any(row['state'] == 'scored' and row['level'] == 0 for row in observations if row['facet_code'] == detail['code'])
            for detail in details
        )
        # 沿用已有四维资格：缺证子项不补零，整维无可评子项才不出维度分。
        value = min(values) if critical else (sum(values, Fraction()) / len(values) if values else None)
        items.append(dict(item_code=item_code, **pack(value), necessary_gap=critical,
                          scored_items=len(values), facets=details))
    return dict(items=items)


def total(dimensions, *, is_month=False, version=VERSION):
    return quality_total(dimensions, is_month=is_month, version=version)
