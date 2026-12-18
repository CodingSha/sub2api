"""协作过程产物的结构与引文合同；程序通过不等于语义正确。"""
import json
from .inventory import save
from .timeline import digest


VERSION = 'zhiyongli-process-analysis-20261127.4'
LEGACY_VERSION='zhiyongli-process-analysis-20261127.3'
FACT_STAGES={'current_instruction','provided_material','explicit_choice','test_design','feedback_response',
             'result_decision','future_requirement','unresolved','agent_execution','background'}
ITEMS = {'P1','P2','P3','M1','M2','M3','J1','J2','J3','E1','E2','E3'}


def fields(value, required):
    if not isinstance(value, dict) or set(value) != set(required):
        actual = set(value) if isinstance(value, dict) else set()
        raise ValueError('结构字段不符合合同；缺少='+','.join(sorted(set(required)-actual))+
                         '；多余='+','.join(sorted(actual-set(required))))


def text(value, maximum=5000):
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise ValueError('说明文字为空或超出范围')


def array(value, maximum=100):
    if not isinstance(value, list) or len(value) > maximum:raise ValueError('数组超出范围')


def source_bound_attributions(evidence):
    """104候选按冻结输入集合约束累计归属；旧合同保持100条上限。"""
    marker=evidence.directory/'candidate-policy.json'
    if not marker.exists():return False
    version=json.loads(marker.read_text()).get('version','')
    if not version.startswith('zhiyongli-evidence-candidate-'):return False
    date,revision=version.removeprefix('zhiyongli-evidence-candidate-').split('.')
    return date>'20261210' or date=='20261210' and int(revision)>=104


def validate(value, evidence, proofs=None, *, partial=False):
    # 校验不写状态；返回前复核回执稳定性，避免每个重复引用都扫描全部文件。
    with evidence.citation_validation():
        return _validate(value,evidence,proofs,partial=partial)


def _validate(value, evidence, proofs=None, *, partial=False):
    fields(value, ('version','case_id','input_attributions','tasks','judgments','limitations'))
    if value['version'] not in {VERSION,LEGACY_VERSION} or value['case_id'] != evidence.manifest['case_id']:
        raise ValueError('产物版本或冻结范围不符')
    keys=evidence.aliases
    if partial:
        # 分段保存只核本次已提交的来源；最终全量提交仍核全部候选输入。
        def referenced(item):
            if isinstance(item,list):
                for child in item:yield from referenced(child)
            elif isinstance(item,dict):
                if 'event_id' in item:yield item['event_id']
                for child in item.values():yield from referenced(child)
        keys={key for key in referenced(value) if key in evidence.aliases}
    headers = {key:evidence._header(evidence._row(key)) for key in keys}
    errors = []

    def refs(values, required=False, text_required=False, label='引用'):
        array(values, 20)
        if required and not values:errors.append(label+'：主张缺少实际读取的引文')
        for index,ref in enumerate(values):
            try:
                normalized = evidence.cite(ref)
            except ValueError as error:
                errors.append(label+'['+str(index)+']：'+str(error))
                continue
            if proofs is not None:proofs[digest(ref)] = normalized
        if text_required and not any('span_id' in r or isinstance(r.get('quote'), str) and r['quote'].strip() for r in values):
            errors.append(label+'：本人行为的判断须有已读文本，不能只用元数据观察')

    inputs = {key for key, row in headers.items() if row['requires_input_attribution']}
    # 分段校验只缩小本次实际引用的来源集合，不能把这部分集合的数量当成
    # 整个累计归属上限；否则已有大批归属在追加一条时会先触发容量错误，
    # 把真正的“不是候选输入”或引用错误遮住。
    if source_bound_attributions(evidence):
        candidate_inputs = {
            key for key in evidence.aliases
            if evidence._header(evidence._row(key))['requires_input_attribution']
        }
        input_limit = max(len(candidate_inputs), len(value['input_attributions'])) if partial else len(candidate_inputs)
    else:
        input_limit = 100
    array(value['input_attributions'], input_limit)
    attributed = {}
    for item in value['input_attributions']:
        fields(item, ('event_id','kind','reason','refs'))
        if item['event_id'] not in inputs:
            raise ValueError('input_attributions/'+item['event_id']+'不是候选请求；本范围需处置='+','.join(sorted(inputs)))
        if item['event_id'] in attributed:raise ValueError('输入归属重复：'+item['event_id'])
        if item['kind'] not in {'person_instruction','provided_material','agent_control','mixed','uncertain'}:
            raise ValueError('未知输入归属')
        text(item['reason']); refs(item['refs'], required=headers[item['event_id']]['usable_content'],label='input_attributions/'+item['event_id']+'/refs')
        if any(ref['event_id'] != item['event_id'] for ref in item['refs']):raise ValueError('输入归属必须引用本段')
        attributed[item['event_id']] = item['kind']
    if not partial and set(attributed) != inputs:raise ValueError('未逐条处置所有候选输入')

    array(value['tasks'], 30)
    tasks = set()
    for task in value['tasks']:
        fields(task, ('id','title','goal','goal_state','goal_refs','process','outcome','outcome_refs','limitations'))
        text(task['id'], 80); text(task['title'], 200); text(task['goal'])
        if task['id'] in tasks:raise ValueError('任务ID重复')
        tasks.add(task['id'])
        if task['goal_state'] not in {'observed','inferred','unresolved'}:raise ValueError('目标状态非法')
        refs(task['goal_refs'], required=task['goal_state'] == 'observed',label=task['id']+'/goal_refs')
        array(task['process'], 100)
        fact_ids=set()
        for fact_index,fact in enumerate(task['process']):
            fields(fact, ('id','evidence_stage','subject','text','refs') if value['version']==VERSION else ('subject','text','refs'))
            if value['version']==VERSION:
                text(fact['id'],80)
                if fact['id'] in fact_ids or fact['evidence_stage'] not in FACT_STAGES:raise ValueError('事实编号重复或证据阶段未登记')
                fact_ids.add(fact['id'])
                if fact['subject'] in {'assistant_claim','tool_feedback'} and fact['evidence_stage']!='agent_execution':
                    raise ValueError('AI或工具过程须声明agent_execution，不能记为本人的选择或执行；请将evidence_stage改为agent_execution，只有本人在反馈后的实际回应才可使用feedback_response')
            if fact['subject'] not in {'person_instruction','submitted_material','assistant_claim','tool_feedback','background','unknown'}:
                raise ValueError('过程主体非法')
            label=task['id']+'/process/'+str(fact_index)
            text(fact['text']); refs(fact['refs'], required=True,label=label+'/refs')
            if any(headers.get(ref['event_id'],{}).get('context_only') for ref in fact['refs']) and fact['subject']!='background':
                errors.append(label+'：历史重传只作背景，不能登记为本时段的新行为或执行')
            if fact['subject'] == 'person_instruction' and not any(attributed.get(r['event_id']) in {'person_instruction','mixed'} for r in fact['refs']):
                errors.append(label+'：本人决定缺少已处置的指令原文；请改为引用kind=person_instruction/mixed的候选输入，或将主体改为submitted_material/unknown并保留归属限制')
            if fact['subject']=='person_instruction':
                for ref in fact['refs']:
                    interaction=headers.get(ref['event_id'],{}).get('human_interaction')
                    if interaction:
                        proof=evidence.cite(ref)
                        if not any(answer['start']<=proof.get('start',-1) and proof.get('end',10**9)<=answer['end'] for answer in interaction['answers']):
                            errors.append(label+'：人机问答的本人事实只引用A编号回答片段，不能把AI问题或选项当作本人设计')
            if fact['subject']=='person_instruction' and any(headers.get(r['event_id'],{}).get('kind')=='draft' for r in fact['refs']):
                errors.append(label+'：未发送草稿不能证明已提交的本人决定；只可另记未决背景')
            if fact['subject'] == 'assistant_claim' and any(headers.get(r['event_id'],{}).get('protocol_role') != 'assistant' for r in fact['refs']):
                errors.append(label+'：AI自报引用了其他主体；请只引用protocol_role=assistant的记录，用户转述日志和工具返回必须改为submitted_material或tool_feedback')
            if fact['subject'] == 'tool_feedback' and any(headers.get(r['event_id'],{}).get('kind') != 'tool_result' for r in fact['refs']):
                errors.append(label+'：工具反馈须引用tool_result（真实kind=tool_result记录）；若原文来自用户消息，请改为subject=submitted_material、evidence_stage=provided_material')
        text(task['outcome']); refs(task['outcome_refs'],label=task['id']+'/outcome_refs'); array(task['limitations'], 30)
        for note in task['limitations']:text(note)

    array(value['judgments'], 40)
    seen = set()
    for judgment in value['judgments']:
        fields(judgment, ('id','task_id','item_code','need','behavior','reason','effect','support','counter','responsibility','limitations'))
        text(judgment['id'], 80)
        if judgment['id'] in seen or judgment['task_id'] not in tasks or judgment['item_code'] not in ITEMS:
            raise ValueError('判定点ID、任务或分项非法')
        seen.add(judgment['id'])
        for name in ('need','behavior','reason'):text(judgment[name])
        if judgment['effect'] not in {'support','shortfall','unresolved'}:raise ValueError('判定作用非法')
        refs(judgment['support'], required=True, text_required=True,label=judgment['id']+'/support')
        refs(judgment['counter'],label=judgment['id']+'/counter')
        if judgment['effect'] in {'support','shortfall'} and not any(
                attributed.get(r['event_id']) in {'person_instruction','provided_material','mixed'} for r in judgment['support']):
            errors.append(judgment['id']+'：有向评价缺少本人输入依据；自动控制与归属未决不能直接计分')
        responsibility = judgment['responsibility']
        if judgment['effect'] == 'shortfall':
            fields(responsibility, ('knowable','controllable','alternative','impact','refs'))
            for name in ('knowable','controllable','alternative','impact'):text(responsibility[name])
            refs(responsibility['refs'], required=True,label=judgment['id']+'/responsibility/refs')
            if not any(('quote' in ref or 'span_id' in ref) and attributed.get(ref['event_id']) in {'person_instruction','mixed'}
                       for ref in responsibility['refs']):
                errors.append(judgment['id']+'：可归责不足须引用本人明确决定；不能仅以AI追问、材料缺失或报错推断责任')
        elif responsibility is not None:raise ValueError('非不足判断不能附加可归责缺口')
        array(judgment['limitations'], 30)
        for note in judgment['limitations']:text(note)
    array(value['limitations'], 30)
    for note in value['limitations']:text(note)
    if errors:raise ValueError('\n'.join(dict.fromkeys(errors)))
    return dict(structural_validation='passed', semantic_validation='not_independently_verified',
                input_records=len(inputs), tasks=len(tasks), judgments=len(seen))


def submit(value, evidence):
    if (evidence.directory/'review-required.json').exists():raise ValueError('本次已转待复核，禁止继续自动修补')
    attempts = evidence.directory/'submissions'; attempts.mkdir(exist_ok=True, mode=0o700)
    number = len(list(attempts.glob('attempt-*.json')))+1
    proofs = {}
    try:
        result = validate(value, evidence, proofs)
    except ValueError as error:
        save(attempts/('attempt-'+str(number)+'.json'), dict(value=value,error=str(error)))
        if number >= 2:
            save(evidence.directory/'review-required.json', dict(state='needs_review',attempts=number,reason=str(error)))
        raise
    save(attempts/('attempt-'+str(number)+'.json'), dict(value=value,validation=result))
    destination = evidence.directory/'submitted.json'
    if destination.exists():
        if json.loads(destination.read_text()) != value:raise ValueError('本次已有提交，不能静默改写')
        return result
    save(destination, value)
    save(evidence.directory/'citations.json', proofs)
    save(evidence.directory/'coverage.json', evidence.coverage())
    save(evidence.directory/'validation.json', dict(result,candidate_sha256=digest(value)))
    return result


def stage(operation, args, evidence):
    """所有保存参数错误统一计次，不让字段/数量错误绕过有限纠正。"""
    try:return _stage(operation,args,evidence)
    except ValueError as error:
        stages=evidence.directory/'stages';stages.mkdir(exist_ok=True,mode=0o700)
        number=len(list(stages.glob('*.json')))+1
        save(stages/(str(number)+'.json'),dict(operation=operation,args=args,error=str(error)))
        failures=sum('error' in json.loads(path.read_text()) for path in stages.glob('*.json'))
        # 抽样交付有独立请求与耗时上限；不同记录的可纠正错误不应在第二次就丢弃整份报告。
        limit=6 if evidence.manifest.get('sampling') else 2
        if failures>=limit:save(evidence.directory/'review-required.json',dict(state='needs_review',reason=str(error),save_error_limit=limit))
        raise


def explicit_source_stages(evidence):
    marker=evidence.directory/'candidate-policy.json'
    version=json.loads(marker.read_text()).get('version','') if marker.exists() else ''
    if not version.startswith('zhiyongli-evidence-candidate-'):return False
    date,_,revision=version.removeprefix('zhiyongli-evidence-candidate-').partition('.')
    return revision.isdecimal() and (date>'20261210' or date=='20261210' and int(revision)>=109)


def source_fact(value, fact, evidence):
    """仅为新事实工具从已核来源派生主体；不修改旧候选或已保存事实。"""
    if 'evidence_stage' in fact:
        if not explicit_source_stages(evidence):
            raise ValueError('旧冻结事实工具不接受显式证据阶段')
        fields(fact,('id','text','refs','evidence_stage'))
        requested=fact['evidence_stage']
        if requested not in FACT_STAGES:raise ValueError('证据阶段未登记')
        # 只转换字段表达；主体仍由既有来源规则派生，不能靠填写阶段改变来源。
        hint=None if requested in {'agent_execution','background','unresolved'} else requested
        result=source_fact(value,dict(id=fact['id'],text=fact['text'],refs=fact['refs'],person_stage=hint),evidence)
        if result['evidence_stage']!=requested:
            raise ValueError('声明阶段与已核来源不符：实际为'+result['evidence_stage'])
        return result
    fields(fact,('id','text','refs','person_stage'))
    person_stages=FACT_STAGES-{'agent_execution','background'}
    stage_hint=fact['person_stage']
    if stage_hint is not None and stage_hint not in person_stages:
        raise ValueError('person_stage只能是本人证据阶段或null')
    array(fact['refs'],2)
    if not fact['refs']:raise ValueError('事实须引用实际已读来源')
    kinds={row['event_id']:row['kind'] for row in value['input_attributions']}
    roles=set();proofs=[]
    for ref in fact['refs']:
        proof=evidence.cite(ref)
        proofs.append(proof)
        alias=evidence.reverse[proof['event_id']]
        header=evidence._header(evidence._row(alias));kind=kinds.get(alias)
        if header.get('context_only') or header['kind']=='draft':role=('background','background')
        elif header.get('human_interaction'):
            if kind in {'person_instruction','mixed','provided_material'}:
                if not any(answer['start']<=proof.get('start',-1) and proof.get('end',10**9)<=answer['end'] for answer in header['human_interaction']['answers']):
                    raise ValueError('人机问答的本人事实须引用A编号回答片段，不能引用AI问题或选项')
                role=(('submitted_material','provided_material') if kind=='provided_material' or stage_hint=='provided_material'
                      else ('person_instruction',stage_hint or 'unresolved'))
            else:role=('unknown','unresolved')
        elif header['kind']=='tool_result':role=('tool_feedback','agent_execution')
        elif header['protocol_role']=='assistant':role=('assistant_claim','agent_execution')
        elif kind=='agent_control':role=('background','background')
        elif kind=='provided_material':role=('submitted_material','provided_material')
        elif kind in {'person_instruction','mixed'}:
            role=('submitted_material','provided_material') if stage_hint=='provided_material' else ('person_instruction',stage_hint or 'unresolved')
        else:role=('unknown','unresolved')
        if role[0] not in {'person_instruction','submitted_material'} and stage_hint is not None:
            raise ValueError('该来源不是本人输入，person_stage必须为null；不能把AI、工具或自动控制标成本人行动')
        if kind=='provided_material' and stage_hint not in {None,'provided_material'}:
            raise ValueError(f"事实{fact['id']}/引用{alias}：提交材料不能改成本人已执行的选择或反馈；"
                             '该引用已登记为provided_material。本人指令须单独引用，辅助材料另记为材料事实，不要改动无关事实的阶段。')
        roles.add(role)
    if len(roles)!=1:
        raise ValueError('一条事实的主证据来自不同主体，请分条保存；不能以AI或工具旁证替代本人输入')
    subject,evidence_stage=roles.pop()
    if subject in {'person_instruction','submitted_material'} and not any('quote' in proof for proof in proofs):
        raise ValueError('本人事实或提交材料必须有实际交付的文本，元数据出现关系不能替代正文')
    return dict(id=fact['id'],text=fact['text'],refs=fact['refs'],subject=subject,evidence_stage=evidence_stage)


def _stage(operation, args, evidence):
    """模型分段写事实，程序按ID组装；所有修改、失败和最终原文证明均保留。"""
    path=evidence.directory/'staged.json'
    if (evidence.directory/'review-required.json').exists():raise ValueError('本次已转待复核')
    if (evidence.directory/'submitted.json').exists():raise ValueError('本次已完成提交')
    saved=json.loads(path.read_text()) if path.exists() else None
    value=saved.get('value',saved) if saved else dict(version=VERSION,
        case_id=evidence.manifest['case_id'],input_attributions=[],tasks=[],judgments=[],limitations=[])
    completion=dict(saved.get('task_completion',{})) if saved and 'value' in saved else {t['id']:True for t in value['tasks']}
    original_operation=operation;original_args=args
    if operation in {'save_task_header','append_task_facts','append_fact_observations','save_task_outcome','finish'}:evidence.require_page_attributions()
    if operation=='append_fact_observations':
        fields(args,('task_id','facts'));array(args['facts'],3)
        if not args['facts']:raise ValueError('至少提交一条事实观察')
        args=dict(task_id=args['task_id'],facts=[source_fact(value,fact,evidence) for fact in args['facts']])
        operation='append_task_facts'
    if operation=='finish':
        fields(args,('limitations',));value['limitations']=args['limitations']
        if any(not completion.get(task['id']) for task in value['tasks']):raise ValueError('任务结果与边界尚未分段提交完成')
        return submit(value,evidence)
    task_operations={'save_task_header','append_task_facts','save_task_outcome'}
    if operation not in {'save_input','save_inputs','save_task','save_judgments'}|task_operations:raise ValueError('未知分段保存操作')
    if operation=='save_input':
        fields(args,('event_id','kind','reason','refs'));text(args['reason'],300);array(args['refs'],2)
        if not args['refs']:raise ValueError('单条输入归属须有1至2个真实来源引用')
        args=dict(items=[args]);operation='save_inputs'
    elif operation=='save_task_header':
        fields(args,('id','title','goal','goal_state','goal_refs'))
        if any(task['id']==args['id'] for task in value['tasks']):raise ValueError('任务头已存在，请追加事实或结果')
        args=dict(task=dict(args,process=[],outcome='结果与边界尚未提交',outcome_refs=[],limitations=[]))
        completion[args['task']['id']]=False;operation='save_task'
    elif operation in {'append_task_facts','save_task_outcome'}:
        fields(args,('task_id','facts') if operation=='append_task_facts' else ('task_id','outcome','outcome_refs','limitations'))
        current=next((dict(task) for task in value['tasks'] if task['id']==args['task_id']),None)
        if current is None:raise ValueError('须先提交任务头')
        if operation=='append_task_facts':
            array(args['facts'],3)
            for fact in args['facts']:
                text(fact.get('text'),400);array(fact.get('refs'),2)
            current['process']=[*current['process'],*args['facts']]
        else:
            current.update({key:args[key] for key in ('outcome','outcome_refs','limitations')})
            completion[current['id']]=True
        args=dict(task=current);operation='save_task'
    elif operation=='save_task':completion[args.get('task',{}).get('id')]=True
    field,key=('input_attributions','event_id') if operation=='save_inputs' else ('tasks','id') if operation=='save_task' else ('judgments','id')
    fields(args,('task',) if operation=='save_task' else ('items',))
    items=[args['task']] if operation=='save_task' else args['items']
    array(items,10 if operation=='save_inputs' else 3)
    changes={}
    for item in items:
        if not isinstance(item,dict) or not isinstance(item.get(key),str) or item[key] in changes:
            raise ValueError('分段条目缺少唯一ID')
        changes[item[key]]=item
    current={item[key]:item for item in value[field]};current.update(changes)
    value[field]=list(current.values())
    stages=evidence.directory/'stages';stages.mkdir(exist_ok=True,mode=0o700)
    number=len(list(stages.glob('*.json')))+1
    validate(value,evidence,partial=True)
    save(stages/(str(number)+'.json'),dict(operation=original_operation,args=original_args,validation='passed'))
    save(path,dict(value=value,task_completion=completion))
    return dict(saved_field=field,saved_ids=list(changes),total=len(current),
                pending_input_ids=evidence.pending_input_attributions(),
                state='staged_not_submitted',semantic_validation='not_independently_verified')
