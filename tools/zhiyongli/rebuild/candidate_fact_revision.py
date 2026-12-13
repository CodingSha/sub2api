"""评分前显式更正取证事实；旧事实与原文依据在同一个原子检查点中保留。"""
from copy import deepcopy

from .analysis import fields,text,source_fact,validate
from .inventory import save
from .timeline import digest


def verify(saved):
    latest={}
    for row in saved.get('fact_revisions',[]):
        key=(row['task_id'],row['before']['id'])
        if (row['before']['id']!=row['after']['id'] or not row['after']['id'].startswith(row['task_id']+':')
                or row['before_sha256']!=digest(row['before']) or row['after_sha256']!=digest(row['after'])
                or key in latest and latest[key]!=row['before']):
            raise ValueError('评分前事实更正的旧版本、身份或继承链不符')
        latest[key]=row['after']
    actual={(task['id'],fact['id']):fact for task in saved['analysis']['tasks'] for fact in task['process']}
    if any(actual.get(key)!=fact for key,fact in latest.items()):
        raise ValueError('评分前事实更正记录与当前事实不一致')


def revise(directory,evidence,saved,args):
    fields(args,('task_id','fact_id','expected_fact_sha256','replacement','reason','correction_refs'))
    if saved['items'] or (directory/'candidate-selection.json').exists():
        raise ValueError('只允许选材和评分冻结前更正事实；已评分判断不能改写')
    verify(saved);text(args['reason'],700)
    if not isinstance(args['correction_refs'],list) or not 1<=len(args['correction_refs'])<=3:
        raise ValueError('事实更正须有1至3条实际原文依据')
    for ref in args['correction_refs']:
        if not evidence.cite(ref).get('quote','').strip():raise ValueError('事实更正不能仅凭目录或空内容')
    from .candidate_review import missing_sources
    from .candidate_protocol import tool_tail_requirements
    required=[]
    for ref in [*args['correction_refs'],*args['replacement']['refs']]:
        proof=evidence.cite(ref)
        required.append(dict(event_id=proof['record_alias'],start=proof['start'],end=proof['end']))
    required.extend(tool_tail_requirements(evidence,args['replacement']['refs']))
    from .candidate_source_context import requirements
    required.extend(requirements(evidence,[*args['correction_refs'],*args['replacement']['refs']]))
    if missing_sources(evidence,required):raise ValueError('更正依据或工具终态尚未在本会话交付，先补读原文')
    current=deepcopy(saved)
    task=next((row for row in current['analysis']['tasks'] if row['id']==args['task_id']),None)
    if task is None:raise ValueError('更正任务不存在')
    index=next((i for i,row in enumerate(task['process']) if row['id']==args['fact_id']),None)
    if index is None:raise ValueError('更正事实不存在')
    before=task['process'][index]
    for row in current.get('fact_revisions',[]):
        if row['request_sha256']==digest(args) and row['after']==before:
            return dict(state='fact_revision_already_applied',fact_id=args['fact_id'])
    if digest(before)!=args['expected_fact_sha256']:
        raise ValueError('原事实摘要不符，先重新读取，不按过期检查点改写')
    after=source_fact(current['analysis'],args['replacement'],evidence)
    if after['id']!=before['id']:raise ValueError('更正不得更换任务或事实编号')
    if after==before:raise ValueError('事实没有变化，不创建空更正')
    task['process'][index]=after
    validate(current['analysis'],evidence,partial=True)
    current.setdefault('fact_revisions',[]).append(dict(task_id=task['id'],before=before,after=after,
        before_sha256=digest(before),after_sha256=digest(after),request_sha256=digest(args),
        reason=args['reason'],correction_refs=deepcopy(args['correction_refs']),context_id=digest(str(directory.resolve()))))
    verify(current)
    # 更正与旧版本一起原子保存，不存在日志已写但事实未写的半状态。
    save(directory/'task-agent-staged.json',current)
    return dict(state='unscored_fact_revised',fact_id=after['id'],fact_sha256=digest(after),revision_count=len(current['fact_revisions']))
