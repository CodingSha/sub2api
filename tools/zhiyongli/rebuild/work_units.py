"""依据已完成的输入归属规划有界来源单元；来源单元不等于任务或计分次数。"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import sys

from .analysis import array,fields,text,validate
from .evidence import Evidence,MAX_RESULT_BYTES,freeze_records
from .execution import audit
from .inventory import save
from .timeline import digest

VERSION='zhiyongli-source-units-20261128.1'


def prepare(parent,directory):
    ledger=audit(parent)
    if ledger['unknown_requests'] or ledger['issues'] or (parent/'review-required.json').exists():
        raise ValueError('父阶段请求未核清或存在业务待复核，不能转换为已完成归属')
    staged=json.loads((parent/'staged.json').read_text());value=staged['value']
    evidence=Evidence(parent)
    try:
        validate(value,evidence,partial=True)
        expected={alias for alias in evidence.aliases if evidence._header(evidence._row(alias))['requires_input_attribution']}
        if {row['event_id'] for row in value['input_attributions']}!=expected:
            raise ValueError('仅在全部候选输入归属已保存时规划来源单元；事实阶段仍可未完成')
        groups={};by_event={}
        for alias,event_id in evidence.aliases.items():
            row=evidence._row(alias)
            key=('session',row['session_id']) if row['session_id'] is not None else ('request',row['request_row'])
            if key not in groups:groups[key]=dict(id='g'+str(len(groups)+1),relation=key[0],event_ids=[],input_ids=[])
            group=groups[key];group['event_ids'].append(event_id);by_event[alias]=group['id']
            if alias in expected:group['input_ids'].append(alias)
        if len(groups)>32:raise ValueError('来源组超过本阶段32组上限，须先分区，不能启动整周长会话')
        inputs=[];proofs={}
        for row in value['input_attributions']:
            refs=[]
            for ref in row['refs']:
                proof=evidence.cite(ref);key=digest(proof);proofs[key]=proof
                refs.append(dict(source_id=key,record_id=row['event_id'],quote=proof.get('quote'),observation=ref.get('observation')))
            inputs.append(dict(event_id=row['event_id'],group_id=by_event[row['event_id']],kind=row['kind'],reason=row['reason'],refs=refs))
        packet=dict(version=VERSION,case_id=evidence.manifest['case_id'],parent=str(parent.resolve()),
            parent_sha256=hashlib.sha256((parent/'staged.json').read_bytes()).hexdigest(),
            parent_native_state=ledger['native_state'],parent_cumulative_requests=ledger['cumulative_requests'],
            source_groups=list(groups.values()),inputs=inputs,source_proofs=proofs,
            limitation='输入归属已保存，不代表事实整理完整或语义验收通过；同会话只作来源边界，单元内仍可有多个任务。')
        directory.mkdir(parents=True,exist_ok=False,mode=0o700)
        shutil.copyfile(parent/'manifest.json',directory/'manifest.json')
        save(directory/'units-packet.json',packet);save(directory/'units-packet-sha.json',dict(sha256=digest(packet)))
        return packet
    finally:evidence.close()


def packet(directory):
    value=json.loads((directory/'units-packet.json').read_text())
    if digest(value)!=json.loads((directory/'units-packet-sha.json').read_text())['sha256']:
        raise ValueError('来源单元材料摘要不符')
    if hashlib.sha256((Path(value['parent'])/'staged.json').read_bytes()).hexdigest()!=value['parent_sha256']:
        raise ValueError('父阶段输入归属已变化，不能复用旧规划')
    return value


def dispatch(directory,operation,args):
    value=packet(directory)
    if operation=='read':
        fields(args,())
        public={k:v for k,v in value.items() if k not in {'source_proofs','parent','parent_sha256'}}
        public['source_groups']=[{**{k:v for k,v in group.items() if k!='event_ids'},'records':len(group['event_ids'])} for group in value['source_groups']]
        if len(json.dumps(public,ensure_ascii=False).encode())>MAX_RESULT_BYTES:raise ValueError('单元目录超过交付容量，须先分区')
        save(directory/'reads/units.json',dict(input=dict(case_id=value['case_id'],operation='source_units',args={}),result=public,result_sha256=digest(public)))
        return public
    evidence=Evidence(directory)
    try:
        proof=json.loads((directory/'reads/units.json').read_text())
        if digest(proof['result'])!=proof['result_sha256'] or not evidence._exposed(proof['result_sha256']):
            raise ValueError('来源单元目录尚未实际进入模型输入')
    finally:evidence.close()
    if (directory/'submitted.json').exists():raise ValueError('规划已完成，修订另建版本')
    path=directory/'units-staged.json';units=json.loads(path.read_text()) if path.exists() else []
    if operation=='save':
        fields(args,('id','title','source_group_ids','reason','input_refs'));text(args['id'],40);text(args['title'],200);text(args['reason'],400)
        if not re.fullmatch(r'[a-z][a-z0-9_-]{0,39}',args['id']):raise ValueError('单元编号须为短小写字母数字标识')
        array(args['source_group_ids'],32);array(args['input_refs'],4)
        known={g['id'] for g in value['source_groups']};selected=args['source_group_ids']
        used={key for unit in units for key in unit['source_group_ids']}
        if not selected or len(set(selected))!=len(selected) or set(selected)-known or set(selected)&used:
            raise ValueError('来源组须非空、已登记且唯一归属；不能重复、拆散同一来源组或遗漏后假称完成')
        if any(unit['id']==args['id'] for unit in units):raise ValueError('单元编号已保存')
        input_groups={row['event_id']:row['group_id'] for row in value['inputs']}
        if any(input_groups.get(key) not in selected for key in args['input_refs']):raise ValueError('关联理由须引用所选组内的真实输入')
        if any(g['input_ids'] for g in value['source_groups'] if g['id'] in selected) and not args['input_refs']:
            raise ValueError('含候选输入的单元须引用决定性输入')
        units.append(args);save(path,units)
        return dict(saved=args['id'],remaining_groups=sorted(known-used-set(selected)))
    if operation!='finish':raise ValueError('未知来源单元操作')
    fields(args,('limitations',));array(args['limitations'],20)
    if {key for unit in units for key in unit['source_group_ids']}!={g['id'] for g in value['source_groups']}:
        raise ValueError('尚有来源组未处置')
    result=dict(version=VERSION,case_id=value['case_id'],packet_sha256=digest(value),units=units,limitations=args['limitations'],
                status='source_units_candidate',not_task_count=True)
    save(directory/'submitted.json',result)
    return dict(state='candidate_saved',units=len(units),not_task_count=True)


def materialize(directory,output):
    value=packet(directory);result=json.loads((directory/'submitted.json').read_text())
    if result['packet_sha256']!=digest(value) or not audit(directory)['ready_for_semantic_review']:
        raise ValueError('单元规划未完整结束或来源摘要不符')
    manifest=json.loads((directory/'manifest.json').read_text());groups={g['id']:g for g in value['source_groups']};created=[]
    output.mkdir(parents=True,mode=0o700)
    for unit in result['units']:
        selected={event for key in unit['source_group_ids'] for event in groups[key]['event_ids']}
        records=[row['event_id'] for row in manifest['records'] if row['event_id'] in selected]
        target=output/unit['id'];frozen=freeze_records(Path(manifest['timeline']),target,manifest['user_id'],records,
            interaction_policy=manifest.get('interaction_policy'))
        if {row['event_id'] for row in frozen['records']}!=selected:raise ValueError('冻结单元增加了未选来源，须保留待核，不能扩大或重复覆盖')
        save(target/'source-unit.json',dict(unit=unit,parent_case_id=manifest['case_id'],plan_sha256=digest(result),
            limitation='来源组织单元，不是已认定任务；原阶段和失败保留，不继承为完整事实或成绩。'))
        created.append(dict(id=unit['id'],records=len(records),inputs=sum(len(groups[key]['input_ids']) for key in unit['source_group_ids'])))
    return created


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--scope',type=Path,required=True)
    directory=parser.parse_args().scope;request=json.load(sys.stdin)
    print(json.dumps(dispatch(directory,request['operation'],request['args']),ensure_ascii=False))


if __name__=='__main__':main()
