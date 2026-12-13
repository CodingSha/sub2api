"""复核自己核查产物，不复制初评支持标签；评分只约束于自己的已存核查。"""
from . import candidate_protocol as protocol, candidate_task_claims as claims


def saved_view(directory,saved):
    findings=protocol.load(directory/'candidate-review-staged.json') if (directory/'candidate-review-staged.json').exists() else {}
    observations=[dict(task_id=key.split(':')[2],facet_code=key.split(':')[3])
                  for key in findings if key.startswith('observation:') and key.endswith(':E13')]
    return dict(analysis=saved['analysis'],items=[dict(quality_score=dict(observations=observations))])


def dispatch(directory,evidence,parent,saved,operation,args):
    if 'claim_support' not in saved:raise ValueError('原候选没有分部分核查合同，不能追加另一种复核流程')
    return claims.dispatch(directory,evidence,saved_view(directory,saved),operation,args,
                           selection=protocol.load(parent/'candidate-selection.json'))


def guard(directory,saved,observation,state,level):
    if 'claim_support' not in saved or observation['facet_code']!='E13':return
    view=saved_view(directory,saved)
    row=claims.state(directory,view).get(observation['task_id'],{})
    if not row.get('completion'):raise ValueError('E13复核前先独立save_task_claim并finish_task_claims；不能继承初评支持标签或后补依据')
    claims.guard(directory,view,observation,state,level)


def result(directory,saved):
    if 'claim_support' not in saved:return {}
    return claims.state(directory,saved_view(directory,saved))
