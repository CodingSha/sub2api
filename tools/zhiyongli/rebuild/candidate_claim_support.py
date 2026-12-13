"""原文断言支持研究：不交付旧事实解释或等级，不改分，不进入生产。"""
from copy import deepcopy
import json
from pathlib import Path
import shutil
import sys

from . import candidate_protocol as protocol, candidate_wire, candidate_record_search
from .analysis import fields,text
from .candidate_review import missing_sources
from .candidate_source_context import requirements as source_context
from .evidence import Evidence
from .execution import audit
from .inventory import save,file_fingerprint
from .timeline import digest


PACKET='candidate-claim-input.json'
STAGED='candidate-claims.json'
CLAIM_FIELDS=('id','claim','artifact_refs','goal_relation','goal_reason','goal_refs','support_relation','source_refs','scope_status','scope_refs','explanation','limitations')


def prepare(parent, budget_parent, directory, task_id, *, program_fixture=False):
    from .candidate_run import validate_output
    parent,budget_parent,directory=[Path(p).resolve() for p in (parent,budget_parent,directory)]
    if type(program_fixture) is not bool:raise ValueError('程序夹具须显式声明')
    validate_output(directory,parent,budget_parent)
    manifest=protocol.load(parent/'manifest.json');saved=protocol.load(parent/'task-agent-staged.json')
    if not program_fixture:
        from .candidate_resolution import parent_marker
        report=protocol.load(parent/'report.json');parent_marker(parent,report)
        submitted=protocol.load(parent/'submitted.json')
        if (submitted['analysis']!=saved['analysis'] or submitted['items']!=saved['items']
                or report['source']['candidate_sha256']!=digest(submitted)
                or any((folder/name).exists() for folder in (parent,budget_parent)
                       for name in ('program-only.json','finish-replay.json','derived-period.json'))):
            raise ValueError('断言研究须绑定原始模型候选，不接受改写事实或程序替身')
    task=next((t for t in saved['analysis']['tasks'] if t['id']==task_id),None)
    if task is None:raise ValueError('断言核查须指向原已存任务')
    ledger=audit(budget_parent,persist=False)
    if not program_fixture and (not ledger['ready_for_semantic_review'] or ledger['cumulative_requests']>=100):
        raise ValueError('断言研究须继承已完成原执行与未耗尽的100次预算')
    reservation=budget_parent.parent/('claim-support-'+digest(str(budget_parent))+'.json')
    if not program_fixture and reservation.exists():raise ValueError('该原件已登记一次断言研究，不重复直到支持某个结论')
    evidence=Evidence(parent)
    try:
        goals=[];artifacts=[]
        personal={a['event_id'] for a in saved['analysis']['input_attributions'] if a['kind'] in {'person_instruction','mixed'}}
        for ref in task['goal_refs']:
            proof=evidence.cite(ref)
            if not proof.get('quote'):raise ValueError('实际问题须有原文，不能只按任务摘要核查')
            if not {ref['event_id'],proof['event_id'],proof['record_alias']}.intersection(personal):raise ValueError('断言核查目标须是已核本人实际输入')
            goals.append(dict(event_id=proof['record_alias'],start=proof['start'],end=proof['end']))
        for ref in task['outcome_refs']:
            proof=evidence.cite(ref);row=evidence._row(ref['event_id'])
            if evidence._header(row)['restricted']:raise ValueError('内部推理不能作为待核答复')
            artifacts.append(dict(event_id=proof['record_alias'],start=0,end=row['chars']))
        if not goals or not artifacts:raise ValueError('断言核查须有实际问题和可读答复')
        sources=[alias for alias in evidence.reverse.values() if alias not in {w['event_id'] for w in artifacts}
                 and evidence._row(alias)['kind']=='tool_result' and not evidence._header(evidence._row(alias))['restricted']]
    finally:evidence.close()
    directory.mkdir(mode=0o700)
    for name in ('manifest.json','task-index.json','task-index.sqlite'):shutil.copyfile(parent/name,directory/name)
    protocol.initialize(directory)
    shutil.copyfile(budget_parent/'execution-policy.json',directory/'execution-policy.json')
    save(directory/'execution-budget.json',dict(case_id=manifest['case_id'],phase='candidate_claim_support',max_requests=100))
    save(directory/'resume-parent.json',dict(directory=str(budget_parent),files={name:file_fingerprint(budget_parent/name)['sha256'] for name in ('run-state.json','execution-policy.json')},cumulative_requests=ledger['cumulative_requests']))
    paths=[parent/'manifest.json',parent/'task-agent-staged.json',parent/'report.json',budget_parent/'submitted.json',budget_parent/'run-state.json']
    packet=dict(version='zhiyongli-claim-support-20261208.1',parent=str(parent),budget_parent=str(budget_parent),task_id=task_id,
        case_id=manifest['case_id'],goal_windows=goals,artifact_windows=list({digest(w):w for w in artifacts}.values()),
        source_aliases=sources,inherited_requests=ledger['cumulative_requests'],parent_files={str(p):file_fingerprint(p)['sha256'] for p in paths},
        directory=str(directory),reservation=str(reservation) if not program_fixture else None,production_import_allowed=False)
    packet['sha256']=digest(packet);save(directory/PACKET,packet)
    if program_fixture:save(directory/'program-only.json',dict(reason='断言核查的显式程序夹具，不是模型语义证明'))
    else:
        import os
        with os.fdopen(os.open(reservation,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),'w') as h:json.dump(dict(directory=str(directory),packet_sha256=packet['sha256']),h)
    return packet


def inputs(directory):
    protocol.verify(directory);p=protocol.load(directory/PACKET)
    if p['sha256']!=digest({k:v for k,v in p.items() if k!='sha256'}):raise ValueError('断言研究输入已改变')
    if p['directory']!=str(directory.resolve()):raise ValueError('断言研究不支持复制成新会话或重新登记')
    if p['reservation'] and protocol.load(Path(p['reservation']))!=dict(directory=p['directory'],packet_sha256=p['sha256']):raise ValueError('断言研究单次登记不符')
    if any(file_fingerprint(Path(path))['sha256']!=sha for path,sha in p['parent_files'].items()):raise ValueError('断言研究的原件已改变')
    return p


def refs(evidence,values,allowed,windows=None):
    if not isinstance(values,list) or len(values)>3:raise ValueError('每组依据最多三条原文引用')
    required=[]
    for ref in values:
        proof=evidence.cite(ref)
        if proof['record_alias'] not in allowed or not proof.get('quote','').strip():raise ValueError('断言依据不属于相应问题、答复或来源正文')
        if windows is not None and not any(w['event_id']==proof['record_alias'] and w['start']<=proof['start'] and proof['end']<=w['end'] for w in windows):raise ValueError('目标引用跨出了本次实际问题原文范围')
        required.append(dict(event_id=proof['record_alias'],start=proof['start'],end=proof['end']))
    if missing_sources(evidence,[*required,*source_context(evidence,values)]):raise ValueError('断言引用及所在标题尚未在本会话实际交付')


def dispatch(directory,operation,args):
    directory=Path(directory);p=inputs(directory)
    if (directory/'submitted.json').exists():raise ValueError('断言研究已冻结，不重写旧结论')
    evidence=Evidence(directory)
    try:
        required=[*p['goal_windows'],*p['artifact_windows']]
        if operation=='material':
            fields(args,('cursor',));cursor=args['cursor']
            pieces=[dict(event_id=w['event_id'],start=start,end=min(w['end'],start+1000)) for w in required for start in range(w['start'],w['end'],1000)]
            if type(cursor) is not int or not 0<=cursor<=len(pieces):raise ValueError('断言原文游标无效')
            records=[];index=cursor
            for w in pieces[cursor:]:
                record=evidence.read(w['event_id'],w['start'],w['end']-w['start'])
                view=dict(records=records+[record],source_catalog=[dict(event_id=a,chars=evidence._row(a)['chars']) for a in p['source_aliases']])
                if len(json.dumps(candidate_wire.encode(view),ensure_ascii=False).encode())>22000:break
                records.append(record);index+=1
            if not records and cursor<len(pieces):raise ValueError('断言原文单段超出容量')
            return protocol.record_read(directory,evidence,'claim_material',args,dict(records=records,
                next_cursor=index if index<len(pieces) else None,source_catalog=[dict(event_id=a,chars=evidence._row(a)['chars']) for a in p['source_aliases']],
                limitation='只交付实际问题、答复与来源目录，不交付旧事实解释、质量判断或等级。目录不代表已读或可信。'))
        if operation=='search':return candidate_record_search.dispatch(directory,evidence,args)
        if operation=='read':return protocol.record_read(directory,evidence,'claim_read',args,dict(records=[evidence.read(**args)]))
        saved=protocol.load(directory/STAGED) if (directory/STAGED).exists() else {}
        if operation=='claim':
            fields(args,CLAIM_FIELDS)
            for key,maximum in [('id',80),('claim',700),('goal_reason',700),('explanation',700)]:text(args[key],maximum)
            if args['goal_relation'] not in {'necessary','incidental','uncertain'} or args['support_relation'] not in {'direct','bounded_inference','contradiction','unresolved'} or args['scope_status'] not in {'matched','mismatched','unresolved'}:raise ValueError('断言需要、支持关系或范围状态未登记')
            if missing_sources(evidence,required):raise ValueError('先完整读取实际问题和答复，再判断必要断言')
            if not args['artifact_refs'] or not args['goal_refs']:raise ValueError('断言须同时定位答复和实际目标')
            refs(evidence,args['artifact_refs'],{w['event_id'] for w in p['artifact_windows']})
            refs(evidence,args['goal_refs'],{w['event_id'] for w in p['goal_windows']},p['goal_windows'])
            for key in ('source_refs','scope_refs'):refs(evidence,args[key],set(p['source_aliases']))
            if args['support_relation']!='unresolved' and not args['source_refs']:raise ValueError('已支持或已反证须有独立于答复的来源，未找到不证明为假')
            if args['scope_status']!='unresolved' and not args['scope_refs']:raise ValueError('已确定范围关系须有实际来源，不按型号字面相近推断')
            if not isinstance(args['limitations'],list) or len(args['limitations'])>3:raise ValueError('最多三条相关限制')
            for note in args['limitations']:text(note,400)
            key=args['id'];row=dict(deepcopy(args),input_sha256=digest(args),judgment_context_id=digest(str(directory.resolve())))
            if key in saved and saved[key]!=row:raise ValueError('断言核查已保存，不覆盖或重复直到支持某结论')
            saved[key]=row;save(directory/STAGED,saved)
            return dict(saved=key,claims=len(saved),production_import_allowed=False)
        if operation=='finish':
            fields(args,('coverage','limitations'))
            for row in saved.values():
                fields(row,(*CLAIM_FIELDS,'input_sha256','judgment_context_id'))
                if row['input_sha256']!=digest({k:row[k] for k in CLAIM_FIELDS}) or row['judgment_context_id']!=digest(str(directory.resolve())):
                    raise ValueError('已存断言的原始参数或判断会话已改变')
            if not isinstance(args['coverage'],list) or not args['coverage'] or not saved:raise ValueError('须说明实际问题各项要求的覆盖，不提交空断言')
            for row in args['coverage']:
                fields(row,('goal','goal_refs','status','claim_ids','reason'));text(row['goal'],700);text(row['reason'],700)
                if not row['goal_refs']:raise ValueError('目标覆盖须有实际问题原文')
                refs(evidence,row['goal_refs'],{w['event_id'] for w in p['goal_windows']},p['goal_windows'])
                if row['status'] not in {'answered','not_observed','uncertain'} or not isinstance(row['claim_ids'],list) or any(key not in saved for key in row['claim_ids']):raise ValueError('覆盖状态或断言编号无效')
            if set(saved)!={key for row in args['coverage'] for key in row['claim_ids']}:raise ValueError('全部已存断言须说明对应目标，不丢弃不利断言')
            if not isinstance(args['limitations'],list) or len(args['limitations'])>3:raise ValueError('最多三条总体限制')
            for note in args['limitations']:text(note,400)
            value=dict(version=p['version'],status='claim_support_audited',packet_sha256=p['sha256'],claims=list(saved.values()),
                coverage=args['coverage'],limitations=args['limitations'],production_import_allowed=False,score_changes_allowed=False,
                semantic_correctness_verified=False)
            save(directory/'submitted.json',value);save(directory/'validation.json',dict(candidate_sha256=digest(value)))
            return dict(state=value['status'],claims=len(saved),production_import_allowed=False)
        raise ValueError('未知断言核查操作')
    finally:evidence.close()


if __name__=='__main__':
    value=json.load(sys.stdin);print(json.dumps(dispatch(Path(sys.argv[1]),value['operation'],value['args']),ensure_ascii=False))
