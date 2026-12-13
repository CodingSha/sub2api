"""Pi在全量任务索引上检索、取证并评价；程序核验原文、主体、档位和算分。"""
import copy
import json
from pathlib import Path
import sys
import sqlite3
import zlib

from .analysis import VERSION as FACT_VERSION,fields,text,validate,source_fact
from .evidence import Evidence,MAX_RESULT_BYTES
from .inventory import save
from .report import assemble
from .rules import ASPECT_CANDIDATE,rubric
from .scores import BANDS,STATES,monthly_assessment,weekly
from .task_index import page,context,agent_envelope
from .timeline import digest


VERSION='zhiyongli-pi-task-agent-20261129.1'


def definition(directory):
    from ..plan.runtime import active as plan_active,frozen,rubric as plan_rubric
    if plan_active(directory):return plan_rubric(frozen(directory))
    from .quality_rule import active,rubric as quality_rubric
    return quality_rubric() if active(directory) else rubric(ASPECT_CANDIDATE)


def request_budget(directory):
    path=directory/'run-state.json'
    if not path.exists():return None
    native=json.loads(path.read_text());used=native.get('resume_requests',0)+native['requests']
    return dict(used=used,limit=native['request_limit'],remaining=native['request_limit']-used,
        next=f'至少预留{len(definition(directory)["items"])+4}次请求完成各项和最终提交；优先处置已有事实。')


def state(directory,evidence):
    path=directory/'task-agent-staged.json'
    return json.loads(path.read_text()) if path.exists() else dict(
        analysis=dict(version=FACT_VERSION,case_id=evidence.manifest['case_id'],input_attributions=[],tasks=[],judgments=[],limitations=[]),items=[])


def reading(evidence,operation,args):
    saved=state(evidence.directory,evidence)
    budget=request_budget(evidence.directory)
    collection=dict(complete=evidence.manifest.get('source_complete',True),records=len(evidence.allowed),
        empty_meaning='采集成功后的空周期不等于采集失败；没有本人依据时保留可评依据不足，不补零。')
    if evidence.manifest.get('period',{}).get('worktime_scope'):
        collection['time_scope_note']='只评价法定工作日08:00—18:00的请求过程；context_only记录是历史重传，只保存为background，不当作本期新行为。采集时间不证明内嵌消息发生时间。'
    reserve=2*(len(definition(evidence.directory)['items'])-sum(item['state'] not in {'data_pending','needs_review'} for item in saved['items']))+4
    if operation in {'catalog','context','record','memory','changes'} and budget and budget['remaining']<=reserve:
        return dict(records=[],phase='assessment',remaining_requests=budget['remaining'],reserved_requests=reserve,
            next='取证阶段已封口。先read_saved_progress，用已保存事实完成剩余八项；确无依据才定向search。不把预算不足写成员工缺证。')
    if operation=='overview':
        fields(args,())
        rule=definition(evidence.directory)
        if 'quality_facets' in rule and 'plan' not in rule:
            # 模型只需当前判据及边界；完整版本正文仍保存在报告中，不挤占单页读取容量。
            rule={key:rule[key] for key in ('rule_id','weights','level_scores','quality_facets','boundaries')} | {
                'items':[dict(item_code=row['item_code'],name=row['name'],criterion=row['criterion'])
                         for row in definition(evidence.directory)['items']]}
        if 'plan' in rule:
            rule={k:rule[k] for k in ('rule_id','name','version','weights')} | {'items':[dict(item_code=i['item_code'],dimension_code=i['dimension_code'],name=i['name']) for i in definition(evidence.directory)['items']], 'next':'先read_plan_rules(cursor=0)，按next_cursor读取全部冻结方案后才能保存判断。'}
        public=dict(index=json.loads((evidence.directory/'task-index.json').read_text()),period=evidence.manifest['period'],
                    collection=collection,
                    rubric=rule,execution_budget=request_budget(evidence.directory),records=[])
    elif operation=='catalog':
        if set(args)-{'cursor'}:raise ValueError('任务目录只接受cursor')
        public=page(evidence,cursor=args.get('cursor',0))
    elif operation=='search':
        fields(args,('item_code','terms','cursor'))
        if args['item_code'] not in {x['item_code'] for x in definition(evidence.directory)['items']}:
            raise ValueError('须标明此次补证的分项编号')
        public=page(evidence,cursor=args['cursor'],terms=args['terms'])
    elif operation=='context':
        fields(args,('event_id','cursor'))
        progress=evidence.directory/'task-reading-progress.json'
        pending=json.loads(progress.read_text()) if progress.exists() else []
        if len(pending)>=2 and args['event_id'] not in pending:
            return dict(records=[],pending_contexts=pending,
                next='已读取两个过程。先save_task_process保存可核任务，或discard_context说明不纳入原因，再读取新目标。')
        public=context(evidence,**args)
        if args['event_id'] not in pending:save(progress,[*pending,args['event_id']])
    elif operation=='record':
        fields(args,('event_id','start','max_chars'));public=evidence.read(**args)
    elif operation=='progress':
        fields(args,());saved=state(evidence.directory,evidence)
        public=dict(collection=collection,tasks=[dict(id=task['id'],title=task['title'],facts=[dict(id=fact['id'],
            subject=fact['subject'],evidence_stage=fact['evidence_stage'],text=fact['text'][:180])
            for fact in task['process']]) for task in saved['analysis']['tasks']],
            items=[{key:item[key] for key in ('item_code','state','score')} for item in saved['items']],
            capabilities=[dict(id=case['id'],task_id=case['task_id'],workflow_origin=case['workflow_origin'],
                execution_state=case['execution_state'],actual_steps=sum(step['state'] not in {'planned','not_recorded'} for step in case['steps']))
                for item in saved['items'] for case in item.get('efficiency_cases',[]) if 'task_id' in case],
            remaining=[row['item_code'] for row in definition(evidence.directory)['items']
                       if row['item_code'] not in {item['item_code'] for item in saved['items'] if item['state'] not in {'data_pending','needs_review'}}],
            pending_facts=json.loads((evidence.directory/'pending-task-facts.json').read_text())
                if (evidence.directory/'pending-task-facts.json').exists() else {},
            execution_budget=request_budget(evidence.directory),records=[])
    elif operation=='memory':
        fields(args,('cursor',))
        from .task_memory import read
        public=read(evidence,**args)
    elif operation=='changes':
        fields(args,('cursor',))
        from .source_changes import read
        public=read(evidence,**args)
    else:raise ValueError('未知任务阅读操作')
    if len(json.dumps(public,ensure_ascii=False).encode())>MAX_RESULT_BYTES:
        raise ValueError('任务阅读结果超过单页容量，须缩小读取范围')
    if operation=='record':
        return evidence.dispatch('read',args,'task-record-'+digest(args)+'.json')
    save(evidence.directory/'reads'/('task-'+operation+'-'+digest(args)+'.json'),
        dict(input=dict(case_id=evidence.manifest['case_id'],operation='task_'+operation,args=args),
             result=public,result_sha256=digest(public)))
    return public


def search_proofs(evidence,code):
    queries=set()
    for path in (evidence.directory/'reads').glob('task-search-*.json'):
        proof=json.loads(path.read_text())
        if proof['input']['args']['item_code']!=code:continue
        if (proof['input']['case_id']!=evidence.manifest['case_id'] or digest(proof['result'])!=proof['result_sha256']):
            raise ValueError('全量检索回执不符')
        if evidence._exposed(proof['result_sha256']):queries.add(tuple(proof['input']['args']['terms']))
    return queries


def save_attributions(directory,evidence,saved,rows):
    """归属独立落盘，无本人任务时也能完整说明来源；相同种类复用原证明。"""
    current=copy.deepcopy(saved)
    attrs={row['event_id']:row for row in current['analysis']['input_attributions']}
    from .analysis import explicit_source_stages
    if explicit_source_stages(evidence):
        conflicts=[]
        for row in rows:
            fields(row,('event_id','kind','reason','refs'))
            previous=attrs.get(row['event_id'])
            if previous and previous['kind']!=row['kind']:
                conflicts.append(dict(event_id=row['event_id'],saved_kind=previous['kind'],submitted_kind=row['kind']))
        if conflicts:
            raise ValueError('本批未写入；已核输入归属不覆盖，以下为全部冲突，保留原判断并只补未存项：'
                             +json.dumps(conflicts,ensure_ascii=False))
    for row in rows:
        fields(row,('event_id','kind','reason','refs'))
        source=evidence._row(row['event_id'])
        body=zlib.decompress(evidence.db.execute('SELECT compressed FROM bodies WHERE sha256=?',
            (source['body_sha256'],)).fetchone()[0]).decode()
        if agent_envelope(body) and row['kind'] in {'person_instruction','mixed','provided_material'}:
            raise ValueError('明确Agent封套只能登记agent_control或uncertain')
        previous=attrs.get(row['event_id'])
        if previous and previous['kind']!=row['kind']:raise ValueError('已核输入归属不能覆盖')
        if not previous:attrs[row['event_id']]=row
    current['analysis']['input_attributions']=list(attrs.values())
    validate(current['analysis'],evidence,partial=True)
    save(directory/'task-agent-staged.json',current)
    pending=directory/'task-reading-progress.json'
    if pending.exists():
        save(pending,[key for key in json.loads(pending.read_text()) if attrs.get(key,{}).get('kind')!='agent_control'])
    return current


def all_control(evidence,saved):
    """必须逐条核对完整候选集合；关键词导航不能代替已读归属证明。"""
    with sqlite3.connect(evidence.directory/'task-index.sqlite') as db:
        expected={row[0] for row in db.execute('SELECT alias FROM records WHERE candidate=1')}
    kinds={row['event_id']:row['kind'] for row in saved['analysis']['input_attributions']}
    return not expected or expected.issubset(kinds) and all(kinds[key]=='agent_control' for key in expected)


def save_observed_task(directory,evidence,saved,args):
    """按事实检查点保存；主体从来源派生，错误事实单独退回，不丢弃合法部分。"""
    fields(args,('task',));task=copy.deepcopy(args['task']);facts=task.pop('process')
    prior=next((row for row in saved['analysis']['tasks'] if row['id']==task['id']),None)
    task['process']=copy.deepcopy(prior['process']) if prior else []
    result=save_task(directory,evidence,saved,dict(input_attributions=[],task=task))
    current=state(directory,evidence);rejected=[];accepted=[]
    for proposed in facts:
        identity=proposed.get('id','')
        try:
            fact=source_fact(current['analysis'],proposed,evidence)
            fact['id']=fact['id'] if fact['id'].startswith(task['id']+':') else task['id']+':'+fact['id']
            existing=next((row for row in task['process'] if row['id']==fact['id']),None)
            if existing:
                if existing!=fact:raise ValueError('已保存事实不能覆盖；只补充缺少的事实')
            else:
                updated=copy.deepcopy(task);updated['process'].append(fact)
                save_task(directory,evidence,current,dict(input_attributions=[],task=updated))
                task=updated;current=state(directory,evidence)
            accepted.append(fact['id'])
        except (ValueError,KeyError) as error:rejected.append(dict(id=identity,error=str(error)))
    pending_path=directory/'pending-task-facts.json'
    pending=json.loads(pending_path.read_text()) if pending_path.exists() else {}
    old={row['id']:row for row in pending.get(task['id'],[])}
    for identity in accepted:
        old.pop(identity,None);old.pop(identity.removeprefix(task['id']+':'),None)
    old.update({row['id']:row for row in rejected})
    if old:pending[task['id']]=list(old.values())
    else:pending.pop(task['id'],None)
    save(pending_path,pending)
    return dict(saved_task=result['saved_task'],accepted=accepted,rejected=rejected,
        next='只补交被退回的事实。已保存事实保留；材料不证明本人执行，不得为通过校验改变来源归属。' if rejected else result['next'])


def save_task(directory,evidence,saved,args):
    fields(args,('input_attributions','task'));task=copy.deepcopy(args['task']);current=copy.deepcopy(saved)
    text(task.get('id'),80)
    for fact in task.get('process',[]):
        if not fact['id'].startswith(task['id']+':'):fact['id']=task['id']+':'+fact['id']
    original=next((row for row in current['analysis']['tasks'] if row['id']==task['id']),None)
    if original:
        if any(fact not in task['process'] for fact in original['process']):
            raise ValueError('补充任务须保留已保存事实；不能覆盖原过程')
        used = any(claim['task_id']==task['id'] for item in current['items']
                   for claim in [*item['assessments'],*item.get('quality_score',{}).get('observations',[])])
        if used:
            # 新规则允许继续补读同一任务；已评分的任务头与既有事实保持原样。
            from .quality_rule import active
            same_header = {k:v for k,v in task.items() if k!='process'} == {k:v for k,v in original.items() if k!='process'}
            if not (active(directory) or (directory/'review-plan.json').exists()) or not same_header:
                raise ValueError('已用于评分的任务不能改写；新规则仅可追加未评分事实')
    attrs={row['event_id']:row for row in current['analysis']['input_attributions']}
    for row in args['input_attributions']:
        source=evidence._row(row['event_id'])
        body=zlib.decompress(evidence.db.execute('SELECT compressed FROM bodies WHERE sha256=?',
            (source['body_sha256'],)).fetchone()[0]).decode()
        if agent_envelope(body) and row['kind'] in {'person_instruction','mixed','provided_material'}:
            raise ValueError('该来源为明确的Agent消息封套，不是本人输入；登记agent_control或uncertain，仅作AI/背景情境')
        previous=attrs.get(row['event_id'])
        if previous:
            if previous['kind']!=row['kind']:raise ValueError('已核输入归属不能覆盖')
            # 同一来源的归属种类未变时复用原证明，不因说明措辞或摘句不同拒绝另一个任务。
        else:attrs[row['event_id']]=row
    current['analysis']['input_attributions']=list(attrs.values())
    current['analysis']['tasks']=[row for row in current['analysis']['tasks'] if row['id']!=task['id']]+[task]
    validate(current['analysis'],evidence,partial=True)
    save(directory/'task-agent-staged.json',current)
    save(directory/'task-reading-progress.json',[])
    return dict(saved_task=task['id'],facts=[fact['id'] for fact in task['process']],
        tasks=len(current['analysis']['tasks']),execution_budget=request_budget(directory),
        next='有足够依据即可按八项判据保存评价；先看剩余预算，不反复扩展已足以评价的任务。')


def save_item(directory,evidence,saved,args):
    fields(args,('item_code','state','score','summary','band_reason','claims','linked_items','limitations'))
    code=args['item_code'];definition=rubric(ASPECT_CANDIDATE)
    rule=next((row for row in definition['items'] if row['item_code']==code),None)
    if not rule or args['state'] not in STATES:raise ValueError('分项编号或状态无效')
    previous=next((item for item in saved['items'] if item['item_code']==code),None)
    if previous and previous['state'] not in {'data_pending','needs_review'}:raise ValueError('分项已保存，不重复评审')
    if args['state']=='data_pending' and evidence.manifest.get('source_complete',True) and not evidence.allowed:
        raise ValueError('来源已成功采集且本期0条；这不是采集故障。没有本人依据请登记unobservable并说明空周期，不补零。')
    scored=args['state']=='scored';score=args['score']
    if scored and (type(score) is not int or score not in BANDS):raise ValueError('数值必须是固定档位')
    if not scored and score is not None:raise ValueError('无数值状态不能补分')
    if args['state'] in {'unobservable','linked'} and not all_control(evidence,saved) and len(search_proofs(evidence,code))<2:
        raise ValueError('缺证或关联结论前须针对本分项完成两组不同的全量检索；预算不足应保留data_pending')
    for key in ('summary','band_reason'):text(args[key],2000)
    if not isinstance(args['claims'],list) or len(args['claims'])>6:raise ValueError('每项最多六条质量主张')
    tasks={task['id']:task for task in saved['analysis']['tasks']};assessments=[]
    eligible={stage for facet in rule['observation_facets'] for stage in facet['eligible_stages']}
    for number,claim in enumerate(args['claims'],1):
        fields(claim,('task_id','fact_ids','context_fact_ids','effect','reason','responsibility'))
        task=tasks.get(claim['task_id'])
        if not task:raise ValueError('质量主张必须指向已核任务')
        facts={fact['id']:fact for fact in task['process']}
        ids=claim['fact_ids'];contexts=claim['context_fact_ids']
        if not ids or len(set(ids))!=len(ids) or any(key not in facts for key in [*ids,*contexts]):
            raise ValueError('质量主张须引用本任务内明确且不重复的事实编号')
        primary=[facts[key] for key in ids]
        if any(fact['subject'] not in {'person_instruction','submitted_material'} or fact['evidence_stage'] not in eligible for fact in primary):
            raise ValueError('被评事实必须是本项允许阶段的本人行为或材料；AI/工具只可作context')
        attrs={row['event_id']:row['kind'] for row in saved['analysis']['input_attributions']}
        if any(not any(attrs.get(ref['event_id']) in {'person_instruction','provided_material','mixed'} for ref in fact['refs']) for fact in primary):
            raise ValueError('被评事实必须有本人输入归属，自动控制和背景材料不能直接计分')
        text(claim['reason'],1500)
        if claim['effect'] not in {'support','shortfall','unresolved'}:raise ValueError('评价作用无效')
        if scored and claim['effect']!=('support' if score>=70 else 'shortfall'):
            raise ValueError('档位须由对应正证或可归责不足支持')
        responsibility=claim['responsibility']
        if claim['effect']=='shortfall':
            fields(responsibility,('knowable','controllable','alternative','impact'))
            for key in responsibility:text(responsibility[key],1000)
            responsibility=dict(responsibility,refs=[ref for fact in primary for ref in fact['refs']])
        elif responsibility is not None:raise ValueError('正向主张不填写不足归责')
        for item in saved['items']:
            if any(set(old['fact_ids'])==set(ids) and old['reason']==claim['reason'] for old in item['assessments']):
                raise ValueError('共用事实可以评不同属性，但不能复制同一质量理由重复计分')
        support=list({digest(ref):ref for fact in [*primary,*[facts[key] for key in contexts]] for ref in fact['refs']}.values())
        for ref in support:evidence.cite(ref)
        assessments.append(dict(id=code+'-'+str(number),task_id=task['id'],fact_ids=ids,context_fact_ids=contexts,
            need=task['goal'],behavior='；'.join(fact['text'] for fact in primary),effect=claim['effect'],
            reason=claim['reason'],support=support,counter=[],responsibility=responsibility,
            evidence_stage=primary[0]['evidence_stage'],limitations=[]))
    if scored and not assessments:raise ValueError('评分必须有原文支持的质量主张')
    item=dict(item_code=code,state=args['state'],score=score,summary=args['summary'],band_reason=args['band_reason'],
        adjacent_band_reason=None,necessary_gap=scored and score<=40,blocking=args['state'] in {'data_pending','needs_review'},
        assessments=assessments,linked_items=args['linked_items'],limitations=args['limitations'])
    current=copy.deepcopy(saved)
    if previous:
        save(directory/'pending-item-dispositions'/(digest(previous)+'.json'),dict(previous=previous,replacement=item))
        current['items']=[row for row in current['items'] if row['item_code']!=code]
    current['items'].append(item);save(directory/'task-agent-staged.json',current)
    return dict(saved=code,remaining=[row['item_code'] for row in definition['items'] if row['item_code'] not in {item['item_code'] for item in current['items'] if item['state'] not in {'data_pending','needs_review'}}])


def finish(directory,evidence,saved,args):
    fields(args,('summary','limitations'));text(args['summary'])
    definition=rubric(ASPECT_CANDIDATE);codes=[row['item_code'] for row in definition['items']]
    if {item['item_code'] for item in saved['items']}!=set(codes):raise ValueError('八项尚未全部处置')
    pending=directory/'pending-task-facts.json'
    if pending.exists() and json.loads(pending.read_text()):raise ValueError('仍有被退回的事实须逐条修正或明确撤回')
    if evidence.manifest.get('source_complete',True) and any(item['state'] in {'data_pending','needs_review'} for item in saved['items']):
        raise ValueError('仍有技术待完成项；只继续处理这些项，已评分和真实缺证项保持不变，不能将未完成候选当正式结果。')
    validate(saved['analysis'],evidence,partial=True)
    source_complete=evidence.manifest.get('source_complete',True)
    period=evidence.manifest['period'];options=dict(source_complete=source_complete,expected_items=codes)
    is_month=(period['start'][8:10]=='01' and period['end'][8:10]=='01' and period['start'][:7]!=period['end'][:7])
    calculation=monthly_assessment(saved['items'],period['start'][:10],period['end'][:10],**options) if is_month else weekly(saved['items'],**options)
    index=json.loads((directory/'task-index.json').read_text())
    used={ref['event_id'] for task in saved['analysis']['tasks'] for fact in task['process'] for ref in fact['refs']}
    coverage=dict(frozen_records=len(evidence.allowed),fact_records=len(used),unprocessed_records=len(evidence.allowed)-len(used),
        source_complete=source_complete,all_facts_ready=True,task_package=dict(**index,analyzed_tasks=len(saved['analysis']['tasks']),
        evidence_records=len(used),all_records_indexed=True,all_records_deeply_read=False))
    candidate=dict(version=VERSION,case_id=evidence.manifest['case_id'],period=period,
        items=sorted(saved['items'],key=lambda row:codes.index(row['item_code'])),calculation=calculation,
        summary=args['summary'],limitations=args['limitations'],semantic_validation='not_independently_verified',
        analysis=saved['analysis'])
    value=dict(input_attributions=saved['analysis']['input_attributions'],tasks=saved['analysis']['tasks'],rubric=definition,
        fact_constraints={},fact_reviews=[],
        facts=[dict(limitations=['本报告基于全量任务索引检索与完整过程取证，不代表逐条深读全部原始记录。'])],coverage=coverage)
    report=assemble(directory,candidate,value)
    save(directory/'submitted.json',candidate);save(directory/'validation.json',dict(candidate_sha256=digest(candidate),structural_validation='passed'))
    save(directory/'report.json',report)
    return dict(state='candidate_saved',tasks=len(value['tasks']),calculation=calculation)


def dispatch(directory,operation,args):
    directory=Path(directory);evidence=Evidence(directory)
    try:
        if operation in {'overview','catalog','search','context','record','progress','memory','changes'}:return reading(evidence,operation,args)
        if (directory/'submitted.json').exists():raise ValueError('本次评审已完成，不能重评')
        saved=state(directory,evidence)
        if operation=='restore_task':
            fields(args,('task_id',));text(args['task_id'],80)
            from .task_memory import restore
            return restore(evidence,saved,args['task_id'])
        if operation=='attributions':
            fields(args,('items',));current=save_attributions(directory,evidence,saved,args['items'])
            return dict(saved=len(current['analysis']['input_attributions']),all_control=all_control(evidence,current))
        if operation=='observed_task':return save_observed_task(directory,evidence,saved,args)
        if operation=='withdraw_facts':
            fields(args,('task_id','reason'));text(args['reason'],1000)
            pending=directory/'pending-task-facts.json';rows=json.loads(pending.read_text()) if pending.exists() else {}
            if args['task_id'] not in rows:raise ValueError('没有待撤回的事实')
            save(directory/'fact-withdrawals'/(digest(args)+'.json'),dict(**args,rejected=rows.pop(args['task_id'])))
            save(pending,rows);return dict(state='uncommitted_facts_withdrawn')
        if operation=='task':return save_task(directory,evidence,saved,args)
        if operation=='discard':
            fields(args,('reason',));text(args['reason'],500)
            pending=directory/'task-reading-progress.json'
            save(directory/'context-dispositions'/('discard-'+digest(args)+'.json'),dict(reason=args['reason'],
                contexts=json.loads(pending.read_text()) if pending.exists() else []))
            save(pending,[]);return dict(state='context_disposition_saved')
        if operation=='item':return save_item(directory,evidence,saved,args)
        if operation=='finish':return finish(directory,evidence,saved,args)
        raise ValueError('未知任务评审操作')
    finally:evidence.close()


def main():
    directory=Path(sys.argv[1]);request=json.load(sys.stdin)
    print(json.dumps(dispatch(directory,request['operation'],request['args']),ensure_ascii=False))


if __name__=='__main__':main()
