"""一次定向审定：冻结通过项，保留原候选与意见，不能反复重评直至模型同意。"""
import copy
import hashlib
import json
import os
from pathlib import Path
import shutil

from .analysis import array,fields,text
from .execution import audit
from .inventory import save
from .timeline import digest


def file_sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def primary_refs(value,behavior):
    if 'focuses' in behavior:return behavior['support'][:len(behavior['focuses'])]
    if value['rubric'].get('assessment_unit')!='quality_aspect':raise ValueError('未登记的审定主证据合同')
    facts={row['id']:row for task in value['tasks'] for row in task['process']}
    facts.update({row['id']:row for row in value.get('goal_facts',[])})
    return list({digest(ref):ref for key in behavior['fact_ids'] for ref in facts[key]['refs']}.values())


def bind(directory,value,parent,review_directory,fact_pages):
    from .period import materialize
    previous=json.loads((parent/'period-packet.json').read_text())
    if previous.get('reconsideration'):raise ValueError('本周期已经使用过一次定向审定，不反复修补')
    if digest(previous)!=digest(value):raise ValueError('定向审定须使用相同来源、任务关联和规则，不能借此改版')
    if not value['rubric'].get('action_focus_required') and value['rubric'].get('assessment_unit')!='quality_aspect':
        raise ValueError('定向审定只接受已登记的事实摘句或质量属性合同')
    candidate=json.loads((parent/'submitted.json').read_text());review=json.loads((review_directory/'submitted.json').read_text())
    if not audit(parent)['ready_for_semantic_review'] or not audit(review_directory)['ready_for_semantic_review']:
        raise ValueError('原评审与复查须完整结束且无结果未知请求')
    if candidate['packet_sha256']!=digest(previous) or review['candidate_sha256']!=digest(candidate):raise ValueError('原评审与复查不对应')
    staged=json.loads((parent/'period-staged.json').read_text())
    if digest(list(staged['behaviors'].values()))!=digest(candidate['behaviors']):raise ValueError('原判定与保存状态不符')
    if {row['item_code']:digest(materialize(row,staged['behaviors'])) for row in staged['items']}!={row['item_code']:digest(row) for row in candidate['items']}:
        raise ValueError('原分项与保存状态不符')
    findings=[row for row in review['findings'] if row['status']!='supported']
    if not findings or any(row['target_type'] not in {'judgment','item'} for row in findings):raise ValueError('此入口只处置新增周期判断与分项的争议，事实争议须回到事实层')
    affected=set();by_id=staged['behaviors']
    for row in findings:
        if row['target_type']=='item':affected.add(row['target_id'])
        elif row['target_id'] in by_id:affected.add(by_id[row['target_id']]['item_code'])
        else:raise ValueError('复查引用未知原判定')
    codes={row['item_code'] for row in staged['items']}
    if not affected<=codes:raise ValueError('复查引用未知原分项')
    kept_behaviors={key:row for key,row in staged['behaviors'].items() if row['item_code'] not in affected}
    kept_items=[row for row in staged['items'] if row['item_code'] not in affected]
    metadata=dict(attempt=1,request_limit=min(16,fact_pages+6+2*len(affected)),
        parent_candidate_sha256=digest(candidate),review_sha256=digest(review),affected_items=sorted(affected),findings=findings,
        prior_behaviors=[row for row in candidate['behaviors'] if row['item_code'] in affected],
        prior_items=[row for row in candidate['items'] if row['item_code'] in affected],
        frozen_behaviors={key:digest(row) for key,row in kept_behaviors.items()},
        frozen_items={row['item_code']:digest(row) for row in kept_items},
        limitation='仅一次定向审定；未被采纳的复查分歧仍需保留待核，不以模型多数或反复重评代替来源。')
    files={str(path.resolve()):file_sha(path) for path in [parent/'period-packet.json',parent/'period-staged.json',
        parent/'submitted.json',review_directory/'submitted.json']}
    claim=parent/'reconsideration-claim.json'
    try:fd=os.open(claim,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    except FileExistsError:raise ValueError('原候选已经分配一次定向审定，不能换目录再次启动')
    with os.fdopen(fd,'w') as handle:json.dump(dict(directory=str(directory.resolve()),parent_candidate_sha256=digest(candidate)),handle)
    files[str(claim.resolve())]=file_sha(claim)
    # 已冻结判定沿用真实父阶段读取证明；新增判断另要求本次实际读取，不重复堆入整周原文。
    for folder in ('reads','exposures'):
        (directory/folder).mkdir(exist_ok=True,mode=0o700)
        for source in (parent/folder).glob('*.json'):
            files[str(source.resolve())]=file_sha(source)
            target=directory/folder/('inherited-'+source.name);shutil.copyfile(source,target);target.chmod(0o600)
    save(directory/'reconsideration-parent.json',dict(files=files))
    save(directory/'period-staged.json',dict(version=value['version'],behaviors=copy.deepcopy(kept_behaviors),items=copy.deepcopy(kept_items)))
    value['reconsideration']=metadata


def verify(directory):
    path=directory/'reconsideration-parent.json'
    if not path.exists():return
    for name,signature in json.loads(path.read_text())['files'].items():
        source=Path(name)
        if not source.is_file() or file_sha(source)!=signature:raise ValueError('原候选、复查或审定占用记录已变化，不能继续使用旧审定')


def check_frozen(value,row,kind):
    metadata=value.get('reconsideration')
    if not metadata:return
    key=row['id'] if kind=='behaviors' else row['item_code']
    expected=metadata['frozen_'+kind].get(key)
    if expected and digest(row)!=expected:raise ValueError('已通过的'+('判定' if kind=='behaviors' else '分项')+'在本次审定中冻结，不能重评')
    if kind=='behaviors' and not expected and row['item_code'] not in metadata['affected_items']:
        raise ValueError('定向审定只处理受影响分项，不能搬到已冻结项重新计分')


def read_context(value,evidence):
    metadata=value['reconsideration'];records=[];seen=set()
    for behavior in metadata['prior_behaviors']:
        for ref in primary_refs(value,behavior):
            proof=evidence.cite(ref);key=(proof['event_id'],proof['start'],proof['end'])
            if key in seen:continue
            seen.add(key);records.append(evidence.read(proof['event_id'],proof['start'],min(6000,proof['end']-proof['start'])))
    catalog=[dict(fact,task_id=task['id']) for task in value['tasks'] for fact in task['process']
             if fact['subject'] in {'person_instruction','submitted_material'}]
    return records,[{key:fact[key] for key in ('id','task_id','subject','evidence_stage','text')} for fact in catalog]


def require_current_sources(value,row,evidence):
    metadata=value.get('reconsideration')
    if not metadata or row['id'] in metadata['frozen_behaviors']:return
    current=set()
    for path in (evidence.directory/'exposures').glob('*.json'):
        if path.name.startswith('inherited-'):continue
        proof=json.loads(path.read_text())
        if proof['case_id']==value['case_id']:current.update(proof['result_sha256'])
    delivered=[]
    for path in (evidence.directory/'reads').glob('*.json'):
        if path.name.startswith('inherited-'):continue
        proof=json.loads(path.read_text())
        if digest(proof['result'])!=proof['result_sha256']:raise ValueError('本次审定读取证明摘要不符')
        if proof['result_sha256'] not in current:continue
        delivered.extend([proof['result']] if proof['input']['operation']=='read' else proof['result'].get('records',[]))
    for ref in primary_refs(value,row):
        source=evidence.cite(ref);reached=source['start']
        for start,end in sorted((record['start'],record['end']) for record in delivered if record['event_id']==source['record_alias'] and 'spans' in record):
            if start>reached:break
            reached=max(reached,end)
        if reached<source['end']:raise ValueError('审定新增判断的原文须在本次实际读取，先read_fact_context；不能只依赖父阶段已读证明')


def finish(value,staged,args,evidence):
    metadata=value.get('reconsideration')
    if not metadata:return None
    decisions=args['review_dispositions'];array(decisions,64)
    expected={(row['target_type'],row['target_id']) for row in metadata['findings']};seen=set();result=[]
    originals={row['id']:row for row in metadata['prior_behaviors']}
    available={fact['id'] for task in value['tasks'] for fact in task['process']}|{goal['id'] for goal in value.get('goal_facts',[])}
    for row in decisions:
        fields(row,('target_type','target_id','decision','claim_action','reason','fact_ids'));text(row['reason'],500);array(row['fact_ids'],10)
        key=(row['target_type'],row['target_id'])
        if key not in expected or key in seen or row['decision'] not in {'accepted','retained','unresolved'}:raise ValueError('审定意见须逐项对应原复查，不能遗漏、重复或补造')
        if not row['fact_ids'] or set(row['fact_ids'])-available:raise ValueError('审定须指向本期已交付的实际事实')
        actions={'exclude','revise'} if row['target_type']=='judgment' and row['decision']=='accepted' else {'not_applicable'}
        if row['claim_action'] not in actions:raise ValueError('须区分排除不成立判定、收窄理由及尚未解决的分歧')
        seen.add(key);code=row['target_id'] if row['target_type']=='item' else originals[row['target_id']]['item_code']
        item=next(item for item in staged['items'] if item['item_code']==code)
        if row['decision']!='accepted' and (item['state']!='needs_review' or not item['blocking']):
            raise ValueError('未采纳或未解决的复查分歧须保留needs_review/blocking，不能以一次自辩当作通过')
        if row['claim_action']=='exclude':
            old=originals[row['target_id']]
            old_refs=primary_refs(value,old)
            for behavior in staged['behaviors'].values():
                if behavior['item_code']!=code or behavior['effect']=='unresolved':continue
                new_refs=primary_refs(value,behavior)
                for old_ref in old_refs:
                    a=evidence.cite(old_ref)
                    for new_ref in new_refs:
                        b=evidence.cite(new_ref)
                        if a['event_id']==b['event_id'] and a['start']<b['end'] and b['start']<a['end']:
                            raise ValueError('已采纳原判定不成立的复查，不能再次用同一摘句在原分项作有向评价')
        result.append(dict(row,item_code=code))
    if seen!=expected:raise ValueError('复查意见尚未全部审定')
    return dict(attempt=1,parent_candidate_sha256=metadata['parent_candidate_sha256'],review_sha256=metadata['review_sha256'],
        affected_items=metadata['affected_items'],review_dispositions=result,limitation=metadata['limitation'])
