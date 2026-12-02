"""可替换方案的证据判断；读取和主体校验复用公共服务，分数仅由程序计算。"""
import copy
import json
from pathlib import Path
import sys
from ..plan.contract import identity,number
from ..plan.calculator import calculate
from ..plan.runtime import frozen,rubric
from . import task_agent
from .analysis import fields,text,validate
from .evidence import Evidence
from .inventory import save
from .report import assemble
from .timeline import digest


def checked_observations(plan,saved,code,rows):
    facets=[f['code'] for f in plan['facets'] if f['item']==code]
    tasks={t['id']:t for t in saved['analysis']['tasks']}
    if not isinstance(rows,list) or len(rows)>len(facets)*plan['review']['max_tasks_per_item']:
        raise ValueError('判据数量超出方案上限')
    if not rows and tasks:raise ValueError('已有任务，不能以空判断跳过分项')
    grouped={};result=[]
    for row in rows:
        fields(row,('task_id','facet_code','state','level','reason','fact_ids','context_fact_ids','evidence_state','evidence_note','limitations'))
        task=tasks.get(row['task_id'])
        if task is None or row['facet_code'] not in facets:raise ValueError('任务或本项判据未登记')
        text(row['reason'],2000);text(row['evidence_note'],2000)
        if row['evidence_state'] not in {'sufficient','partial','insufficient'}:raise ValueError('证据状态未登记')
        if not isinstance(row['limitations'],list) or len(row['limitations'])>8:raise ValueError('限制说明无效')
        for note in row['limitations']:text(note,1000)
        facts={f['id']:f for f in task['process']}
        for key in ('fact_ids','context_fact_ids'):
            if not isinstance(row[key],list) or len(row[key])>8 or any(i not in facts for i in row[key]):
                raise ValueError('只能引用同任务已保存事实')
        primary=[facts[i] for i in row['fact_ids']]
        if row['state']=='scored' and (not primary or not any(f['subject']=='person_instruction' and f['evidence_stage'] not in {'background','unresolved'} for f in primary)):
            raise ValueError('已评分判断缺少可归于本人行为的事实')
        grouped.setdefault(task['id'],[]).append(row['facet_code'])
        result.append(dict(row,task_title=task['title'],case_ids=[],responsibility=None,
            refs=[r for key in ('fact_ids','context_fact_ids') for i in row[key] for r in facts[i]['refs']],
            level_name=next((l['name'] for l in plan['levels'] if l['id']==row['level']),None),
            score=next((l['score'] for l in plan['levels'] if l['id']==row['level']),None)))
    if any(sorted(values)!=sorted(facets) for values in grouped.values()):raise ValueError('每个代表任务须处置本项全部判据，不能遗漏或重复')
    calculate(plan,result)
    return result


def rule_page(directory,evidence,cursor):
    if type(cursor) is not int or cursor<0 or cursor%5000:raise ValueError('方案页游标无效')
    plan=frozen(directory);content=json.dumps(plan,ensure_ascii=False,indent=2)
    if cursor>=len(content):raise ValueError('方案页超出范围')
    result=dict(plan_sha256=digest(plan),cursor=cursor,text=content[cursor:cursor+5000],next_cursor=cursor+5000 if cursor+5000<len(content) else None)
    save(directory/'reads'/f'plan-rules-{cursor}.json',dict(input=dict(case_id=evidence.manifest['case_id'],operation='plan_rules',args=dict(cursor=cursor)),result=result,result_sha256=digest(result)))
    return result


def require_rules(directory,evidence):
    plan=frozen(directory);content=json.dumps(plan,ensure_ascii=False,indent=2)
    for cursor in range(0,len(content),5000):
        path=directory/'reads'/f'plan-rules-{cursor}.json'
        if not path.exists():raise ValueError('请先read_plan_rules逐页读取完整冻结方案，不能跳过判据')
        row=json.loads(path.read_text())
        if row['result']['text']!=content[cursor:cursor+5000] or row['result']['plan_sha256']!=digest(plan) or row['result_sha256']!=digest(row['result']) or not evidence._exposed(row['result_sha256']):raise ValueError('方案阅读回执未完整交付给模型')


def save_item(directory,evidence,saved,args):
    fields(args,('item_code','observations'));plan=frozen(directory);code=args['item_code']
    if evidence.allowed:require_rules(directory,evidence)
    definition=next((i for i in plan['items'] if i['code']==code),None)
    if definition is None or any(i['item_code']==code for i in saved['items']):raise ValueError('分项未知或已经冻结')
    rows=checked_observations(plan,saved,code,args['observations'])
    if not rows and len(evidence.allowed) and not task_agent.all_control(evidence,saved) and len(task_agent.search_proofs(evidence,code))<2:
        raise ValueError('整项缺证前须两组实际已读检索，不把未读取当作缺证')
    result=calculate(plan,rows);item=next(i for i in result['items'] if i['code']==code)
    definitions={f['code']:f for f in plan['facets']}
    facets=[dict(f,name=definitions[f['code']]['name'],criterion=definitions[f['code']]['criterion'],minimum=None,maximum=None) for f in result['facets'] if f['item']==code]
    value=dict(item_code=code,dimension_code=definition['dimension'],state='scored' if item['score'] is not None else 'unobservable',
        score=float(item['score']) if item['score'] is not None else None,necessary_gap=item['necessary_gap'],blocking=False,
        summary=f"已保存{len(rows)}条任务判据判断。",band_reason='按本方案声明的任务、判据、子项权重及缺口政策计算。',
        adjacent_band_reason=None,assessments=[],linked_items=[],limitations=[],
        quality_score=dict(version=identity(plan),exact=item['exact'],score=item['score'],level_scores={str(l['id']):float(number(l['score'])) for l in plan['levels']},facets=facets,observations=rows))
    current=copy.deepcopy(saved);current['items'].append(value);save(directory/'task-agent-staged.json',current)
    return dict(saved=code,score=item['score'],remaining=[i['code'] for i in plan['items'] if i['code'] not in {r['item_code'] for r in current['items']}])


def finish(directory,evidence,saved,args):
    fields(args,('summary','limitations'));text(args['summary'],10000);plan=frozen(directory)
    if {i['item_code'] for i in saved['items']}!={i['code'] for i in plan['items']}:raise ValueError('方案分项尚未全部完成')
    pending=directory/'pending-task-facts.json'
    if pending.exists() and json.loads(pending.read_text()):raise ValueError('仍有退回事实未处置')
    validate(saved['analysis'],evidence,partial=True)
    period=evidence.manifest['period'];observations=[r for i in saved['items'] for r in i['quality_score']['observations']]
    result=calculate(plan,observations,source_complete=evidence.manifest.get('source_complete',True),is_month=period['start'][8:10]=='01' and period['end'][8:10]=='01')
    used={ref['event_id'] for t in saved['analysis']['tasks'] for f in t['process'] for ref in f['refs']}
    index=json.loads((directory/'task-index.json').read_text())
    value=dict(input_attributions=saved['analysis']['input_attributions'],tasks=saved['analysis']['tasks'],rubric=rubric(plan),facts=[dict(limitations=[])],
        coverage=dict(frozen_records=len(evidence.allowed),fact_records=len(used),unprocessed_records=len(evidence.allowed)-len(used),source_complete=evidence.manifest.get('source_complete',True),all_facts_ready=True,
        task_package=dict(**index,analyzed_tasks=len(saved['analysis']['tasks']),evidence_records=len(used),all_records_indexed=True,all_records_deeply_read=False)))
    candidate=dict(version=identity(plan),case_id=evidence.manifest['case_id'],period=period,items=saved['items'],calculation=result['calculation'],summary=args['summary'],limitations=args['limitations'],analysis=saved['analysis'],semantic_validation='not_independently_verified')
    report=assemble(directory,candidate,value)
    report['dimension_names']={d['code']:d['name'] for d in plan['dimensions']}
    report['scheme']=dict(id=plan['id'],version=plan['version'],name=plan['name'],sha256=digest(plan))
    report['sha256']=digest({k:v for k,v in report.items() if k!='sha256'})
    save(directory/'submitted.json',candidate);save(directory/'validation.json',dict(candidate_sha256=digest(candidate)));save(directory/'report.json',report)
    return dict(state='candidate_saved',calculation=result['calculation'])


def dispatch(directory,operation,args):
    directory=Path(directory);frozen(directory)
    if operation in {'item','finish','quality_item','quality_finish'}:raise ValueError('方案路径禁止旧规则评分或跨方案事实缓存')
    if operation not in {'plan_item','plan_finish','plan_rules'}:return task_agent.dispatch(directory,operation,args)
    evidence=Evidence(directory)
    try:
        if operation=='plan_rules':
            fields(args,('cursor',));return rule_page(directory,evidence,args['cursor'])
        if (directory/'submitted.json').exists():raise ValueError('本方案候选已冻结')
        saved=task_agent.state(directory,evidence)
        return save_item(directory,evidence,saved,args) if operation=='plan_item' else finish(directory,evidence,saved,args)
    finally:evidence.close()


if __name__=='__main__':
    request=json.load(sys.stdin);print(json.dumps(dispatch(Path(sys.argv[1]),request['operation'],request['args']),ensure_ascii=False))
