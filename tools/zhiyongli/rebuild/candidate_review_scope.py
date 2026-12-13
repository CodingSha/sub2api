"""按评分风险选复核判据；不删初评判据、不改变分数，也不冒称全覆盖复核。"""
VERSION='zhiyongli-scoring-risk-review-20261209.1'
CRITICAL={'P22','E12','E13','E21','E22','E23'}


def target_id(row):
    return 'observation:'+row['facet_code'][:2]+':'+row['task_id']+':'+row['facet_code']


def select(items):
    rows=sorted((row for item in items for row in item['quality_score']['observations']),
                key=lambda row:(row['task_id'],row['facet_code']))
    selected=set();represented=set()
    for row in rows:
        key=(row['task_id'],row['facet_code'][0],row['state'])
        if (row['facet_code'] in CRITICAL or row['state']=='scored' and row['level'] in {0,1,4}
                or key not in represented):
            selected.add(target_id(row))
        represented.add(key)
    return dict(policy_id=VERSION,total_observations=len(rows),reviewed_observations=len(selected),
        selected_target_ids=sorted(selected),
        limitation='复核关键材料适用、实际应用和交付结论、极端档位及各任务维度状态的代表判据；'
                   '任务事实和来源挑战另外核对。未选判据未逐条独立复核，不把模型一致率当准确率。')
