"""从持久事实计算当前候选业务阶段，不从旧模型计划猜测。"""
import json
from .quality_rule import ITEM_CODES
from .candidate_protocol import focused_review,task_context_reuse


def current(directory):
    path=directory/'candidate-selection.json'
    if not path.exists():return dict(name='selection')
    chosen=json.loads(path.read_text());saved=json.loads((directory/'task-agent-staged.json').read_text())
    claims=json.loads((directory/'candidate-task-claims.json').read_text()) if (directory/'candidate-task-claims.json').exists() else {}
    actual={(o['task_id'],o['facet_code']) for item in saved['items'] for o in item['quality_score']['observations']}
    selected=[row for row in chosen['tasks'] if row['selected']]
    from .candidate_item_selection import by_item
    item_tasks=by_item(chosen)
    for task in selected:
        pending=[code for code in ITEM_CODES if task['task_id'] in item_tasks[code]
                 and any((task['task_id'],code+str(n)) not in actual for n in (1,2,3))]
        if pending:
            needs_claims=not claims.get(task['task_id'],{}).get('completion') and (not focused_review(directory) or pending[0]=='E1')
            if task_context_reuse(directory):
                version=json.loads((directory/'candidate-policy.json').read_text())['version'].removeprefix('zhiyongli-evidence-candidate-')
                date,revision=version.split('.')
                if date>'20261210'or date=='20261210'and int(revision)>=105:
                    # 工具集合切换时保留检查点；不让上一评分计划继续调用已关闭工具。
                    return dict(name='task_claims'if needs_claims else 'task_grades',task_id=task['task_id'])
                return dict(name='task_assessment',task_id=task['task_id'])
            return dict(name='claims' if needs_claims else 'grades',task_id=task['task_id'])
    if not selected and any(code not in {item['item_code'] for item in saved['items']} for code in ITEM_CODES):
        return dict(name='empty_items')
    return dict(name='report')
