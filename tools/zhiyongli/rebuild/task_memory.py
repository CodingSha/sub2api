"""复用已完成任务事实；当前来源须未修订，重新交付原句后才能用于新周期。"""
import json
from pathlib import Path

from .evidence import Evidence,MAX_RESULT_BYTES
from .execution import audit
from .inventory import save
from .timeline import digest
from .source_changes import signature


def read(evidence,cursor=0):
    if type(cursor) is not int or cursor<0:raise ValueError('既有任务分页位置无效')
    plan=evidence.directory/'prior-task-memory.json'
    parents=json.loads(plan.read_text()) if plan.exists() else []
    # 同周期准备优先，避免同时展示周/月两份对同一事实的重复整理；首次准备仍可跨周期补事实。
    if evidence.manifest.get('period'):
        same_period=[parent for parent in parents if json.loads((Path(parent['directory'])/'manifest.json').read_text()).get('period')==evidence.manifest['period']]
        if same_period:parents=same_period
    tasks=[]
    for parent in parents:
        directory=Path(parent['directory']);candidate=json.loads((directory/'submitted.json').read_text())
        if digest(candidate)!=parent['candidate_sha256'] or not audit(directory)['ready_for_semantic_review']:
            raise ValueError('既有任务未完整结束或候选已改变')
        original=Evidence(directory)
        try:
            if str(original.manifest['user_id'])!=str(evidence.manifest['user_id']):raise ValueError('既有任务不能跨人复用')
            old_scope=original.manifest.get('period',{}).get('worktime_scope')
            new_scope=evidence.manifest.get('period',{}).get('worktime_scope')
            def policy(scope):
                return {k:v for k,v in scope.items() if k!='working_dates'} if scope is not None else None
            if policy(old_scope)!=policy(new_scope):continue
            for task in candidate.get('analysis',{}).get('tasks',[]):
                refs=[ref for values in [task['goal_refs'],task['outcome_refs'],*[fact['refs'] for fact in task['process']]] for ref in values]
                mapping={}
                for ref in refs:
                    old_id=original.aliases.get(ref['event_id'],ref['event_id'])
                    if old_id in mapping:continue
                    old=original._row(old_id)
                    old_context=original.allowed[old_id].get('context_only',False)
                    if old_id in evidence.allowed and evidence.allowed[old_id].get('context_only',False)==old_context and signature(evidence._row(old_id))==signature(old):
                        mapping[old_id]=old_id;continue
                    # 不同快照的内部行号会变。只按同人、请求、时间、主体、JSON位置及逐字正文唯一对应；修订或歧义不复用。
                    matches=[row[0] for row in evidence.db.execute('''SELECT id FROM events WHERE active=1
                        AND user_id=? AND request_id=? AND at_epoch=? AND side=? AND pointer=? AND protocol_role=? AND body_sha256=?''',
                        (old['user_id'],old['request_id'],old['at_epoch'],old['side'],old['pointer'],old['protocol_role'],old['body_sha256']))
                        if row[0] in evidence.allowed and evidence.allowed[row[0]].get('context_only',False)==old_context and signature(evidence._row(row[0]))==signature(old)]
                    if len(matches)==1:mapping[old_id]=matches[0]
                if any(original.aliases.get(ref['event_id'],ref['event_id']) not in mapping for ref in refs):continue
                rows=[]
                def convert(item):
                    if isinstance(item,list):return [convert(row) for row in item]
                    if not isinstance(item,dict):return item
                    if 'event_id' in item and any(key in item for key in ('quote','span_id','observation')):
                        proof=original.cite(item);alias=evidence.reverse[mapping[proof['event_id']]]
                        current=evidence._row(alias)
                        if current['body_sha256']!=original._row(item['event_id'])['body_sha256']:
                            raise ValueError('既有任务原文已修订，不能沿用')
                        if 'quote' in proof:
                            # 重新返回真实原句，当前模型收到后才形成新周期的阅读证明。
                            record=evidence.read(alias,proof['start'],max(1,proof['end']-proof['start']))
                            rows.append(record)
                            return dict(event_id=alias,start=proof['start'],end=proof['end'],quote=proof['quote'])
                        rows.append(dict(evidence._view_header(current)))
                        return dict(event_id=alias,observation=item['observation'])
                    return {key:(evidence.reverse[mapping[original.aliases.get(value,value)]] if key=='event_id' else convert(value))
                            for key,value in item.items()}
                converted=convert(task)
                # 每日复用不能无限叠加前缀，否则几周后ID会超过保存合同上限。
                converted['id']='m'+digest([parent['candidate_sha256'],task['id']])[:24]
                for fact in converted['process']:fact['id']=converted['id']+':f'+digest(fact['id'])[:16]
                attrs=[]
                for attr in candidate['analysis']['input_attributions']:
                    actual=original.aliases.get(attr['event_id'],attr['event_id'])
                    if actual in mapping and any(row['event_id']==evidence.reverse[mapping[actual]] for row in rows):
                        attrs.append(convert(attr))
                rows=list({digest(row):row for row in rows}.values())
                tasks.append(dict(task=converted,input_attributions=attrs,records=rows,
                    parent_candidate_sha256=parent['candidate_sha256']))
        finally:original.close()
    result=dict(records=[],cached_tasks=[],next_cursor=None,total=len(tasks),
        limitation='仅复用有原文核验的既有任务事实，不沿用旧分数；新增反馈或修改须重新判断。当前显示的原句仍需实际进入本轮模型输入。')
    for i in range(cursor,len(tasks)):
        row=tasks[i];candidate=dict(result,cached_tasks=[*result['cached_tasks'],{key:val for key,val in row.items() if key!='records'}],
            records=[*result['records'],*row['records']],next_cursor=i+1 if i+1<len(tasks) else None)
        if len(json.dumps(candidate,ensure_ascii=False).encode())>MAX_RESULT_BYTES:
            if not result['cached_tasks']:
                # 大任务保留原文位置线索，让Agent按需补读，不伪造一次完整交付。
                result.update(cached_tasks=[dict(task_id=row['task']['id'],title=row['task']['title'],
                    source_ids=list(dict.fromkeys(record['event_id'] for record in row['records'])),requires_context_read=True)],
                    next_cursor=i+1 if i+1<len(tasks) else None)
            else:result['next_cursor']=i
            break
        result=candidate
    return result


def restore(evidence, saved, task_id):
    """模型已收到完整事实页后，接入原样事实；不接入旧判据、分数或评级。"""
    from .task_agent import save_task
    for path in (evidence.directory/'reads').glob('task-memory-*.json'):
        proof=json.loads(path.read_text())
        if (proof['input']['case_id']!=evidence.manifest['case_id'] or
                digest(proof['result'])!=proof['result_sha256'] or not evidence._exposed(proof['result_sha256'])):
            continue
        for row in proof['result']['cached_tasks']:
            if row.get('task',{}).get('id')!=task_id:
                continue
            result=save_task(evidence.directory,evidence,saved,
                dict(task=row['task'],input_attributions=row['input_attributions']))
            save(evidence.directory/'restored-task-facts'/(digest(task_id)+'.json'),
                dict(task_id=task_id,parent_candidate_sha256=row['parent_candidate_sha256'],
                     reading_sha256=proof['result_sha256'],task_sha256=digest(row['task']),inherited_scores=False))
            return result
    raise ValueError('先用read_cached_tasks实际读取该任务的完整事实页；仅目录标题不能接入事实')
