"""定向修订损坏的任务说明；原候选、事实与已支持复查不重写。"""
import argparse
import copy
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys

from .analysis import array,fields,submit,text
from .execution import audit
from .inventory import save
from .timeline import digest


NOTE='fact-revision-parent.json'


def _read(path):return json.loads(path.read_text())
def _sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def verify(directory):
    for name in (NOTE,'review-inheritance.json'):
        path=directory/name
        if not path.exists():continue
        note=_read(path)
        for source,signature in note['files'].items():
            if not Path(source).is_file() or _sha(Path(source))!=signature:
                raise ValueError('定向修订的原候选、复查或引用回执已改变')
        if name==NOTE:verify(Path(note['parent']))
        else:verify(Path(note['revision']))


def _copy_receipts(source,destination):
    files={}
    for folder in ('reads','exposures'):
        (destination/folder).mkdir(exist_ok=True,mode=0o700)
        for path in (source/folder).glob('*.json'):
            target=destination/folder/('inherited-'+path.name)
            shutil.copyfile(path,target);target.chmod(0o600)
            files[str(path.resolve())]=_sha(path)
    return files


def prepare(parent,review,directory,task_id):
    if (parent/NOTE).exists():raise ValueError('同一事实版本仅修订一次，不能反复修到通过')
    for source in (parent,review):
        if not audit(source)['ready_for_semantic_review']:raise ValueError('事实及复查须完整结束且请求结果已核清')
    original=_read(parent/'submitted.json');checked=_read(review/'submitted.json')
    if original['judgments'] or checked['candidate_sha256']!=digest(original):raise ValueError('须绑定同一事实候选的复查')
    target=next((row for row in checked.get('task_review_fields',[]) if row['task_id']==task_id and row['section']=='limitations'),None)
    if target is None:raise ValueError('未找到明确的限制说明字段复查')
    finding=next(row for row in checked['findings'] if row['target_type']=='task' and row['target_id']==target['target_id'])
    if finding['status'] not in {'revise','uncertain'} or finding['issues']!=['wording']:
        raise ValueError('该入口只修订已经定位的说明格式或措辞问题')
    if directory.exists():raise ValueError('修订目录已存在，禁止覆盖或隐式重发')
    claim=parent/('field-revision-claim-'+digest(target)+'.json')
    try:fd=os.open(claim,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    except FileExistsError:raise ValueError('该字段已经分配一次修订，不能换目录重跑')
    with os.fdopen(fd,'w') as stream:json.dump(dict(directory=str(directory.resolve()),target=target),stream)
    directory.mkdir(parents=True,mode=0o700)
    shutil.copyfile(parent/'manifest.json',directory/'manifest.json');(directory/'manifest.json').chmod(0o600)
    files=_copy_receipts(parent,directory)
    for path in (parent/'submitted.json',parent/'manifest.json',review/'submitted.json',claim):files[str(path.resolve())]=_sha(path)
    save(directory/NOTE,dict(parent=str(parent.resolve()),review=str(review.resolve()),target=target,finding=finding,files=files,
        parent_candidate_sha256=digest(original),review_sha256=digest(checked),
        invalidation=dict(fact_review_targets=[target['target_id']],fact_ids=[],period_judgments=[],
                          regenerate=['fact_review_binding','period_packet','qualification','report']),
        limitation='仅修订任务限制说明，不改目标、过程事实、主体、引文、结果或评分；旧报告保持旧版本。'))
    return _read(directory/NOTE)


def dispatch(directory,operation,args):
    from .evidence import Evidence,MAX_RESULT_BYTES
    verify(directory);note=_read(directory/NOTE);original=_read(Path(note['parent'])/'submitted.json')
    task=next(row for row in original['tasks'] if row['id']==note['target']['task_id'])
    evidence=Evidence(directory)
    try:
        if operation=='read':
            fields(args,());records=[];seen=set()
            for ref in task['goal_refs']+task['outcome_refs']:
                proof=evidence.cite(ref)
                if proof['event_id'] in seen or len(records)>=4 or 'quote' not in proof:continue
                seen.add(proof['event_id']);start=max(0,proof['start']-100)
                records.append(evidence.read(proof['event_id'],start,min(1000,proof['end']-start+200)))
            result=dict(target=note['target'],original=task['limitations'],finding=note['finding'],
                        task_context={key:task[key] for key in ('title','goal','outcome')},records=records,
                        limitation='只修订格式损坏，保留已成立的限制；不能把来源未核对改成不存在，不改其他事实。')
            referenced={ref['event_id'] for ref in task['goal_refs']+task['outcome_refs']+
                        [ref for fact in task['process'] for ref in fact['refs']]}
            result['source_delivery']=[row for row in evidence.coverage()['records'] if row['event_id'] in referenced]
            if len(json.dumps(result,ensure_ascii=False).encode())>MAX_RESULT_BYTES:raise ValueError('单字段修订材料超出有界交付容量')
            save(directory/'reads/field-revision.json',dict(input=dict(case_id=evidence.manifest['case_id'],operation='field_revision',args={}),
                 result=result,result_sha256=digest(result)))
            return result
        if operation!='submit':raise ValueError('未知字段修订操作')
        fields(args,('limitations','reason'));array(args['limitations'],30);text(args['reason'],500)
        for limit in args['limitations']:text(limit)
        receipt=_read(directory/'reads/field-revision.json')
        if digest(receipt['result'])!=receipt['result_sha256'] or not evidence._exposed(receipt['result_sha256']):
            raise ValueError('待修订字段尚未实际进入模型输入')
        candidate=copy.deepcopy(original);changed=next(row for row in candidate['tasks'] if row['id']==task['id'])
        if args['limitations']==changed['limitations']:raise ValueError('字段没有发生修订，保留原问题待核')
        changed['limitations']=args['limitations'];result=submit(candidate,evidence)
        save(directory/'field-revision.json',dict(target=note['target'],reason=args['reason'],
             parent_candidate_sha256=digest(original),candidate_sha256=digest(candidate),invalidation=note['invalidation']))
        return dict(state='revised_candidate_saved',structural_validation=result['structural_validation'],
                    review_required=True,invalidation=note['invalidation'])
    finally:evidence.close()


def prepare_review(revision,directory):
    from .review import packet,read_packet
    verify(revision)
    if not audit(revision)['ready_for_semantic_review']:raise ValueError('修订执行未完整结束，不能复用复查')
    note=_read(revision/NOTE);parent=Path(note['parent']);prior=Path(note['review'])
    original=_read(parent/'submitted.json');current=_read(revision/'submitted.json')
    restored=copy.deepcopy(current)
    task=next(row for row in restored['tasks'] if row['id']==note['target']['task_id'])
    task['limitations']=next(row for row in original['tasks'] if row['id']==task['id'])['limitations']
    if restored!=original:raise ValueError('修订越过限制说明边界，不能继承旧复查')
    if directory.exists():raise ValueError('增量复查目录已存在')
    claim=revision/'field-review-claim.json'
    try:fd=os.open(claim,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    except FileExistsError:raise ValueError('修订字段已分配一次复查，不能换目录重跑')
    with os.fdopen(fd,'w') as stream:json.dump(dict(directory=str(directory.resolve())),stream)
    directory.mkdir(parents=True,mode=0o700,exist_ok=False)
    shutil.copyfile(revision/'manifest.json',directory/'manifest.json');(directory/'manifest.json').chmod(0o600)
    previous=read_packet(prior)
    value=packet(revision,directory,page_size=1,task_fields=True)
    if value['sources']!=previous['sources'] or value['review_targets']!=previous['review_targets']:
        raise ValueError('来源或复查目标变化，不能继承旧意见')
    checked=_read(prior/'submitted.json')
    retained=[row for row in checked['findings'] if (row['target_type'],row['target_id'])!=('task',note['target']['target_id'])]
    files={str(path.resolve()):_sha(path) for path in (prior/'submitted.json',revision/'submitted.json',revision/NOTE,claim)}
    files.update(_copy_receipts(prior,directory))
    save(directory/'review-staged.json',retained)
    save(directory/'review-inheritance.json',dict(revision=str(revision.resolve()),files=files,retained_findings=retained,
        invalidated_targets=[dict(target_type='task',target_id=note['target']['target_id'])],
        limitation='目标和引文不变的原意见逐条继承；只重新审核已修订字段，原执行成本仍在父目录保留。'))
    return dict(retained_targets=len(retained),new_targets=1)


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--scope',type=Path,required=True)
    directory=parser.parse_args().scope;request=json.load(sys.stdin)
    print(json.dumps(dispatch(directory,request['operation'],request['args']),ensure_ascii=False))


if __name__=='__main__':main()
