"""候选评分前的分部分断言核对；模型判断各部分，程序聚合，不接受整体支持标签。"""
from copy import deepcopy
import json

from .analysis import fields,text
from . import candidate_protocol as protocol
from .candidate_review import missing_sources
from .candidate_source_context import requirements as heading_requirements
from .inventory import save
from .timeline import digest


FILE='candidate-task-claims.json'
VERSION='zhiyongli-task-claims-20261209.10'
CLAIM_FIELDS=('id','label','artifact_refs','parts','limitations')
PART_FIELDS=('id','assertion','artifact_refs','kind','goal_relation','goal_reason','goal_refs','relation','source_refs','scope_status','scope_refs','explanation','support_check')


def part_key(ref):
    fields(ref,('claim_id','part_id'))
    for key in ('claim_id','part_id'):
        text(ref[key],80)
        if '/' in ref[key]:raise ValueError('断言组及部分编号不能含斜线')
    return ref['claim_id']+'/'+ref['part_id']


def part_references(claims):
    return [dict(claim_id=claim['id'],part_id=part['id']) for claim in claims for part in claim['parts']]


def directory_revision_required(directory,minimum):
    version=protocol.load(directory/protocol.MARKER)['version']
    date,revision=version.removeprefix('zhiyongli-evidence-candidate-').split('.')
    return date>'20261208' or date=='20261208' and int(revision)>=minimum


def revision_required(evidence,minimum):return directory_revision_required(evidence.directory,minimum)


def literal_assertion_required(evidence):return revision_required(evidence,75)


def property_alignment_required(evidence):return revision_required(evidence,76)


def context_classification_required(directory):
    version=protocol.load(directory/protocol.MARKER)['version']
    date,revision=version.removeprefix('zhiyongli-evidence-candidate-').split('.')
    return date>'20261209' or date=='20261209' and int(revision)>=85


def derived_references(directory):
    date,revision=protocol.load(directory/protocol.MARKER)['version'].removeprefix('zhiyongli-evidence-candidate-').split('.')
    return date>'20261210' or date=='20261210' and int(revision)>=111


def nested_scope(directory):
    date,revision=protocol.load(directory/protocol.MARKER)['version'].removeprefix('zhiyongli-evidence-candidate-').split('.')
    return date>'20261210' or date=='20261210' and int(revision)>=112


def expand_scope(directory,claim):
    """只展开模型显式提交的范围对象，不补判断或引用。"""
    parts=claim.get('parts',[]) if isinstance(claim,dict) else []
    if not isinstance(parts,list) or not any(isinstance(part,dict) and 'scope' in part for part in parts):
        return claim,False
    if not nested_scope(directory):raise ValueError('旧冻结合同不接受合并范围字段')
    value=deepcopy(claim)
    for part in value['parts']:
        if not isinstance(part,dict) or 'scope' not in part or 'scope_status' in part or 'scope_refs' in part:
            raise ValueError('各部分须统一显式提交scope，不混合或重复范围字段')
        scope=part.pop('scope');fields(scope,('status','refs'))
        part['scope_status']=scope['status'];part['scope_refs']=scope['refs']
    return value,True


def part_artifact_refs(claim):
    """组范围只由模型明确选择的各部分位置组成，不扩大到上下文窗口。"""
    refs=[];seen=set()
    if not isinstance(claim.get('parts'),list) or not 1<=len(claim['parts'])<=4:
        raise ValueError('派生产物范围须有1至4个明确部分')
    for part in claim['parts']:
        if not isinstance(part,dict) or not isinstance(part.get('artifact_refs'),list) or not 1<=len(part['artifact_refs'])<=3:
            raise ValueError('各部分须明确引用实际产物位置')
        for ref in part['artifact_refs']:
            key=digest(ref)
            if key not in seen:refs.append(deepcopy(ref));seen.add(key)
    return refs


def input_claim(directory,claim):
    keys=CLAIM_FIELDS+(('content_kind','classification_reason') if context_classification_required(directory) else ())
    if 'construction' in claim:keys+=('construction',)
    value={key:claim[key] for key in keys}
    if 'artifact_refs_derived' in claim:
        if (not derived_references(directory) or claim['artifact_refs_derived'] is not True or is_context(claim)
                or claim['artifact_refs']!=part_artifact_refs(claim)):
            raise ValueError('派生产物范围与各部分原始引用不一致')
        value.pop('artifact_refs')
    if 'scope_fields_nested' in claim:
        if not nested_scope(directory) or claim['scope_fields_nested'] is not True or is_context(claim) or not claim['parts']:
            raise ValueError('合并范围字段标记无效或属于旧合同')
        value=deepcopy(value)
        for part in value['parts']:
            if 'scope' in part:raise ValueError('已存范围不能同时包含原始及展开字段')
            part['scope']=dict(status=part.pop('scope_status'),refs=part.pop('scope_refs'))
    return value


def completion_version(directory):
    if construction_required(directory):return VERSION
    if protocol.focused_review(directory):return 'zhiyongli-task-claims-20261209.9'
    return 'zhiyongli-task-claims-20261209.8' if context_classification_required(directory) else 'zhiyongli-task-claims-20261209.7'


def construction_required(directory):
    date,revision=protocol.load(directory/protocol.MARKER)['version'].removeprefix('zhiyongli-evidence-candidate-').split('.')
    return date>'20261209' or date=='20261209' and int(revision)>=97


def construction_events(evidence,values,task_id):
    return {evidence.cite(ref)['event_id'] for claim in values.get(task_id,{}).get('claims',{}).values()
            if 'construction' in claim for ref in claim['artifact_refs']}


def is_context(claim):
    return claim.get('content_kind')=='context'


def frozen_source_scope(directory, task):
    path=directory/'candidate-selection.json'
    if not path.exists():
        from pathlib import Path
        for name in ('candidate-review-input.json','candidate-resolution-input.json'):
            if (directory/name).exists():
                path=Path(protocol.load(directory/name)['parent'])/'candidate-selection.json'
                break
    scope=protocol.load(path).get('task_source_scopes',{}).get(task['id'])
    if (not scope or scope.get('task_sha256')!=digest(task)
            or scope.get('sha256')!=digest({k:v for k,v in scope.items() if k!='sha256'})):
        raise ValueError('新版任务断言缺少冻结的完整材料范围，不能回退旧引用集合')
    return scope


def has_literal_assertion(evidence,part):
    assertion=part['assertion']
    if derived_references(evidence.directory) and assertion.startswith('@artifact:'):
        index=assertion.removeprefix('@artifact:')
        if (not index.isascii() or not index.isdecimal() or assertion!='@artifact:'+str(int(index))
                or not 0<=int(index)<len(part['artifact_refs'])):
            raise ValueError('assertion的产物引用选择器无效')
        assertion=evidence.cite(part['artifact_refs'][int(index)])['quote']
        text(assertion,700)
    return any(assertion in evidence.cite(ref)['quote'] for ref in part['artifact_refs'])


def literal_reference_feedback(evidence,refs,provided):
    """只回显模型自己引用的原窗口，帮助定位字面差异，不替它补引文或判断。"""
    windows=[]
    for ref in refs:
        proof=evidence.cite(ref);quote=proof.get('quote','')
        windows.append(dict(ref=deepcopy(ref),start=proof.get('start'),end=proof.get('end'),
                            quote_prefix=quote[:1000],total_quote_chars=len(quote),
                            prefix_truncated=len(quote)>1000))
    return json.dumps(dict(provided_quote=provided,cited_windows=windows,
                           semantic_support_verified=False,new_read_qualification=False),ensure_ascii=False)


def check_source_property(evidence,part,label):
    check=part['support_check'];relation=check['property_relation'];quote=check['source_property_quote']
    from .candidate_task_responses import enabled as explicit_sources
    if isinstance(quote,str) and quote.startswith('@source:') and explicit_sources(evidence.directory):
        index=quote.removeprefix('@source:')
        if (not index.isascii() or not index.isdecimal() or quote!='@source:'+str(int(index))
                or not 0<=int(index)<len(part['source_refs'])):
            raise ValueError(label+'.support_check.source_property_quote的来源引用下标无效')
        # 模型显式选择已经提交的原引用，避免重复手抄乱码；不选择来源或推断属性关系。
        quote=evidence.cite(part['source_refs'][int(index)])['quote']
    elif isinstance(quote,str) and quote.startswith('@artifact:') and protocol.compact_contract(evidence.directory):
        index=quote.removeprefix('@artifact:')
        if (not index.isascii() or not index.isdecimal() or quote!='@artifact:'+str(int(index))
                or not 0<=int(index)<len(part['artifact_refs'])):
            raise ValueError(label+'.support_check.source_property_quote的产物引用下标无效')
        # 只展开模型明确选择的原句；下方仍须证明它逐字包含在实际source_refs中。
        quote=evidence.cite(part['artifact_refs'][int(index)])['quote']
    if relation not in {'same_property','entailed_property','different_property','uncertain'}:
        raise ValueError(label+'.support_check.property_relation无效')
    if quote is None:
        if relation!='uncertain':raise ValueError(label+'未定位来源属性，不能确认属性相同或不同')
    else:
        text(quote,700)
        if not any(quote in evidence.cite(ref)['quote'] for ref in part['source_refs']):
            raise ValueError(label+'.support_check.source_property_quote须逐字来自本部分source_refs；'
                             +'保留完整属性、单位和条件，跨片段时补读并引用完整原句，不用产物或转述代替；'
                             +'当前引用原窗口='+literal_reference_feedback(evidence,part['source_refs'],quote))
    if (part['relation']=='direct' and relation!='same_property'
            or part['relation'] in {'entailed_inference','contradiction'} and relation not in {'same_property','entailed_property'}):
        raise ValueError(label+'来源与断言属性尚未对应，不能登记支持或反证；保留unresolved，不自动补改原判断')


def reference_windows(evidence,values,label,allowed=None,*,purpose=None,maximum=3):
    if not isinstance(values,list) or len(values)>maximum:
        raise ValueError(label+('须为最多三条原文引用' if maximum==3 else '的原文引用数量无效，上限为'+str(maximum)))
    windows=[]
    for index,ref in enumerate(values):
        try:
            proof=evidence.cite(ref)
            if not proof.get('quote','').strip():raise ValueError('须引用已读正文')
            if allowed is not None and proof['event_id'] not in allowed:
                aliases=sorted(evidence.reverse[event] for event in allowed)
                raise ValueError('引用不属于该部分允许的来源；本字段用途允许的记录='+json.dumps(aliases,ensure_ascii=False)
                                 +'，仍须实际已读正文并支持当前命题；没有合规来源时保留unresolved，不用答复自证')
            windows.append(dict(event_id=proof['record_alias'],start=proof['start'],end=proof['end']))
        except ValueError as error:
            raise ValueError(label+'['+str(index)+']：'+str(error)+('；'+purpose if purpose else '')) from None
    missing=missing_sources(evidence,[*windows,*heading_requirements(evidence,values)])
    if missing:
        # 返回原必要窗口，不能用错误信息本身授予阅读资格或替模型更换引用。
        first=missing[0]
        read=dict(event_id=first['event_id'],start=first['start'],max_chars=min(6000,first['end']-first['start']))
        raise ValueError(label+'的原文或所在标题尚未在当前判断会话实际交付；待补窗口数='+str(len(missing))
                         +'；先read_record'+json.dumps(read,ensure_ascii=False)
                         +'，收到正文后重送原参数；仍有缺失时会继续列出，不猜起点，不以错误提示代替正文')
    return windows


def uncovered(required,provided):
    result=[]
    for wanted in required:
        cursor=wanted['start']
        for part in sorted((p for p in provided if p['event_id']==wanted['event_id']),key=lambda p:p['start']):
            lo=max(wanted['start'],part['start']);hi=min(wanted['end'],part['end'])
            if hi<=lo:continue
            if lo>cursor:result.append(dict(event_id=wanted['event_id'],start=cursor,end=lo))
            cursor=max(cursor,hi)
        if cursor<wanted['end']:result.append(dict(event_id=wanted['event_id'],start=cursor,end=wanted['end']))
    return result


def covers(required,provided):return not uncovered(required,provided)


def goal_references(evidence,task,analysis=None):
    """只扩大到已绑定本任务且归属明确的本人原引用，不按会话扩张。"""
    refs=deepcopy(task['goal_refs'])
    if not protocol.task_goal_references(evidence.directory):return refs
    if analysis is None:analysis=protocol.load(evidence.directory/'task-agent-staged.json')['analysis']
    personal={evidence.aliases.get(row['event_id'],row['event_id'])
              for row in analysis['input_attributions'] if row['kind'] in {'person_instruction','mixed'}}
    for fact in task['process']:
        if fact['subject']!='person_instruction' or fact['evidence_stage'] in {'background','unresolved'}:continue
        for ref in fact['refs']:
            proof=evidence.cite(ref);header=evidence._header(evidence._row(proof['event_id']))
            if (proof['event_id'] in personal and header['requires_input_attribution']
                    and not header.get('context_only') and proof.get('quote','').strip() and ref not in refs):refs.append(deepcopy(ref))
    return refs


def goal_windows(evidence,task,analysis=None):
    # 这里只计算冻结边界，不要求补读全部候选目标；模型实际所引goal_refs仍逐条核验当前交付。
    proofs=[evidence.cite(ref) for ref in goal_references(evidence,task,analysis)]
    return [dict(event_id=p['record_alias'],start=p['start'],end=p['end']) for p in proofs]


def aggregate(claims,coverage=None):
    """必要性、缺证与反证分别保留；不从一句支持或限制文字猜测分数。"""
    parts=[dict(claim_id=claim['id'],**part) for claim in claims for part in claim['parts']]
    unresolved=[p for p in parts if p['relation']=='unresolved' or p['scope_status']!='matched']
    contradicted=[p for p in parts if p['relation']=='contradiction']
    needed=lambda p:p['goal_relation'] in {'necessary','uncertain'}
    indexed={p['claim_id']+'/'+p['id']:p for p in parts};requirements=[]
    for index,row in enumerate(coverage or []):
        fields(row,('goal','goal_refs','required_kind','part_refs','reason'))
        if row['required_kind'] not in {'artifact','external','execution','uncertain'}:raise ValueError('目标要求的核查类型无效')
        if not isinstance(row['part_refs'],list):raise ValueError('part_refs须为含claim_id/part_id的对象列表')
        keys=[part_key(ref) for ref in row['part_refs']]
        if any(key not in indexed for key in keys) or len(set(keys))!=len(keys):
            raise ValueError('目标绑定的具体断言部分无效或重复')
        matched=[indexed[key] for key in keys if indexed[key]['kind']==row['required_kind']]
        status=('unknown' if row['required_kind']=='uncertain' or not matched
                or any(p['relation']=='unresolved' or p['scope_status']!='matched' for p in matched)
                else 'contradicted' if any(p['relation']=='contradiction' for p in matched) else 'supported')
        requirements.append(dict(id='goal:'+str(index+1),required_kind=row['required_kind'],
            matching_parts=[p['claim_id']+'/'+p['id'] for p in matched],status=status))
    return dict(parts=len(parts),fully_supported=bool(parts) and bool(requirements) and not unresolved and not contradicted
                and all(r['status']=='supported' for r in requirements),
        unresolved_parts=[p['claim_id']+'/'+p['id'] for p in unresolved],
        contradicted_parts=[p['claim_id']+'/'+p['id'] for p in contradicted],
        necessary_unresolved=[p['claim_id']+'/'+p['id'] for p in parts if needed(p) and (p in unresolved or p['goal_relation']=='uncertain')]
            +[r['id'] for r in requirements if r['status']=='unknown'],
        necessary_contradicted=[p['claim_id']+'/'+p['id'] for p in contradicted if needed(p)]
            +[r['id'] for r in requirements if r['status']=='contradicted'],goal_requirements=requirements)


def normalize(evidence,task,claim,*,analysis=None):
    claim,scope_nested=expand_scope(evidence.directory,claim)
    derived=(derived_references(evidence.directory) and isinstance(claim,dict)
             and claim.get('content_kind')=='assertion' and 'artifact_refs' not in claim)
    if derived:claim=dict(deepcopy(claim),artifact_refs=part_artifact_refs(claim))
    keys=CLAIM_FIELDS+(('content_kind','classification_reason') if context_classification_required(evidence.directory) else ())
    constructed='construction' in claim
    if constructed:
        if not construction_required(evidence.directory):raise ValueError('旧冻结断言合同不接受构造产物，不能追认旧调用')
        keys+=('construction',)
    fields(claim,keys);text(claim['id'],80);text(claim['label'],700)
    if context_classification_required(evidence.directory):
        if claim['content_kind'] not in {'assertion','context'}:raise ValueError('输出内容须显式分类为断言或非断言上下文')
        text(claim['classification_reason'],700)
    if '/' in claim['id']:raise ValueError('断言组编号不能含斜线')
    limit=4 if revision_required(evidence,78) else 12
    if (not isinstance(claim['parts'],list) or is_context(claim) and claim['parts']
            or not is_context(claim) and not 1<=len(claim['parts'])<=limit):
        raise ValueError('每组保存1至'+str(limit)+'个部分；这是单次输出容量，不限制任务总量；继续分组保存全部断言')
    task_events={evidence.cite(ref)['event_id'] for fact in task['process'] for ref in fact['refs']}
    from .candidate_task_responses import candidates as response_candidates
    task_events.update(evidence.aliases[row['event_id']] for row in response_candidates(evidence, task))
    if constructed:
        from .candidate_construction_evidence import validate
        binding=validate(evidence,task,claim)
        task_events.update(evidence.aliases[pair['payload_event_id']] for pair in binding['pairs'])
    artifacts=reference_windows(evidence,claim['artifact_refs'],'artifact_refs',task_events,maximum=12 if derived else 3)
    if not artifacts:raise ValueError('断言组须定位实际答复或产物')
    artifact_events={evidence.aliases[w['event_id']] for w in artifacts}
    invalid_artifacts=[]
    for event in artifact_events:
        row=evidence._row(event);header=evidence._header(row)
        if (header['requires_input_attribution'] or row['kind']=='reasoning'
                or row['kind']=='tool_call' and not constructed
                or revision_required(evidence,78) and row['protocol_role']=='user'):
            invalid_artifacts.append(dict(
                event_id=evidence.reverse.get(event,event),
                protocol_role=row['protocol_role'],
                kind=row['kind'],
                side=row['side'],
                requires_input_attribution=bool(header['requires_input_attribution'])))
    if invalid_artifacts:
        raise ValueError('artifact_refs含不能作为实际答复或产物的引用='
                         +json.dumps(invalid_artifacts,ensure_ascii=False,sort_keys=True)
                         +'；本人要求、本人确认、工具调用及内部推理不能代替实际答复或产物。'
                         +'artifact_refs只定位被核查的AI答复/真实产物；本人确认不能证明外部执行成功，'
                         +'无独立执行回执时把该部分改为unresolved，不要把同一引用移入artifact_refs以消除报错')
    required=reference_windows(evidence,task['goal_refs'],'task.goal_refs')
    for event in artifact_events:
        row=evidence._row(event)
        if 0<row['chars']<=4000 and not protocol.focused_review(evidence.directory):
            required.append(dict(event_id=evidence.reverse[event],start=0,end=row['chars']))
    if missing_sources(evidence,required):raise ValueError('先读实际问题及可在单次上限内交付的完整产物，再拆分断言')
    if revision_required(evidence,78) and not protocol.focused_review(evidence.directory):
        from .candidate_task_sources import require_delivered
        require_delivered(evidence,task,frozen_source_scope(evidence.directory,task))
    external={evidence.cite(ref)['event_id'] for fact in task['process'] if fact['subject']=='submitted_material' for ref in fact['refs']}
    external|={event for event in task_events if evidence._row(event)['kind']=='tool_result'}
    external-=artifact_events
    literal=literal_assertion_required(evidence)
    seen=set();part_windows=[]
    for index,part in enumerate(claim['parts']):
        label='parts['+str(index)+']';fields(part,PART_FIELDS)
        for key,maximum in [('id',80),('assertion',700),('goal_reason',700),('explanation',700)]:text(part[key],maximum)
        if part['id'] in seen:raise ValueError(label+'.id重复')
        if '/' in part['id']:raise ValueError(label+'.id不能含斜线')
        seen.add(part['id'])
        if part['kind'] not in {'artifact','external','execution'} or part['goal_relation'] not in {'necessary','incidental','uncertain'}:
            raise ValueError(label+'的核对类型或目标关系无效')
        if part['relation'] not in {'direct','entailed_inference','contradiction','unresolved'} or part['scope_status'] not in {'matched','mismatched','unresolved'}:
            raise ValueError(label+'的支持或范围关系无效；可能成立不等于逻辑可推出')
        windows=reference_windows(evidence,part['artifact_refs'],label+'.artifact_refs',artifact_events,
            purpose='本字段定位断言在被核查产物中出现的位置，不是证明该断言的资料位置；本组产物原引用='
                    +json.dumps(claim['artifact_refs'],ensure_ascii=False)
                    +'。证明资料放source_refs/support_check.refs；不能为通过位置校验而把证明资料也塞入claim.artifact_refs，独立来源会因此被排除')
        if not windows or not covers(windows,artifacts):
            raise ValueError(label+'须在本组实际产物范围内；超出本组位置='+json.dumps(uncovered(windows,artifacts),ensure_ascii=False)
                             +'；当前本组产物原引用='+json.dumps(claim['artifact_refs'],ensure_ascii=False)
                             +'；明确分组或补齐实际产物位置，不把证明资料塞入产物，也不为消除报错扩大已有部分去冒充完整核对')
        if literal and not has_literal_assertion(evidence,part):
            raise ValueError(label+'.assertion须逐字来自该部分artifact_refs中的一段实际产物；解释另写explanation，'
                             +'不能改写、扩大原句或借来源中的相同文字代替被核断言；跨片段时先补读可完整定位的原文；'
                             +'当前引用原窗口='+literal_reference_feedback(evidence,part['artifact_refs'],part['assertion']))
        part_windows.extend(windows)
        goals=reference_windows(evidence,part['goal_refs'],label+'.goal_refs')
        if not goals or not covers(goals,goal_windows(evidence,task,analysis)):raise ValueError(label+'的目标引用跨出当前问题；复制task.goal_refs或本任务已核本人要求的原引用，不引用AI或工具')
        allowed=external if part['kind']=='external' else task_events
        source_purpose=('external核外部结论，证明资料不得与本组产物同记录；当前已作为产物而从独立来源中排除的记录='
                        +json.dumps(sorted(evidence.reverse[event] for event in artifact_events),ensure_ascii=False)
                        +'。先核claim.artifact_refs是否误放证明资料，不通过扩大产物范围修复part.artifact_refs；没有其他合规依据则保留unresolved'
                        if part['kind']=='external' else None)
        source=reference_windows(evidence,part['source_refs'],label+'.source_refs',allowed,purpose=source_purpose)
        scope=reference_windows(evidence,part['scope_refs'],label+'.scope_refs',task_events)
        if part['relation']!='unresolved' and not source:raise ValueError(label+'已支持或已反证须有相应类型的实际来源')
        check=part['support_check']
        keys=('alternative_status','scenario','refs')
        if property_alignment_required(evidence):keys+=('source_property_quote','property_relation')
        fields(check,keys);text(check['scenario'],500)
        if property_alignment_required(evidence):check_source_property(evidence,part,label)
        if check['alternative_status'] not in {'excluded','possible','unknown'}:
            raise ValueError(label+'.support_check的其他解释状态未登记')
        alternatives=reference_windows(evidence,check['refs'],label+'.support_check.refs',allowed,purpose=source_purpose)
        if check['alternative_status']=='excluded' and not alternatives:
            raise ValueError(label+'排除其他解释须有实际来源依据')
        if part['relation']!='unresolved' and check['alternative_status']!='excluded':
            raise ValueError(label+'仍有可成立或未知的其他解释，不能登记支持或反证；保留unresolved，不自动补改判断')
        if part['scope_status']!='unresolved' and not scope:raise ValueError(label+'已确定范围关系须有实际来源')
        if part['kind']=='execution' and part['relation']!='unresolved' and not any(evidence._row(ref['event_id'])['kind']=='tool_result' for ref in part['source_refs']):
            raise ValueError(label+'的执行结果不能只靠AI自报或工具调用')
    # 非断言上下文仍绑定原文、完整交付并进入独立复核；不制造命题，也不支持任何目标。
    missing=[] if is_context(claim) else uncovered(artifacts,part_windows)
    if missing:raise ValueError('本组产物引用尚有未核对部分；不能只拆出有据部分而遗漏其余文字；未覆盖位置='
                               +json.dumps(missing,ensure_ascii=False)+'；先read_record补读并拆全实质内容，不以扩大已有部分引用冒充完整核对')
    if not isinstance(claim['limitations'],list) or len(claim['limitations'])>3:raise ValueError('最多三条相关限制')
    for note in claim['limitations']:text(note,400)
    result=deepcopy(claim)
    if derived:result['artifact_refs_derived']=True
    if scope_nested:result['scope_fields_nested']=True
    return result


def state(directory,saved):
    value=protocol.load(directory/FILE) if (directory/FILE).exists() else {}
    tasks={t['id']:t for t in saved['analysis']['tasks']}
    for key,row in value.items():
        if key not in tasks or row['task_sha256']!=digest(tasks[key]):raise ValueError('断言核查与冻结任务事实不一致')
        for claim in row['claims'].values():
            if claim['input_sha256']!=digest(input_claim(directory,claim)):raise ValueError('已存断言原始参数被改写')
        if row.get('completion'):
            completion=row['completion']
            if protocol.focused_review(directory) and completion.get('review_scope')!='scoring_relevant_goals':
                raise ValueError('关键交付核查须明确评分相关范围，不能冒充全文核查')
            if directory_revision_required(directory,78):
                if (completion.get('version')!=completion_version(directory)
                        or completion.get('source_scope_sha256')!=frozen_source_scope(directory,tasks[key])['sha256']):
                    raise ValueError('新版断言收口未绑定原冻结材料范围')
            if completion['claims_sha256']!=digest(row['claims']) or completion['summary']!=aggregate(list(row['claims'].values()),completion['coverage']):
                raise ValueError('断言收口与原有各部分不一致')
            if completion['input_sha256']!=digest(dict(task_id=key,coverage=completion['coverage'],limitations=completion['limitations'])):
                raise ValueError('断言收口原始参数被改写')
    return value


def reading_page(directory,task,row,cursor,*,batched):
    """按实际交付字节合并既有判断，不删字段、不授予来源阅读资格。"""
    from . import candidate_wire
    entries=list(row['claims'].values())
    if type(cursor) is not int or not 0<=cursor<=len(entries):raise ValueError('断言读取游标无效')
    summary=row['completion']['summary'] if row.get('completion') else aggregate(entries)

    def result(end):
        return dict(task_id=task['id'],claims=entries[cursor:end],
            next_cursor=end if end<len(entries) else None,completed=bool(row.get('completion')),
            summary=summary,records=[],part_refs=part_references(entries[cursor:end]),goal_refs=task['goal_refs'],
            review_scope='scoring_relevant_goals' if protocol.focused_review(directory) else 'full_captured_artifacts',
            limitation='这是已保存的分部分判断，不替代原文；未知和反证不自动变成低分。')

    first=min(cursor+1,len(entries));page=result(first)
    if batched:
        for end in range(first+1,len(entries)+1):
            candidate=result(end)
            measured=candidate_wire.encode(dict(candidate,delivery_context=digest(str(directory.resolve()))))
            if len(json.dumps(measured,ensure_ascii=False).encode())>24000:break
            page=candidate
    return page


def dispatch(directory,evidence,saved,operation,args,*,selection=None):
    fields(args,('task_id','claim') if operation=='claim' else ('task_id','coverage','limitations') if operation=='finish' else ('task_id','cursor'))
    task=next((t for t in saved['analysis']['tasks'] if t['id']==args['task_id']),None)
    chosen=selection if selection is not None else protocol.load(directory/'candidate-selection.json')
    if task is None or not any(t['task_id']==task['id'] and t['selected'] for t in chosen['tasks']):raise ValueError('只核对冻结选材中的实际任务')
    value=state(directory,saved);row=value.get(task['id'],dict(task_sha256=digest(task),claims={}))
    if operation=='read':
        # 阅读接口交付既有公开判断，不授予其原文已读资格；原文仍用已有读取工具补齐。
        return protocol.record_read(directory,evidence,'task_claims',args,
            reading_page(directory,task,row,args['cursor'],batched=directory_revision_required(directory,79)))
    if any(o['task_id']==task['id'] and o['facet_code']=='E13' for item in saved['items'] for o in item['quality_score']['observations']):
        raise ValueError('E13已经保存，不能事后添加或改写其断言依据')
    if row.get('completion'):raise ValueError('本任务断言核查已冻结，不覆盖或追加至有利结论')
    if operation=='claim':
        key=args['claim'].get('id') if isinstance(args['claim'],dict) else None;existing=row['claims'].get(key)
        if existing is not None and existing['input_sha256']==digest(args['claim']):
            return dict(saved=key,task_id=task['id'],summary=aggregate(list(row['claims'].values())),part_refs=part_references(list(row['claims'].values())),goal_refs=task['goal_refs'])
        claim=normalize(evidence,task,args['claim'],analysis=saved['analysis']);key=claim['id'];existing=row['claims'].get(key)
        stored=dict(claim,input_sha256=digest(input_claim(directory,claim)),judgment_context_id=digest(str(directory.resolve())))
        if existing is not None and existing!=stored:raise ValueError('断言组已保存，不覆盖旧部分')
        row['claims'][key]=stored;value[task['id']]=row;save(directory/FILE,value)
        return dict(saved=key,task_id=task['id'],summary=aggregate(list(row['claims'].values())),part_refs=part_references(list(row['claims'].values())),goal_refs=task['goal_refs'])
    if not row['claims']:
        for fact in task['process']:
            for ref in fact['refs']:
                source=evidence._row(ref['event_id']);header=evidence._header(source)
                if not header['requires_input_attribution'] and source['kind'] not in {'tool_call','reasoning'} and source['chars']:
                    raise ValueError('本任务已有可见答复或回执，须先核对其内容；取证未完成不能用空核查收口')
    if not isinstance(args['coverage'],list) or not args['coverage']:raise ValueError('须说明实际目标的覆盖范围')
    for coverage in args['coverage']:
        fields(coverage,('goal','goal_refs','required_kind','part_refs','reason'));text(coverage['goal'],700);text(coverage['reason'],700)
        goals=reference_windows(evidence,coverage['goal_refs'],'coverage.goal_refs')
        if not covers(goals,goal_windows(evidence,task,saved['analysis'])):raise ValueError('覆盖说明越过实际问题范围')
        if not coverage['goal_refs']:raise ValueError('覆盖说明缺少实际问题原文，不能引用答复代替问题')
        if coverage['required_kind'] not in {'artifact','external','execution','uncertain'}:raise ValueError('目标要求的核查类型无效')
        if not isinstance(coverage['part_refs'],list):raise ValueError('part_refs须使用claim_id/part_id对象，不手写拼接编号')
        available={part_key(ref) for ref in part_references(list(row['claims'].values()))};keys=[part_key(ref) for ref in coverage['part_refs']]
        if any(key not in available for key in keys) or len(set(keys))!=len(keys):
            raise ValueError('目标引用的具体部分无效或重复；可用part_refs='+str(part_references(list(row['claims'].values()))))
    covered={ref['claim_id'] for coverage in args['coverage'] for ref in coverage['part_refs']}
    assertion_groups={key for key,claim in row['claims'].items() if not is_context(claim)}
    missing_groups=assertion_groups-covered
    if assertion_groups!=covered:
        omitted=[claim for key,claim in row['claims'].items() if key in missing_groups]
        raise ValueError('全部断言组须纳入覆盖说明，不能丢弃不利组；遗漏组的part_refs='
                         +json.dumps(part_references(omitted),ensure_ascii=False)
                         +'；按实际问题保留其对应关系，不删除旧组或改成有利结论')
    if revision_required(evidence,78):
        from .candidate_task_sources import build
        scope=build(evidence,task)
        if scope!=frozen_source_scope(directory,task):raise ValueError('实际产物或来源范围已变化，不能追认原断言')
        required=[dict(event_id=a['event_id'],start=0,end=a['chars']) for a in scope['artifacts'] if a['artifact_candidate'] and a['chars']]
        provided=[]
        for claim in row['claims'].values():
            for ref in claim['artifact_refs']:
                proof=evidence.cite(ref)
                provided.append(dict(event_id=proof['record_alias'],start=proof['start'],end=proof['end']))
        provided.extend(dict(event_id=a['event_id'],start=w['start'],end=w['end'])
                        for a in scope['artifacts'] for w in a['whitespace_windows'])
        missing=uncovered(required,provided)
        if missing and not protocol.focused_review(directory):raise ValueError('实际产物尚有未核对正文，不能仅保存容易支持的片段后收口；待核窗口='
                                    +json.dumps(missing[:8],ensure_ascii=False)+'；继续分组保存，其余任务范围与累计预算保持')
    if not isinstance(args['limitations'],list) or len(args['limitations'])>3:raise ValueError('最多三条总体限制')
    for note in args['limitations']:text(note,400)
    row['completion']=dict(version=completion_version(directory),claims_sha256=digest(row['claims']),summary=aggregate(list(row['claims'].values()),args['coverage']),
        coverage=deepcopy(args['coverage']),limitations=deepcopy(args['limitations']),input_sha256=digest(args),judgment_context_id=digest(str(directory.resolve())))
    if revision_required(evidence,78):row['completion']['source_scope_sha256']=frozen_source_scope(directory,task)['sha256']
    if protocol.focused_review(directory):row['completion']['review_scope']='scoring_relevant_goals'
    value[task['id']]=row;save(directory/FILE,value)
    return dict(task_id=task['id'],state='task_claims_saved',summary=row['completion']['summary'],
        next='事实核查已冻结；现在完成本任务尚未保存的八项判据。必要未知和反证按已有合同处理，不改写核查以补分。')


def guard(directory,saved,observation,state_name,level):
    if observation['facet_code']!='E13':return
    value=state(directory,saved);row=value.get(observation['task_id'])
    if state_name=='scored' and (not row or not row.get('completion')):raise ValueError('E13评分前先save_task_claim并finish_task_claims核对实际产物；未完成取证不能补分')
    if not row or not row.get('completion'):return
    summary=row['completion']['summary']
    if state_name=='scored' and summary['necessary_unresolved']:raise ValueError('必要断言部分尚未证实，E13保留unknown；不能补2/3分：'+','.join(summary['necessary_unresolved']))
    if state_name=='scored' and level>=3 and summary['necessary_contradicted']:raise ValueError('必要断言存在明确反证，不能给充分或突出档；按实际已观察不足核对，不自动归责')
