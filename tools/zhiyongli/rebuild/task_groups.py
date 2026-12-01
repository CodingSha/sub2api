"""合并有明确连续依据的任务片段，保留每条事实与原始来源，不让来源分区增加任务次数。"""
import argparse
import copy
import json
from pathlib import Path
import shutil
import sys

from .analysis import array,fields,text,validate
from .evidence import Evidence,MAX_RESULT_BYTES
from .execution import audit
from .inventory import save
from .timeline import digest

VERSION='zhiyongli-task-groups-20261128.1'


def prepare(scope,parents,directory):
    evidence=Evidence(scope);tasks=[];sources={};source_facts=[];seen=set()
    try:
        for index,parent in enumerate(parents,1):
            if not audit(parent)['ready_for_semantic_review']:raise ValueError('任务关联只接收已完整结束的事实候选')
            candidate=json.loads((parent/'submitted.json').read_text());original=Evidence(parent)
            try:
                validate(candidate,original)
                if candidate['judgments']:raise ValueError('事实层不能提前评分')
                ids=set(original.allowed)
                if ids&seen or not ids<=set(evidence.allowed) or original.manifest['timeline']!=evidence.manifest['timeline']:
                    raise ValueError('任务来源越界或重复')
                if original.manifest.get('interaction_policy')!=evidence.manifest.get('interaction_policy'):
                    raise ValueError('任务关联的人机问答来源合同不一致')
                seen|=ids;source_facts.append(dict(directory=str(parent.resolve()),sha256=digest(candidate)))
                for task in candidate['tasks']:
                    refs=[]
                    for ref in task['goal_refs']:
                        proof=original.cite(ref);source_id='c'+str(len(sources)+1)
                        sources[source_id]=dict(task_key='f'+str(index)+':'+task['id'],quote=proof.get('quote'),proof=proof)
                        refs.append(source_id)
                    tasks.append(dict(key='f'+str(index)+':'+task['id'],title=task['title'],goal=task['goal'],
                        goal_state=task['goal_state'],outcome=task['outcome'],source_ids=refs))
            finally:original.close()
        if seen!=set(evidence.allowed):raise ValueError('来源单元尚未覆盖冻结周期，不能把局部关联当成全期')
        if len(tasks)>32:raise ValueError('任务关联目录超过32条，需要先分区')
        value=dict(version=VERSION,case_id=evidence.manifest['case_id'],tasks=tasks,sources=sources,source_facts=source_facts,
            limitation='只组织目标连续性，不重写事实、不判分；同一要求被标题生成或客户端包装再次携带，不增加本人行为次数。')
        directory.mkdir(parents=True,exist_ok=False,mode=0o700);shutil.copyfile(scope/'manifest.json',directory/'manifest.json')
        save(directory/'task-groups-packet.json',value);save(directory/'task-groups-packet-sha.json',dict(sha256=digest(value)))
        return value
    finally:evidence.close()


def packet(directory):
    value=json.loads((directory/'task-groups-packet.json').read_text())
    if digest(value)!=json.loads((directory/'task-groups-packet-sha.json').read_text())['sha256']:
        raise ValueError('任务关联材料摘要不符')
    for row in value['source_facts']:
        if digest(json.loads((Path(row['directory'])/'submitted.json').read_text()))!=row['sha256']:
            raise ValueError('原事实已变化，不能复用旧任务关联')
    return value


def dispatch(directory,operation,args):
    value=packet(directory)
    if operation=='read':
        fields(args,());public={k:v for k,v in value.items() if k!='source_facts'}
        public['sources']={key:{k:v for k,v in row.items() if k!='proof'} for key,row in value['sources'].items()}
        if len(json.dumps(public,ensure_ascii=False).encode())>MAX_RESULT_BYTES:raise ValueError('任务关联目录超过交付容量，须分区')
        save(directory/'reads/task-groups.json',dict(input=dict(case_id=value['case_id'],operation='task_groups',args={}),result=public,result_sha256=digest(public)))
        return public
    evidence=Evidence(directory)
    try:
        proof=json.loads((directory/'reads/task-groups.json').read_text())
        if digest(proof['result'])!=proof['result_sha256'] or not evidence._exposed(proof['result_sha256']):raise ValueError('任务目录尚未实际进入模型输入')
    finally:evidence.close()
    if (directory/'submitted.json').exists():raise ValueError('任务关联已经完成')
    path=directory/'task-groups-staged.json';groups=json.loads(path.read_text()) if path.exists() else []
    known={row['key'] for row in value['tasks']};used={key for group in groups for key in group['task_ids']}
    if operation=='save':
        fields(args,('task_ids','representative_task_id','status','reason','source_ids'));array(args['task_ids'],32);array(args['source_ids'],32);text(args['reason'],400)
        keys=args['task_ids']
        if not keys or len(set(keys))!=len(keys) or set(keys)-known or set(keys)&used:raise ValueError('任务片段须非空且各归一组，不能重复或越界')
        if args['representative_task_id'] not in keys or args['status'] not in {'supported','uncertain'}:raise ValueError('代表任务或关联状态无效')
        if not args['source_ids'] or any(key not in value['sources'] or value['sources'][key]['task_key'] not in keys for key in args['source_ids']):
            raise ValueError('关联须引用本组实际目标来源')
        if len(keys)>1 and any(not any(value['sources'][source]['task_key']==key for source in args['source_ids']) for key in keys):
            raise ValueError('合并须分别引用每个被关联片段的决定性原文')
        groups.append(args);save(path,groups)
        return dict(saved=args['representative_task_id'],remaining_tasks=sorted(known-used-set(keys)))
    if operation!='finish':raise ValueError('未知任务关联操作')
    fields(args,('limitations',));array(args['limitations'],20)
    if used!=known:raise ValueError('任务片段尚未逐项处置')
    result=dict(version=VERSION,case_id=value['case_id'],packet_sha256=digest(value),groups=groups,limitations=args['limitations'])
    save(directory/'submitted.json',result);return dict(state='candidate_saved',groups=len(groups),uncertain=sum(g['status']=='uncertain' for g in groups))


def apply_groups(directory,parents,tasks,goal_facts,constraints,facts):
    value=packet(directory);result=json.loads((directory/'submitted.json').read_text())
    expected=[dict(directory=str(parent.resolve()),sha256=digest(json.loads((parent/'submitted.json').read_text()))) for parent in parents]
    if value['source_facts']!=expected or result['packet_sha256']!=digest(value) or not audit(directory)['ready_for_semantic_review']:
        raise ValueError('任务关联不对应本次事实或尚未完整结束')
    if any(group['status']!='supported' for group in result['groups']):raise ValueError('跨单元目标关联仍待核，不能生成完整周期候选')
    original={task['id']:task for task in tasks}
    if {key for group in result['groups'] for key in group['task_ids']}!=set(original):raise ValueError('任务关联有遗漏或越界')
    merged=[];new_goals=[]
    def unique(rows):return list({digest(row):row for row in rows}.values())
    for group in result['groups']:
        selected=[original[key] for key in group['task_ids']];representative=group['representative_task_id']
        task=copy.deepcopy(original[representative]);task['process']=[fact for row in selected for fact in row['process']]
        task['goal_refs']=unique([ref for row in selected for ref in row['goal_refs']])
        task['outcome']=selected[0]['outcome'] if len(selected)==1 else '；'.join(
            '记录片段'+str(index+1)+'：'+row['outcome'] for index,row in enumerate(selected))
        task['outcome_refs']=unique([ref for row in selected for ref in row['outcome_refs']])
        task['limitations']=list(dict.fromkeys((('记录片段'+str(index+1)+'：') if len(selected)>1 else '')+note
            for index,row in enumerate(selected) for note in row['limitations']));merged.append(task)
        if len(task['process'])>100 or len(task['goal_refs'])>20 or len(task['outcome_refs'])>20:
            raise ValueError('合并目标超过当前事实合同容量，须保留分片并扩展关联读取，不能删减事实来通过')
        selected_goals=[goal for goal in goal_facts if goal['task_id'] in group['task_ids']]
        rep_goal=next((goal for goal in selected_goals if goal['task_id']==representative),None)
        if rep_goal:
            new_goals.append(dict(rep_goal,refs=unique([ref for goal in selected_goals for ref in goal['refs']])))
            if representative in constraints:
                constraints[representative]=dict(constraints[representative],blocked=any(constraints.get(goal['id'],{}).get('blocked') for goal in selected_goals))
    # 一个合并事实分区避免同一目标在多页目录出现不同标题；原事实编号和原文引用保持不变。
    joined=dict(batch_id='joined',case_id=value['case_id'],tasks=merged,goal_facts=new_goals,fact_constraints=constraints,
        input_attributions=[row for batch in facts for row in batch['input_attributions']],
        records=unique([row for batch in facts for row in batch['records']]),
        limitations=list(dict.fromkeys(note for batch in facts for note in batch['limitations'])))
    return merged,new_goals,[joined],dict(case_id=value['case_id'],plan_sha256=digest(result),groups=result['groups'],limitations=result['limitations'])


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--scope',type=Path,required=True)
    directory=parser.parse_args().scope;request=json.load(sys.stdin)
    print(json.dumps(dispatch(directory,request['operation'],request['args']),ensure_ascii=False))


if __name__=='__main__':main()
