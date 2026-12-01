"""P/M/J最高等级校准：只读冻结报告证据，模型提交观察，程序生成新候选。"""
import copy
import json
import sys
from pathlib import Path

from .analysis import fields, text
from .efficiency import load
from .inventory import save
from .pmj_scores import FACETS, LEVEL_SCORES, VERSION, aggregate, rubric, total
from .privacy import publication_report
from .timeline import digest


def baseline(directory):
    binding = load(directory / 'quality-input.json')
    report = load(Path(binding['report']))
    if digest(report) != binding['sha256']:
        raise ValueError('已有报告已变化，不能混用证据')
    return report


def packet(directory):
    report = baseline(directory)
    task_by_id = {task['id']: task for task in report.get('tasks', [])}
    tasks = {}
    cases = {}
    sources = {}
    for item in report['items'][:6]:
        code = item['item_code']
        for index, assessment in enumerate(item.get('assessments', []), start=1):
            task_id = assessment['task_id']
            if task_id not in task_by_id:
                raise ValueError('质量主张引用了报告中不存在的任务')
            task = tasks.setdefault(task_id, dict(
                id=task_id, title=task_by_id[task_id].get('title', task_id),
                goal=task_by_id[task_id].get('goal', ''), outcome=task_by_id[task_id].get('outcome', ''),
                case_ids=[], items={facet: [] for facet in FACETS},
            ))
            case_id = f"{task_id}:{code}:{index}"
            refs = list(dict.fromkeys([*assessment.get('support', []), *assessment.get('counter', [])]))
            case = dict(id=case_id, task_id=task_id, facet_code=code, refs=refs,
                        counter_refs=list(assessment.get('counter', [])))
            cases[case_id] = case
            task['case_ids'].append(case_id)
            task['items'][code].append(case_id)
            for ref in refs:
                citation = report['citations'][ref]
                source = dict(
                    protocol_role=citation['protocol_role'], kind=citation['kind'],
                    text=citation['context']['text'], attribution=citation.get('attribution'),
                )
                source.update(
                    record_id=citation['record_id'],
                    body_sha256=citation['proof'].get('body_sha256'),
                    context_start=citation['context']['start'],
                )
                sources[ref] = source

    checks = [
        dict(task_id=task['id'], facet_code=facet, case_ids=task['items'][facet])
        for task in tasks.values() for facet in FACETS if task['items'][facet]
    ]
    boundaries = [
        '只判断已有任务和原文中的具体质量，不直接给分；旧分数、旧档位理由不进入本次判断。',
        '只把本人要求、提供材料、明确选择、反馈、判断和核验作为本人证据；AI计划、AI自报和工具自动活动不能替代本人行为。',
        '充分、准确、相称地完成当前要求属于等级3；等级4必须有常规基线、实际突出改善、区别和决定性原文。',
        '没有后续验收、任务数量少或资料覆盖有限不直接扣表现分；覆盖范围单独展示。',
        '正常具体、完整、及时、正确、独立核验、接受建议或多次纠正本身不自动构成等级4。',
        '同一任务的一项突出改善只主归一个判据；同一原句不得重复作为多个等级4依据。',
        '无法证明突出改善时按已证普通质量判断；缺证使用unobservable，不补低分。',
    ]
    return dict(tasks=list(tasks.values()), cases=list(cases.values()), checks=checks,
                sources=sources, rubric=dict(rubric(), boundaries=boundaries))


def _allowed_refs(case_ids, cases):
    return {ref for case_id in case_ids for ref in cases[case_id]['refs']}


def packet_was_sent(directory, value):
    """按实际请求正文核对输入，不能以程序读到材料代替模型收到材料。"""
    normalized = json.loads(json.dumps(value, ensure_ascii=False))
    for path in directory.glob('request-*.json'):
        payload = load(path)['payload']
        for message in payload.get('messages', []):
            if message.get('role') != 'user':
                continue
            content = message.get('content', [])
            chunks = [content] if isinstance(content, str) else [part.get('text', '') for part in content]
            for chunk in chunks:
                try:
                    if json.loads(chunk) == normalized:
                        return True
                except (ValueError, TypeError):
                    continue
    return False


def finish(directory, args, *, request_directory=None):
    if set(args) != {'observations'}:
        raise ValueError('只接收质量判据观察，不接收模型分数')
    report = baseline(directory)
    value = packet(directory)
    if not packet_was_sent(request_directory or directory, value):
        raise ValueError('判据与原文尚未进入实际模型输入')
    expected = {(row['task_id'], row['facet_code']): row for row in value['checks']}
    cases = {case['id']: case for case in value['cases']}
    tasks = {task['id']: task for task in value['tasks']}
    selected = {}
    rows = []
    gains = {}
    required = {'task_id', 'facet_code', 'state', 'level', 'reason', 'case_ids', 'refs',
                'evidence_state', 'evidence_note', 'limitations', 'responsibility', 'excellence'}
    for row in args['observations']:
        if set(row) != required:
            raise ValueError('观察字段须符合明确合同，禁止直接给分')
        key = (row['task_id'], row['facet_code'])
        if key not in expected or key in selected:
            raise ValueError('任务判据未知或重复')
        if not row['case_ids'] or set(row['case_ids']) - set(expected[key]['case_ids']):
            raise ValueError('引用案例不属于本任务判据')
        allowed = _allowed_refs(row['case_ids'], cases)
        if not isinstance(row['refs'], list) or len(row['refs']) > 8 or set(row['refs']) - allowed:
            raise ValueError('每项最多8条引用，且须属于本任务已读原文')
        if row['state'] != 'unobservable' and not row['refs']:
            raise ValueError('评分或不适用判断均须有依据')
        if row['evidence_state'] not in {'sufficient', 'partial', 'insufficient'}:
            raise ValueError('证据状态未登记')
        if row['state'] == 'scored' and row['evidence_state'] == 'insufficient':
            raise ValueError('证据不足不能补等级')
        if row['state'] == 'scored' and row['level'] in {0, 1}:
            responsibility = row['responsibility']
            fields(responsibility, ('knowable', 'controllable', 'alternative', 'impact', 'refs'))
            for name in ('knowable', 'controllable', 'alternative', 'impact'):
                text(responsibility[name], 500)
            if not responsibility['refs'] or set(responsibility['refs']) - allowed:
                raise ValueError('不足须有本人知情、可控与影响依据')
        elif row['responsibility'] is not None:
            raise ValueError('缺证与正面判断不新增不足归责')
        text(row['reason'], 500)
        text(row['evidence_note'], 500)
        if not isinstance(row['limitations'], list) or len(row['limitations']) > 3:
            raise ValueError('只保留真实相关资料边界')
        for limit in row['limitations']:
            text(limit, 400)

        gain = row['excellence']
        if row['state'] == 'scored' and row['level'] == 4:
            if not isinstance(gain, dict) or set(gain) != {'baseline', 'baseline_refs', 'improvement', 'why_exceptional', 'source_id', 'quote'}:
                raise ValueError('等级4须有完整突出改善证明；充分完成要求请按等级3判断')
            for name in ('baseline', 'improvement', 'why_exceptional'):
                text(gain[name], 500)
            if not gain['baseline_refs'] or set(gain['baseline_refs']) - allowed or gain['source_id'] not in allowed:
                raise ValueError('突出改善的基线与结果须引用本任务原文')
            text(gain['quote'], 300)
            source = value['sources'][gain['source_id']]
            if len(gain['quote']) < 8 or source['text'].count(gain['quote']) != 1:
                raise ValueError('突出改善摘句须为该来源唯一出现的至少8字原文')
            start = source['context_start'] + source['text'].index(gain['quote'])
            end = start + len(gain['quote'])
            identity = (row['task_id'], source['body_sha256'] or source['record_id'])
            if any(start < before_end and before_start < end for before_start, before_end in gains.get(identity, [])):
                raise ValueError('同一突出改善原句不能重复支撑多个最高等级')
            gains.setdefault(identity, []).append((start, end))
        elif gain is not None:
            raise ValueError('非最高等级不填突出改善证明')
        selected[key] = row
        rows.append(dict(row, task_title=tasks[row['task_id']]['title']))

    if set(selected) != set(expected):
        raise ValueError('每个适用候选任务判据都须明确处置')
    result = aggregate(rows)
    original = copy.deepcopy(report)
    binding = load(directory / 'quality-input.json')
    comparison = load(Path(binding['comparison_report']))
    if digest(comparison) != binding['comparison_sha256'] or comparison['period'] != original['period'] or comparison['citations'] != original['citations']:
        raise ValueError('校准对照须为同一冻结来源、周期及原文')
    if comparison['items'][6:] != original['items'][6:]:
        raise ValueError('P/M/J校准不应改变E及其后续内容')

    item_rows = []
    rule = value['rubric']
    for facet_code, definition in FACETS.items():
        code = definition['item_code']
        calculation = next(item for item in result['items'] if item['item_code'] == code)
        facet_calculation = next(facet for facet in calculation['facets'] if facet['code'] == facet_code)
        item = copy.deepcopy(next(item for item in report['items'] if item['item_code'] == facet_code))
        observations = [row for row in rows if row['facet_code'] == facet_code]
        item.update(
            state='scored' if facet_calculation['score'] is not None else 'unobservable',
            score=float(facet_calculation['score']) if facet_calculation['score'] is not None else None,
            necessary_gap=facet_calculation['score'] is not None and facet_calculation['minimum'] == '0.0', blocking=False, assessments=[], linked_items=[],
            adjacent_band_reason=None,
            summary=f"本项逐任务判断；已评{sum(row['state'] == 'scored' for row in observations)}项，缺证{sum(row['state'] == 'unobservable' for row in observations)}项，不适用{sum(row['state'] == 'not_applicable' for row in observations)}项。",
            band_reason='先按任务等权汇总本子项，再将有可评依据的子项等权汇总维度；分数由程序计算，引用数量、任务数量与证据完整程度不产生加分。',
            limitations=[],
            quality_score=dict(
                version=VERSION, exact=facet_calculation['exact'],
                level_scores={str(key): score for key, score in LEVEL_SCORES.items()},
                facets=[facet_calculation],
                observations=[dict(row,
                    level_name=rule['level_names'][row['level']] if row['state'] == 'scored' else None,
                    score=str(LEVEL_SCORES[row['level']]) + '.0' if row['state'] == 'scored' else None)
                    for row in observations],
            ),
        )
        item_rows.append(item)

    report['items'] = item_rows + report['items'][6:]
    pmj_dimensions = []
    for code in ('P', 'M', 'J'):
        calc = next(item for item in result['items'] if item['item_code'] == code)
        pmj_dimensions.append(dict(code=code, exact=calc['exact'], score=calc['score'], scored_items=calc['scored_items'], necessary_gap=calc['necessary_gap']))
    # 维度对象按既有报告顺序重建，E 完整沿用。
    all_dimensions = pmj_dimensions + [copy.deepcopy(next(row for row in original['calculation']['dimensions'] if row['code'] == 'E'))]
    is_month = original['period']['end'][8:10] == '01'
    current = total(all_dimensions, is_month=is_month)
    report['calculation'] = current
    if report['coverage'].get('source_complete') is False:
        report['calculation'].update(status='data_pending', exact=None, score=None, rating=None)
    merged_facets = dict(original['rule'].get('quality_facets') or {})
    merged_facets.update(rule['facets'])
    report['rule'].update(
        rule_id=VERSION,
        parent_rule_id=original['rule']['rule_id'],
        status='quality_scoring_pilot',
        weights={'P': '1/4', 'M': '3/10', 'J': '1/5', 'E': '1/4'},
        quality_facets=merged_facets,
        score_models=dict(P=VERSION, M=VERSION, J=VERSION, E=original['rule'].get('score_models', {}).get('E', 'inherited')),
    )
    report['rule'].pop('sha256', None)
    report['rule']['sha256'] = digest(report['rule'])
    report['scoring_review'] = dict(
        version=VERSION, scope='PMJ_only', baseline_sha256=original['sha256'],
        weights={'P': 25, 'M': 30, 'J': 20, 'E': 25}, previous_weights={'P': 25, 'M': 30, 'J': 20, 'E': 25},
        baseline_total=original['calculation']['score'], weight_only_total=original['calculation']['score'],
        current_total=report['calculation']['score'], judgment_count=len(rows), judgments_sha256=digest(args),
        inherited_dimensions=['E'], aggregation='task_then_facet_then_item',
        source_scope=f"本次P/M/J校准限于已有{len(value['tasks'])}个取证任务，不代表整期全部任务已经逐条深读；E沿用上一轮校准结果。",
        comparison_kind='top_anchor_calibration', source_sha256=original['sha256'], reviewed_tasks=len(value['tasks']),
    )
    report['summary'] = f"本次统一校准P/M/J良好完成与突出改善的等级边界，程序计算P/M/J及综合分。E沿用上一轮校准结果；校准前总分{original['calculation']['score'] or '暂不出分'}，本次总分{report['calculation']['score'] or '暂不出分'}。评判限于已有取证任务。"
    if report['items'][6:] != original['items'][6:]:
        raise ValueError('E结果必须完整沿用')
    report['status'] = 'research_candidate'
    report.pop('sha256', None)
    report['sha256'] = digest(report)
    report = publication_report(report)
    save(directory / 'observations.json', args)
    save(directory / 'report.json', report)
    save(directory / 'submitted.json', dict(report_sha256=report['sha256'], judgments_sha256=digest(args), baseline_sha256=original['sha256']))
    save(directory / 'validation.json', dict(candidate_sha256=digest(load(directory / 'submitted.json'))))
    return dict(saved=True, scored_items=sum(item['scored_items'] for item in result['items']))


if __name__ == '__main__':
    request = json.load(sys.stdin)
    directory = Path(sys.argv[1])
    value = packet(directory) if request['operation'] == 'packet' else finish(directory, request['args'])
    print(json.dumps(value, ensure_ascii=False))
