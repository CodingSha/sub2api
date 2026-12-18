"""固定合同下的一次分歧处理；保留两轮原判断，尚不生成正式发布报告。"""
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys

from . import candidate_protocol as protocol, candidate_decision, candidate_payload, candidate_wire
from .analysis import fields
from .candidate_review import missing_sources, verify_finding_delivery
from .evidence import Evidence
from .execution import audit
from .inventory import save, file_fingerprint
from .timeline import digest
from . import quality_agent


PACKET = 'candidate-resolution-input.json'
STAGED = 'candidate-resolution-staged.json'
REQUIREMENTS = 'candidate-resolution-requirements.json'
VERSION = 'zhiyongli-resolution-20261208.1'


def observation_id(row):
    return 'observation:'+row['facet_code'][:2]+':'+row['task_id']+':'+row['facet_code']


def claim_ids(saved):
    return {f'claim:{task_id}:{claim_id}' for task_id,row in saved.get('claim_support',{}).items()
            for claim_id in row['claims']}


def claim_id_parts(key):
    prefix, task_id, claim_id = key.split(':', 2)
    if prefix != 'claim' or not task_id or not claim_id:
        raise ValueError('断言分歧编号非法')
    return task_id, claim_id


def claim_references(claim):
    """收集断言提案实际引用；不把断言文字本身当成独立证据。"""
    refs = list(claim.get('artifact_refs', []))
    for part in claim.get('parts', []):
        for key in ('artifact_refs', 'goal_refs', 'source_refs', 'scope_refs'):
            refs.extend(part.get(key, []))
        refs.extend(part.get('support_check', {}).get('refs', []))
    return refs


def claim_target(saved, review, task_id, claim_id):
    parent_row = saved.get('claim_support', {}).get(task_id)
    review_row = review.get('claim_support', {}).get(task_id)
    if not parent_row or claim_id not in parent_row.get('claims', {}) or not review_row:
        raise ValueError('断言分歧缺少初评或独立复核的完整断言材料')
    task = next((row for row in saved['analysis']['tasks'] if row['id'] == task_id), None)
    if task is None or not review_row.get('claims'):
        raise ValueError('断言分歧未绑定冻结任务或复核断言')
    coverage = [entry for entry in parent_row.get('completion', {}).get('coverage', [])
                if any(ref.get('claim_id') == claim_id for ref in entry.get('part_refs', []))]
    return dict(id=f'claim:{task_id}:{claim_id}', kind='claim', value=dict(
        task_id=task_id, claim_id=claim_id, task=task,
        claim=parent_row['claims'][claim_id], review_claims=review_row['claims'],
        goal_coverage=coverage))


def parent_marker(directory, report):
    """显式核对父版本，允许旧原生案例做研究；不把父结果改绑到当前版本。"""
    marker = protocol.load(directory/protocol.MARKER)
    if marker != dict(version=report['version'], manifest_sha256=digest(protocol.load(directory/'manifest.json')),
                      production_import_allowed=False):
        raise ValueError('分歧处理父候选身份不符')
    if report['sha256'] != digest({k:v for k,v in report.items() if k!='sha256'}):
        raise ValueError('分歧处理父报告摘要不符')
    if report['rule']['decision_policy'] != candidate_decision.policy():
        raise ValueError('分歧处理必须沿用父候选完全相同的判定合同')


def target_scope(report, review, saved):
    """风险复核只裁定已复核分歧；旧完整复核仍按相关维度展开。"""
    observations={observation_id(row):row for item in saved['items'] for row in item['quality_score']['observations']}
    conflicts=review['conflicts']
    claim_conflicts={key for key in conflicts if key.startswith('claim:')}
    observation_conflicts={key for key in conflicts if key.startswith('observation:')}
    if (not conflicts or len(set(conflicts)) != len(conflicts)
            or any(key not in observations for key in observation_conflicts)
            or any(not (key.startswith('observation:') or key.startswith('claim:')) for key in conflicts)):
        raise ValueError('来源、事实或执行范围分歧须先修订取证，不能通过改档消除')
    findings={row['target_id']:row for row in review['findings']}
    claim_targets={}
    for key in claim_conflicts:
        claim_targets[key]=claim_target(saved, review, *claim_id_parts(key))
    policy=report.get('review_sampling',{}).get('observation_policy')
    if policy is not None:
        from .candidate_review_scope import select
        expected=select(saved['items'])
        if policy!=expected or review.get('review_scope')!=report['review_sampling']:
            raise ValueError('风险复核范围与全部原始判据或复核声明不一致')
        actual={key for key in findings if key.startswith('observation:')}
        actual_claims={key for key in findings if key.startswith('claim:')}
        # 风险抽样仅筛选判据；已获支持的断言仍须完整复核，但不进入裁定。
        if (len(findings)!=len(review['findings']) or actual!=set(expected['selected_target_ids'])
                or actual_claims != claim_ids(saved)):
            raise ValueError('风险复核判据或断言缺失、重复或超出固定选择范围')
        if (any(findings[key].get('comparison_status')!='not_applicable' for key in actual_claims)
                or {key for key in actual_claims if findings[key]['verdict']!='supported'} != claim_conflicts):
            raise ValueError('断言分歧清单与实际复核不一致')
        disagreements={key for key in actual if findings[key]['verdict']!='supported'
            or (findings[key]['independent_state'],findings[key]['independent_level'])
                !=(observations[key]['state'],observations[key]['level'])}
        if disagreements != observation_conflicts or any(row['verdict'] != 'supported'
                for key,row in findings.items() if key not in actual and key not in claim_conflicts):
            raise ValueError('分歧清单与实际复核不一致，不能遗漏未决或用判档代替来源修订')
        return {**{key:row for key,row in observations.items() if key in disagreements}, **claim_targets}
    groups={(observations[key]['task_id'],observations[key]['facet_code'][0]) for key in observation_conflicts}
    chosen={key:row for key,row in observations.items() if (row['task_id'],row['facet_code'][0]) in groups}
    if any(key not in findings for key in chosen):
        raise ValueError('旧完整复核缺少相关维度意见，不能补造未复核判断')
    if any(key not in findings for key in claim_conflicts):
        raise ValueError('旧完整复核缺少断言分歧意见，不能补造未复核判断')
    return {**chosen, **claim_targets}


def prepare(parent, reviewed, directory, *, program_fixture=False):
    if type(program_fixture) is not bool:raise ValueError('程序夹具必须显式声明')
    parent, reviewed, directory = [Path(p).resolve() for p in (parent, reviewed, directory)]
    from .candidate_run import validate_output
    validate_output(directory,parent,reviewed)
    report = protocol.load(parent/'report.json'); parent_marker(parent, report)
    review = protocol.load(reviewed/'submitted.json')
    if review.get('report_sha256') != report['sha256'] or review.get('status') != 'needs_review':
        raise ValueError('只处理已经完整复核且存在分歧的同一候选')
    if (reviewed/PACKET).exists():
        raise ValueError('同一分歧只处理一次，不重复直到一致')
    reservation=reviewed.parent/('resolution-'+digest(str(reviewed))+'.json')
    if not program_fixture and reservation.exists():
        raise ValueError('该复核已登记一次分歧处理，沿原目录及预算继续，不另起直到一致')
    saved = protocol.load(parent/'task-agent-staged.json')
    conflicts = review['conflicts']
    observation_conflicts={key for key in conflicts if key.startswith('observation:')}
    claim_conflicts={key for key in conflicts if key.startswith('claim:')}
    known_observations={observation_id(row) for item in saved['items'] for row in item['quality_score']['observations']}
    known_claims=claim_ids(saved)
    if (not conflicts
            or any(key not in known_observations for key in observation_conflicts)
            or any(key not in known_claims for key in claim_conflicts)
            or any(not (key in known_observations or key in known_claims) for key in conflicts)):
        raise ValueError('来源、事实或执行范围分歧须先修订取证，不能通过改档消除')
    findings = protocol.load(reviewed/'candidate-review-staged.json')
    if findings != {row['target_id']:row for row in review['findings']}:
        raise ValueError('父复核提交与保存目标不一致')
    ledger = audit(reviewed, persist=False)
    if not program_fixture and (not audit(parent, persist=False)['ready_for_semantic_review']
            or not ledger['ready_for_semantic_review'] or ledger['unknown_requests'] or ledger['known_failures']
            or ledger['issues'] or ledger['cumulative_requests'] >= 100):
        raise ValueError('父原生执行或剩余累计预算不符，禁止发送分歧处理请求')
    if not program_fixture:
        from tools.zhiyongli.candidate_release_evidence import execution_chain
        execution_chain(reviewed)
    if protocol.load(parent/'manifest.json')['case_id']!=protocol.load(reviewed/'manifest.json')['case_id']:
        raise ValueError('分歧处理不能跨冻结来源')
    chosen = target_scope(report,review,saved)
    tasks = {task['id']:task for task in saved['analysis']['tasks']}
    original = Evidence(parent); second = Evidence(reviewed)
    targets = []; windows = {}
    try:
        for key,chosen_row in chosen.items():
            other = findings[key]
            if key.startswith('claim:'):
                target = chosen_row
                task = target['value']['task']
                refs = [*task['goal_refs'], *task['outcome_refs'], *[r for f in task['process'] for r in f['refs']]]
                refs += claim_references(target['value']['claim'])
                for claim in target['value']['review_claims'].values():
                    refs += claim_references(claim)
                requirements=[]
                for evidence, values in [(original,refs), (second,claim_references(next(iter(target['value']['review_claims'].values()))))]:
                    for ref in values:
                        proof=evidence.cite(ref)
                        if not proof.get('quote'):continue
                        window=dict(event_id=evidence.reverse[proof['event_id']],start=proof['start'],end=proof['end'])
                        requirements.append(window);windows[digest(window)]=window
                    from .candidate_source_context import requirements as source_context
                    for window in source_context(evidence,values):
                        requirements.append(window);windows[digest(window)]=window
                target['value']['required_sources']=list({digest(w):w for w in requirements}.values())
                target['value']['proposals']=[
                    dict(source='parent',claims={target['value']['claim_id']:target['value']['claim']}),
                    dict(source='review',claims=target['value']['review_claims'])]
                targets.append(target)
                continue
            row=chosen_row; task = tasks[row['task_id']]
            refs = [*task['goal_refs'], *task['outcome_refs'], *[r for f in task['process'] for r in f['refs']]]
            refs += candidate_decision.references(row['decision'])
            requirements = []
            for evidence, values in [(original,refs), (second,[*other['refs'],*candidate_decision.references(other['decision'])])]:
                for ref in values:
                    proof = evidence.cite(ref)
                    if not proof.get('quote'):continue
                    alias = evidence.reverse[proof['event_id']]
                    window = dict(event_id=alias,start=proof['start'],end=proof['end'])
                    requirements.append(window); windows[digest(window)] = window
                from .candidate_source_context import requirements as source_context
                for window in source_context(evidence,values):
                    requirements.append(window);windows[digest(window)]=window
            for window in protocol.tool_tail_requirements(original,refs):
                requirements.append(window);windows[digest(window)]=window
            facet = report['rule']['quality_facets'][row['facet_code']]
            proposals = [dict(decision=row['decision'],reason=row['reason']), dict(decision=other['decision'],reason=other['reason'])]
            if int(digest(key)[0],16)%2:proposals.reverse()
            cases=[case for item in saved['items'] if item['item_code']==row['facet_code'][:2]
                   for case in item.get('efficiency_cases',[]) if case['task_id']==row['task_id']]
            targets.append(dict(id=key, kind='observation', task_id=row['task_id'],facet_code=row['facet_code'],
                criterion=facet,task=task,capabilities=cases,proposals=proposals,
                required_sources=list({digest(w):w for w in requirements}.values())))
    finally:
        original.close(); second.close()
    tracked = {}
    for folder in [parent,reviewed]:
        for path in folder.rglob('*'):
            if path.is_file():tracked[str(path)] = file_fingerprint(path)['sha256']
    directory.mkdir(mode=0o700)
    shutil.copyfile(parent/'manifest.json',directory/'manifest.json')
    for name in ['task-index.json','task-index.sqlite']:
        if (parent/name).exists():shutil.copyfile(parent/name,directory/name)
    from .candidate_task_claims import FILE as claim_file
    if (parent/claim_file).exists():shutil.copyfile(parent/claim_file,directory/claim_file)
    protocol.initialize(directory)
    shutil.copyfile(reviewed/'execution-policy.json',directory/'execution-policy.json')
    save(directory/'execution-budget.json',dict(case_id=protocol.load(directory/'manifest.json')['case_id'],
        phase='candidate_adjudication',max_requests=100))
    save(directory/'resume-parent.json',dict(directory=str(reviewed),files={name:file_fingerprint(reviewed/name)['sha256']
        for name in ['run-state.json','execution-policy.json']},
        cumulative_requests=ledger['cumulative_requests']))
    packet = dict(version=VERSION,parent=str(parent),reviewed=str(reviewed),parent_version=report['version'],
        report_sha256=report['sha256'],review_sha256=digest(review),policy_sha256=digest(candidate_decision.policy()),
        inherited_requests=ledger['cumulative_requests'],parent_files=tracked,targets=targets,
        source_windows=list(windows.values()),conflicts=conflicts,production_import_allowed=False,
        resolution_directory=str(directory),reservation=str(reservation) if not program_fixture else None)
    packet['sha256']=digest(packet);save(directory/PACKET,packet)
    if program_fixture:save(directory/'program-only.json',dict(reason='显式程序夹具，不是原生执行或发布证明'))
    else:
        with os.fdopen(os.open(reservation,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),'w') as handle:
            json.dump(dict(directory=str(directory),packet_sha256=packet['sha256']),handle)
    return packet


def inputs(directory):
    protocol.verify(directory)
    value=protocol.load(directory/PACKET)
    if value['sha256']!=digest({k:v for k,v in value.items() if k!='sha256'}) or value['policy_sha256']!=digest(candidate_decision.policy()):
        raise ValueError('分歧处理材料或固定合同已改变')
    if value['reservation'] is not None:
        if protocol.load(Path(value['reservation']))!=dict(directory=value['resolution_directory'],packet_sha256=value['sha256']):
            raise ValueError('单次分歧处理登记不符')
    original=Path(value['resolution_directory']).resolve();current=directory.resolve();seen=set()
    while current!=original:
        if current in seen or not (current/'resume-parent.json').exists():
            raise ValueError('分歧处理不能复制为新会话绕过单次登记')
        seen.add(current);current=Path(protocol.load(current/'resume-parent.json')['directory']).resolve()
    for path,sha in value['parent_files'].items():
        if file_fingerprint(Path(path))['sha256']!=sha:
            raise ValueError('分歧处理父原文、判断或回执已改变')
    parent=Path(value['parent']);reviewed=Path(value['reviewed'])
    expected=target_scope(protocol.load(parent/'report.json'),protocol.load(reviewed/'submitted.json'),
                          protocol.load(parent/'task-agent-staged.json'))
    ids=[target['id'] for target in value['targets']]
    if len(ids)!=len(set(ids)) or set(ids)!=set(expected):
        raise ValueError('分歧处理目标不对应原复核范围，不能删掉分歧或补造未复核意见')
    return value


def artifact_windows(packet,evidence):
    """当前产物能在一次既有读取上限内交付时核全文，避免只核两轮挑选的摘句。"""
    windows={}
    for target in packet['targets']:
        task=target.get('task') or target.get('value',{}).get('task',{})
        for ref in task.get('outcome_refs',[]):
            row=evidence._row(ref['event_id']);header=evidence._header(row)
            if header['side']=='response' and not header['restricted'] and 0<header['chars']<=4000:
                window=dict(event_id=evidence.reverse[row['id']],start=0,end=header['chars'])
                windows[digest(window)]=window
    return list(windows.values())


def required_windows(packet,evidence):
    return list({digest(w):w for w in [*packet['source_windows'],*artifact_windows(packet,evidence)]}.values())


def page(directory,evidence,args):
    fields(args,('cursor',));packet=inputs(directory);targets=packet['targets'];cursor=args['cursor']
    if type(cursor) is not int or not 0<=cursor<=len(targets):raise ValueError('分歧处理游标非法')
    shown=[];checkpoints=protocol.load(directory/REQUIREMENTS) if (directory/REQUIREMENTS).exists() else {}
    for target in targets[cursor:cursor+2]:
        target=dict(target,requirement_checkpoints=checkpoints.get(target['id'],[]))
        candidate=dict(targets=shown+[target],next_cursor=cursor+len(shown)+1 if cursor+len(shown)+1<len(targets) else None,records=[])
        if len(json.dumps(candidate_wire.encode(candidate),ensure_ascii=False).encode())>22000:
            if not shown:raise ValueError('单个分歧说明超出交付容量')
            break
        shown.append(target)
    return protocol.record_read(directory,evidence,'resolution_page',args,dict(targets=shown,records=[],
        next_cursor=cursor+len(shown) if cursor+len(shown)<len(targets) else None,
        source_cursor=0 if missing_sources(evidence,required_windows(packet,evidence)) else None,
        limitation='两份意见不是正确答案，不投票或取高低分；关联判据均须重新核对，原始判断不覆盖。'))


def read_sources(directory,evidence,args):
    fields(args,('cursor',));windows=required_windows(inputs(directory),evidence);cursor=args['cursor']
    if type(cursor) is not int or not 0<=cursor<=len(windows):raise ValueError('分歧原文游标非法')
    records=[];index=cursor
    for window in windows[cursor:]:
        pieces=[]
        for start in range(window['start'],window['end'],1000):
            pieces.append(evidence.read(window['event_id'],start,min(1000,window['end']-start)))
        candidate=dict(records=records+pieces,next_cursor=index+1 if index+1<len(windows) else None)
        if len(json.dumps(candidate_wire.encode(candidate),ensure_ascii=False).encode())>22000:
            if not records:raise ValueError('单个分歧原文窗口超出容量，须定向补读')
            break
        records+=pieces;index+=1
    return protocol.record_read(directory,evidence,'resolution_sources',args,dict(records=records,next_cursor=index if index<len(windows) else None))


def delivered(directory,evidence):
    targets={}
    for path in (directory/'reads').glob('candidate-resolution_page-*.json'):
        proof=protocol.load(path)
        if proof['input']['case_id']!=evidence.manifest['case_id'] or digest(proof['result'])!=proof['result_sha256']:
            raise ValueError('分歧目标回执改变')
        if evidence._exposed(proof['result_sha256']):
            for target in proof['result']['targets']:targets[target['id']]=target
    return targets


def save_requirement(directory,evidence,args):
    """一次保存一个公开的条件结论；不保存内部推理，不据此自动生成完整判档。"""
    fields(args,('target_id','index','requirement'));packet=inputs(directory)
    key,index=args['target_id'],args['index'];targets={t['id']:t for t in packet['targets']}
    if key not in targets or key not in delivered(directory,evidence):raise ValueError('分歧目标尚未实际交付')
    if targets[key]['kind']!='observation':raise ValueError('断言分歧不使用质量条件检查点')
    if type(index) is not int or not 0<=index<=2:raise ValueError('质量条件索引须为0至2整数')
    final=protocol.load(directory/STAGED) if (directory/STAGED).exists() else {}
    if key in final:raise ValueError('该目标已判断，不再新增或改写质量条件')
    checkpoints=protocol.load(directory/REQUIREMENTS) if (directory/REQUIREMENTS).exists() else {}
    rows=checkpoints.get(key,[]);supplied=digest(args['requirement'])
    if index<len(rows):
        if rows[index]['input_sha256']!=supplied:raise ValueError('质量条件已保存，不能覆盖或改档')
        return dict(saved=True,index=index,requirement=rows[index]['requirement'],remaining_capacity=3-len(rows))
    if index!=len(rows):raise ValueError('质量条件须从0连续保存，不能跳过既有检查点')
    target=targets[key];condition=deepcopy(args['requirement'])
    # 兼容模型把顶层定位字段重复回显到requirement；不接受与顶层不一致的值。
    for name, expected in (('target_id', key), ('index', index)):
        if name in condition:
            if condition.pop(name) != expected:
                raise ValueError('requirement.'+name+'必须与工具顶层字段一致')
    fields(condition,('condition','need_basis','assessment','support_refs','explanation'))
    if condition['condition']=='@core':
        if condition['need_basis']!='criterion':raise ValueError('@core只能引用当前完整required_core')
        condition['condition']=candidate_decision.policy()['required_core'][target['facet_code']]
    facts={f['id']:f for f in target['task']['process']}
    condition['support_refs']=candidate_payload.references(condition['support_refs'],facts)
    candidate_decision.validate_requirement(condition,index)
    if (index==0 and (condition['need_basis']!='criterion' or condition['condition']!=candidate_decision.policy()['required_core'][target['facet_code']])
            or index>0 and condition['need_basis']=='criterion'):
        raise ValueError('第0项须为完整required_core，其后只允许任务实际需要的条件')
    if any(row['requirement']['condition']==condition['condition'] for row in rows):raise ValueError('质量条件重复')
    # 这里仅核对引用是否属于冻结任务；任务过程中的元数据引用不等于本次裁定
    # 已交付正文，不能为了构造归属集合反过来要求模型先读取全部元数据。
    allowed={evidence._row(ref['event_id'])['id'] for f in target['task']['process'] for ref in f['refs']}
    for ref in condition['support_refs']:
        proof=evidence.cite(ref)
        if not proof.get('quote','').strip() or proof['event_id'] not in allowed:raise ValueError('条件依据须为本任务已读正文')
    context=digest(str(directory.resolve()))
    finding=dict(refs=condition['support_refs'],decision=None)
    verify_finding_delivery(evidence,finding,[*target['required_sources'],*artifact_windows(packet,evidence)],context)
    row=dict(requirement=condition,input_sha256=supplied,judgment_context_id=context)
    checkpoints[key]=[*rows,row];save(directory/REQUIREMENTS,checkpoints)
    return dict(saved=True,index=index,requirement=condition,remaining_capacity=2-index,
                limitation='仅记录该项条件；未形成整条判断，不自动补齐其他条件或改变旧结论。')


def save_findings(directory,evidence,args):
    fields(args,('findings',));packet=inputs(directory)
    if not isinstance(args['findings'],list) or not 1<=len(args['findings'])<=6:raise ValueError('每批分歧处理1至6条判据')
    targets={t['id']:t for t in packet['targets']};exposed=delivered(directory,evidence)
    saved=protocol.load(directory/STAGED) if (directory/STAGED).exists() else {};original=protocol.load(Path(packet['parent'])/'task-agent-staged.json')
    originals={observation_id(o):o for item in original['items'] for o in item['quality_score']['observations']}
    gains={};parent_evidence=Evidence(Path(packet['parent']))
    try:
        for key,row in originals.items():
            if key not in targets and row.get('excellence'):
                body,a,b=quality_agent.gain_span(parent_evidence,row['excellence'])
                gains.setdefault((row['task_id'],body),[]).append((a,b))
    finally:parent_evidence.close()
    for row in saved.values():
        normalized=row['normalized_observation']
        if normalized.get('excellence'):
            body,a,b=quality_agent.gain_span(evidence,normalized['excellence'])
            gains.setdefault((normalized['task_id'],body),[]).append((a,b))
    for row in args['findings']:
        key=row['target_id'];supplied=digest(row)
        if key not in exposed or key not in targets:raise ValueError('分歧目标尚未实际交付')
        if key in saved:
            if saved[key]['input_sha256']!=supplied:raise ValueError('分歧处理意见已保存，不能改档或覆盖')
            continue
        if row['verdict'] not in {'determined','unresolved','requires_fact_revision'}:raise ValueError('分歧处置类型未登记')
        target=targets[key]
        fields(row,('target_id','verdict','reason','refs','evidence_state','evidence_note','limitations','responsibility','excellence',
                    'claim_resolution' if target['kind']=='claim' else 'decision'))
        if target['kind']=='claim':
            resolution=row.get('claim_resolution')
            if not isinstance(resolution,dict) or set(resolution)!={'selected_proposal','reason','refs'}:
                raise ValueError('断言分歧须提交selected_proposal、reason和refs')
            if resolution['selected_proposal'] not in {'parent','review'} or not resolution['refs']:
                raise ValueError('断言分歧提案选择或依据无效')
            # 断言提案同样只核冻结事件归属，正文交付由后续 finding 依据单独验证。
            allowed={evidence._row(ref['event_id'])['id'] for fact in target['value']['task']['process'] for ref in fact['refs']}
            allowed.update(evidence._row(ref['event_id'])['id'] for ref in claim_references(target['value']['claim']))
            for claim in target['value']['review_claims'].values():
                allowed.update(evidence._row(ref['event_id'])['id'] for ref in claim_references(claim))
            for ref in resolution['refs']:
                if evidence.cite(ref)['event_id'] not in allowed:
                    raise ValueError('断言裁定依据不属于当前任务或两轮断言材料')
            finding=dict(row,claim_resolution=deepcopy(resolution))
            verify_finding_delivery(evidence,finding,[*target['value']['required_sources'],*artifact_windows(packet,evidence)],digest(str(directory.resolve())))
            saved[key]=dict(finding,input_sha256=supplied,judgment_context_id=digest(str(directory.resolve())),
                            independent_state=None,independent_level=None)
            continue
        facts={f['id']:f for f in target['task']['process']}
        decision=candidate_payload.decision(target['facet_code'],row['decision'],facts)
        checkpoints=protocol.load(directory/REQUIREMENTS) if (directory/REQUIREMENTS).exists() else {}
        conditions=[checkpoint['requirement'] for checkpoint in checkpoints.get(key,[])]
        if decision['requirements']!=conditions:
            raise ValueError('先逐项保存质量条件，最终requirements须与检查点逐字一致；不重新推演或覆盖')
        state,level=candidate_decision.derive(target['facet_code'],decision)
        from .candidate_task_claims import guard
        guard(directory,original,dict(task_id=target['task_id'],facet_code=target['facet_code']),state,level)
        person={evidence.aliases.get(a['event_id'],a['event_id']) for a in original['analysis']['input_attributions'] if a['kind'] in {'person_instruction','mixed'}}
        # 归属检查只核冻结事件，不要求把任务全部元数据重新交付给本次裁定。
        allowed={evidence._row(ref['event_id'])['id'] for fact in target['task']['process'] for ref in fact['refs']}
        candidate_decision.validate_references(evidence,decision,allowed=allowed,person_events=person,material_events={evidence.aliases.get(a['event_id'],a['event_id']) for a in original['analysis']['input_attributions'] if a['kind'] in {'person_instruction','mixed','provided_material'}})
        finding=dict(row,decision=decision)
        if not isinstance(row['refs'],list) or not row['refs']:raise ValueError('分歧处理须引用本会话实际读取的原文')
        verify_finding_delivery(evidence,finding,[*target['required_sources'],*artifact_windows(packet,evidence)],digest(str(directory.resolve())))
        for ref in row['refs']:
            if evidence.cite(ref)['event_id'] not in allowed:raise ValueError('分歧依据不属于当前任务')
        base=originals[key]
        raw=dict(task_id=target['task_id'],facet_code=target['facet_code'],state=state,level=level,
            fact_ids=base['fact_ids'],context_fact_ids=base['context_fact_ids'],**{k:row[k] for k in ['reason','evidence_state','evidence_note','limitations','responsibility','excellence']})
        normalized=quality_agent.observation(evidence,original,target['facet_code'][:2],raw,gains)
        saved[key]=dict(finding,input_sha256=supplied,judgment_context_id=digest(str(directory.resolve())),
            requirement_checkpoints_sha256=digest(checkpoints.get(key,[])),
            independent_state=state,independent_level=level,normalized_observation=normalized)
    save(directory/STAGED,saved)
    return dict(saved=len(args['findings']),remaining=len(targets)-len(saved))


def dispatch(directory,operation,args):
    directory=Path(directory);packet=inputs(directory)
    if (directory/'submitted.json').exists():raise ValueError('分歧处理已冻结，不重复裁决')
    evidence=Evidence(directory)
    try:
        if operation=='page':return page(directory,evidence,args)
        if operation=='next_page':
            fields(args,())
            saved=protocol.load(directory/STAGED) if (directory/STAGED).exists() else {}
            cursor=next((i for i,t in enumerate(packet['targets']) if t['id'] not in saved),len(packet['targets']))
            return page(directory,evidence,dict(cursor=cursor))
        if operation=='sources':return read_sources(directory,evidence,args)
        if operation=='read':return protocol.record_read(directory,evidence,'resolution_read',args,dict(records=[evidence.read(**args)]))
        if operation=='record_search':
            from .candidate_record_search import dispatch as search
            return search(directory,evidence,args)
        if operation=='context':return protocol.record_read(directory,evidence,'task_context',args,protocol.task_context(evidence,**args))
        if operation=='findings':return save_findings(directory,evidence,args)
        if operation=='requirement':return save_requirement(directory,evidence,args)
        if operation=='finish':
            fields(args,('limitations',));saved=protocol.load(directory/STAGED) if (directory/STAGED).exists() else {}
            if set(saved)!={t['id'] for t in packet['targets']}:raise ValueError('关联判据未全部处理，不生成完整分歧结论')
            for target in packet['targets']:
                finding=saved[target['id']]
                required=target.get('required_sources',target.get('value',{}).get('required_sources',[]))
                verify_finding_delivery(evidence,finding,[*required,*artifact_windows(packet,evidence)],finding['judgment_context_id'])
            pending=[key for key,row in saved.items() if row['verdict']!='determined']
            value=dict(version=VERSION,status='resolution_unresolved' if pending else 'resolution_proposal_complete',
                parent_report_sha256=packet['report_sha256'],review_sha256=packet['review_sha256'],packet_sha256=packet['sha256'],
                findings=list(saved.values()),unresolved=pending,limitations=args['limitations'],production_import_allowed=False,
                projection_verified=False,interpretation='独立会话分歧提案，保留原判断；尚未形成正式接入、发布或独立人工真值。')
            save(directory/'submitted.json',value);save(directory/'validation.json',dict(candidate_sha256=digest(value)))
            return dict(state=value['status'],unresolved=len(pending),production_import_allowed=False)
        raise ValueError('未知分歧处理操作')
    finally:evidence.close()


if __name__=='__main__':
    request=json.load(sys.stdin)
    print(json.dumps(dispatch(Path(sys.argv[1]),request['operation'],request['args']),ensure_ascii=False))
