"""按子项声明代表任务，不把整人的24判据机械展开为所有任务的笛卡尔积。"""
from .quality_rule import ITEM_CODES


def source_links_enabled(version):
    date, revision = version.removeprefix('zhiyongli-evidence-candidate-').split('.')
    return date > '20261210' or date == '20261210' and int(revision) >= 110


def source_link_options(evidence, tasks, dispositions, navigation):
    """只给出共享本人输入的精确位置，不推断任务目标等价或评分覆盖。"""
    occurrences = {}
    for group_id, row in dispositions.items():
        if row['disposition'] == 'task':
            occurrences.setdefault(row['task_id'], set()).update(navigation[group_id]['occurrence_ids'])
    result = {}
    for task_id, task in tasks.items():
        used = set()
        for fact in task['process']:
            if fact['subject'] == 'person_instruction':
                for ref in fact['refs']:
                    # 目录只呈现已存引用的位置，不授予正文已读资格；冻结/算分仍核对原交付。
                    event = ref['event_id']
                    if event not in evidence.aliases and event not in evidence.allowed:
                        raise ValueError('已存事实的来源位置不在冻结范围')
                    used.add(evidence.reverse.get(event, event))
        result[task_id] = {key: sorted(used & aliases) for key, aliases in sorted(occurrences.items()) if used & aliases}
    return result


def source_bindings(declarations, unselected, options):
    """模型显式选择语义关联，程序验证并保存其来源依据；支持多对多。"""
    result = {}; linked = set()
    for row in declarations:
        task_id = row['task_id']; ids = row['source_candidate_ids']
        if (task_id not in options or task_id in result or not isinstance(ids, list)
                or any(not isinstance(key, str) or key not in options[task_id] for key in ids)
                or len(ids) != len(set(ids)) or row['selected'] and not ids):
            raise ValueError('任务来源关联缺失、重复或没有共享的已核本人输入；先read_selection_candidates核对，不能按编号前缀猜测')
        result[task_id] = {key: options[task_id][key] for key in sorted(ids)}
        linked.update(ids)
    if linked & unselected:
        raise ValueError('来源候选不能同时关联已存任务并声明为未取证')
    return result, linked


def source_selection(chosen):
    return dict(policy_id='zhiyongli-source-candidate-links-20261210.1',
                bindings=chosen['source_candidate_bindings'], tasks=chosen['tasks'],
                unselected_candidates=chosen['unselected_candidates'],
                limitation='来源关联只证明共享的已核本人输入位置；目标是否相同、取证代表性和未选理由仍须独立核对。')


def enabled(version):
    date, revision = version.removeprefix('zhiyongli-evidence-candidate-').split('.')
    return date > '20261210' or date == '20261210' and int(revision) >= 108


def by_item(chosen):
    selected = [row['task_id'] for row in chosen['tasks'] if row['selected']]
    # 旧纯程序调用只传tasks，仍执行原全任务覆盖，不能借缺版本缩小范围。
    if not enabled(chosen.get('version', 'zhiyongli-evidence-candidate-20261210.107')):
        return {code: list(selected) for code in ITEM_CODES}
    if not selected and not chosen.get('counter_checks'):
        # 程序零来源出口没有模型选择，不制造判据或要求空数据调用模型。
        return {code: [] for code in ITEM_CODES}
    result = {}
    for row in chosen.get('counter_checks', []):
        code, ids = row.get('item_code'), row.get('task_ids')
        if (code not in ITEM_CODES or code in result or not isinstance(ids, list)
                or any(not isinstance(key, str) or key not in selected for key in ids)
                or len(set(ids)) != len(ids) or bool(selected) != bool(ids)
                or not isinstance(row.get('reason'), str) or not row['reason'].strip()):
            raise ValueError('每个子项须明确声明不重复的已选代表任务及依据，不能漏项或引用未选任务')
        result[code] = ids
    if set(result) != set(ITEM_CODES) or {key for ids in result.values() for key in ids} != set(selected):
        raise ValueError('八个子项须全覆盖，每个已选任务至少用于一个子项；不能静默丢弃已选任务')
    return {code: result[code] for code in ITEM_CODES}


def expected(chosen):
    return {(task, code+str(n)) for code, tasks in by_item(chosen).items() for task in tasks for n in (1, 2, 3)}
