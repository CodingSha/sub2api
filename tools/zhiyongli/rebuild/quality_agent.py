"""同一Pi会话完成全周期取证和24判据评价；不接收模型直接给分。"""
import copy
import json
from pathlib import Path
import sys

from . import task_agent
from .analysis import fields, text, validate
from .evidence import Evidence
from .inventory import save
from .quality_rule import VERSION, ITEM_CODES, LEVEL_NAMES, LEVEL_SCORES, rubric
from .report import assemble
from .task_quality_scores import aggregate
from .timeline import digest


def fact_refs(facts, ids, *, selectors=False):
    if selectors:
        if (not isinstance(ids,list) or len({digest(value) for value in ids})!=len(ids)
                or any(not isinstance(value,str) and not (isinstance(value,dict) and set(value)=={'fact_id','ref_index'}) for value in ids)):
            raise ValueError('能力依据须为不重复的本任务事实编号或明确的fact_id/ref_index')
        from .candidate_payload import references
        return references(ids,facts)
    if not isinstance(ids, list) or any(not isinstance(key,str) for key in ids) or len(ids) != len(set(ids)) or any(key not in facts for key in ids):
        raise ValueError('须引用本任务内唯一的已保存事实编号')
    return list({digest(ref): ref for key in ids for ref in facts[key]['refs']}.values())


def gain_span(evidence, gain):
    proof = evidence.cite(gain['source_id'])
    quote = gain['quote']
    if len(quote) < 8 or len(quote) > 300 or proof.get('quote', '').count(quote) != 1:
        raise ValueError('突出改善摘句须在实际已读引用中唯一出现，8至300字')
    start = proof['start'] + proof['quote'].index(quote)
    return proof['body_sha256'], start, start + len(quote)


def eligible_primary_fact_ids(facts, item_code, *, definition=None):
    """只计算有分判断的主体与阶段准入，不证明行为、质量或原文已交付。"""
    definition = rubric() if definition is None else definition
    eligible = {stage for item in definition['items'] if item['item_code'] == item_code
                for facet in item['observation_facets'] for stage in facet['eligible_stages']}
    return {key for key, fact in facts.items()
            if fact['subject'] in {'person_instruction', 'submitted_material'}
            and fact['evidence_stage'] in eligible}


def observation(evidence, saved, item_code, row, gains):
    fields(row, ('task_id','facet_code','state','level','reason','fact_ids','context_fact_ids',
                 'evidence_state','evidence_note','limitations','responsibility','excellence'))
    definition = rubric()
    facet = definition['quality_facets'].get(row['facet_code'])
    if not facet or facet['item_code'] != item_code:
        raise ValueError('判据不属于当前子项')
    task = next((task for task in saved['analysis']['tasks'] if task['id'] == row['task_id']), None)
    if task is None:
        raise ValueError('评价必须指向已保存且可核原文的任务')
    facts = {fact['id']: fact for fact in task['process']}
    primary = fact_refs(facts, row['fact_ids'])
    context = fact_refs(facts, row['context_fact_ids'])
    if row['state'] not in {'scored','unobservable','not_applicable'}:
        raise ValueError('判据状态未登记')
    scored = row['state'] == 'scored'
    if scored and (type(row['level']) is not int or row['level'] not in LEVEL_SCORES):
        raise ValueError('表现等级须为0至4整数')
    if not scored and row['level'] is not None:
        raise ValueError('缺证与不适用不得补等级')
    if row['evidence_state'] not in {'sufficient','partial','insufficient'}:
        raise ValueError('证据状况未登记')
    if scored:
        if not primary or row['evidence_state'] == 'insufficient':
            raise ValueError('没有本人对应行为或证据不足时不得给等级')
        eligible = eligible_primary_fact_ids(facts, item_code, definition=definition)
        invalid = [key for key in row['fact_ids'] if key not in eligible]
        if invalid:
            raise ValueError(f"{row['task_id']}/{row['facet_code']}本人依据不适用："+','.join(f"{key}={facts[key]['subject']}/{facts[key]['evidence_stage']}" for key in invalid)+'；未在当前子项登记阶段的材料、未知主体及AI/工具事实移至context_fact_ids，fact_ids只保留合法本人依据，不能降低等级来绕过主体核验')
    for ref in [*primary, *context]:
        evidence.cite(ref)
    for key in ('reason','evidence_note'):
        text(row[key], 700)
    if len(row['limitations']) > 3:
        raise ValueError('仅保留最多三条相关资料边界')
    for limit in row['limitations']:
        text(limit, 400)
    result = dict(copy.deepcopy(row), task_title=task['title'], refs=[*primary,*context], case_ids=[],
                  level_name=LEVEL_NAMES[row['level']] if scored else None,
                  score=str(LEVEL_SCORES[row['level']])+'.0' if scored else None)
    if scored and row['level'] <= 1:
        fields(row['responsibility'], ('knowable','controllable','alternative','impact'))
        for value in row['responsibility'].values():
            text(value, 700)
        result['responsibility'] = dict(row['responsibility'], refs=primary)
    elif row['responsibility'] is not None:
        raise ValueError('正证、缺证和不适用不新增不足归责')
    if scored and row['level'] == 4:
        gain = row['excellence']
        fields(gain, ('baseline','baseline_fact_ids','improvement','why_exceptional','fact_id','quote'))
        for key in ('baseline','improvement','why_exceptional'):
            text(gain[key], 700)
        baseline = fact_refs(facts, gain['baseline_fact_ids'])
        candidates = fact_refs(facts, [gain['fact_id']])
        if not baseline:
            raise ValueError('突出改善必须有本任务常规基线的依据')
        source = next((ref for ref in candidates if evidence.cite(ref).get('quote','').count(gain['quote']) == 1), None)
        if source is None:
            raise ValueError('突出改善原句不在本任务已读事实中')
        result['excellence'] = dict(baseline=gain['baseline'],baseline_refs=baseline,improvement=gain['improvement'],
                                    why_exceptional=gain['why_exceptional'],source_id=source,quote=gain['quote'])
        body, start, end = gain_span(evidence,result['excellence'])
        identity = task['id'], body
        if any(start < b and a < end for a,b in gains.get(identity, [])):
            raise ValueError('同一突出改善原句不能重复支撑多个最高等级')
        gains.setdefault(identity, []).append((start,end))
    elif row['excellence'] is not None:
        raise ValueError('非最高等级不填突出改善证明')
    return result


def capability(evidence, saved, row, *, allow_generic_tool=False,select_case_refs=False):
    fields(row, ('id','task_id','capability_kind','capability_name','workflow_origin','trigger_mode','trigger',
                 'trigger_fact_ids','definition','definition_fact_ids','execution_state','steps',
                 'execution_fact_ids','effect','limitations'))
    task = next((task for task in saved['analysis']['tasks'] if task['id'] == row['task_id']), None)
    if not task:
        raise ValueError('能力应用须指向已保存任务')
    facts = {fact['id']: fact for fact in task['process']}
    kinds = {'skill','mcp','workflow','direct_model'} | ({'tool'} if allow_generic_tool else set())
    if row['capability_kind'] not in kinds or row['workflow_origin'] not in {'personal_preset','existing_workflow','agent_planned','none'}:
        raise ValueError('能力或工作流种类未登记')
    if row['trigger_mode'] not in {'command','named_language','task_implicit','agent_selected','standing_delegation','direct_request','activation_observed'}:
        raise ValueError('触发方式未登记')
    states = {'planned','invoked','partial','completed','failed','not_recorded'}
    if row['execution_state'] not in states:
        raise ValueError('应用执行状态未登记')
    result = {key:value for key,value in row.items() if not key.endswith('_fact_ids') and key != 'task_id'}
    result.update(task=task['title'],goal=task['goal'])
    for name in ('trigger','definition','execution'):
        result[name+'_refs'] = fact_refs(facts,row[name+'_fact_ids'],selectors=select_case_refs)
    # 复合事实可同时引用用户和工具；触发依据只取其中的用户/委托部分。
    from .publication_repair import human_trigger
    result['trigger_refs'] = [ref for ref in result['trigger_refs']
                              if human_trigger(evidence._header(evidence._row(ref['event_id'])))]
    if row['workflow_origin'] == 'personal_preset' and not result['definition_refs']:
        raise ValueError('个人预设须有实际定义或约定，不能把AI临时组织冒称个人沉淀')
    result['steps'] = []
    for step in row['steps']:
        fields(step, ('name','state','fact_ids'))
        if step['state'] not in states:
            raise ValueError('能力步骤状态未登记')
        result['steps'].append(dict(name=step['name'],state=step['state'],refs=fact_refs(facts,step['fact_ids'],selectors=select_case_refs)))
    from .efficiency import validate_case
    validate_case(evidence,result,saved_facts=True,allow_generic_tool=allow_generic_tool)
    result['use_role']='applied'
    result['task_id']=task['id']
    return result


def prepare_item(directory, evidence, saved, args, *, append=False,allow_generic_tool=False,select_case_refs=False):
    fields(args, ('item_code','observations','capability_cases'))
    code = args['item_code']
    previous = next((item for item in saved['items'] if item['item_code'] == code), None)
    if code not in ITEM_CODES or previous is not None and not append:
        raise ValueError('子项未知或已完成，不重复评审')
    if not isinstance(args['observations'],list) or len(args['observations'])>12 or not isinstance(args['capability_cases'],list) or len(args['capability_cases'])>4:
        raise ValueError('每项最多4个完整代表任务、12条判据和4个实际应用案例；已存事实保留可查')
    if not args['observations'] and saved['analysis']['tasks'] and not append:
        raise ValueError('已有任务不能提交空判据；请选择相关任务逐项说明质量、缺证或不适用，预算不足属于执行未完成，不是员工缺证')
    gains = {}
    for item in saved['items']:
        for old in item.get('quality_score',{}).get('observations',[]):
            if old.get('excellence'):
                body,a,b = gain_span(evidence,old['excellence'])
                gains.setdefault((old['task_id'],body),[]).append((a,b))
    rows=[];errors=[]
    for row in args['observations']:
        try:rows.append(observation(evidence,saved,code,row,gains))
        except (ValueError,KeyError,TypeError) as error:
            errors.append(f"{row.get('task_id','?')}/{row.get('facet_code','?')}：{error}")
    cases=[]
    for row in args['capability_cases']:
        try:cases.append(capability(evidence,saved,row,allow_generic_tool=allow_generic_tool,select_case_refs=select_case_refs))
        except (ValueError,KeyError,TypeError) as error:
            errors.append(f"能力案例{row.get('id','?')}/任务{row.get('task_id','?')}：{error}")
    if errors:
        raise ValueError('本次未保存；请一次修正以下全部问题后重交该子项：'+json.dumps(errors,ensure_ascii=False))
    facets = [key for key,facet in rubric()['quality_facets'].items() if facet['item_code'] == code]
    for task_id in {row['task_id'] for row in rows}:
        if {row['facet_code'] for row in rows if row['task_id'] == task_id} != set(facets):
            raise ValueError('同一子项中的每个候选任务须处置三个判据，缺证与不适用不补分')
    if not append and (not rows or all(row['state'] != 'scored' for row in rows)):
        if not task_agent.all_control(evidence,saved) and len(task_agent.search_proofs(evidence,code)) < 2:
            raise ValueError('整项缺证前须完成两组全量检索，不能把尚未取证当作缺证')
    if not code.startswith('E') and args['capability_cases']:
        raise ValueError('仅E子项登记能力应用')
    if code=='E2':
        # 同周期同任务的实际应用已经核过，不让模型重新抄写一遍案例和原文定位。
        relevant={row['task_id'] for row in rows}
        inherited={case['id']:case for item in saved['items'] if item['item_code']=='E1'
                   for case in item.get('efficiency_cases',[]) if case['task_id'] in relevant}
        for case in cases:
            if case['id'] in inherited and case!=inherited[case['id']]:
                raise ValueError('已核能力案例不能改写；新增或补充案例使用新编号')
            inherited[case['id']]=case
        cases=list(inherited.values())
    case_by_id = {row['id']:row for row in cases}
    if len(case_by_id) != len(cases):
        raise ValueError('能力案例编号不能重复')
    missing_cases=set()
    for row in rows:
        if not code.startswith('E') or row['state'] != 'scored':
            continue
        title = row['task_title']
        applied = [case for case in cases if case['task_id'] == row['task_id'] and case['trigger_refs'] and case['execution_refs']
                   and case['execution_state'] in {'invoked','partial','completed','failed'}]
        if code == 'E2':
            applied = [case for case in applied if case['workflow_origin'] != 'none' and sum(step['state'] not in {'planned','not_recorded'} for step in case['steps']) >= 2]
        if not applied:
            missing_cases.add(row['task_id'])
        row['case_ids'] = [case['id'] for case in applied]
    if missing_cases:
        hint='若全范围没有实际执行依据，相关判据保留缺证；不能反复编造执行案例。' if append else '只修正这些案例，材料出现和计划不能代替。'
        raise ValueError('以下任务缺少实际应用案例：'+','.join(sorted(missing_cases))+'；E1须有本人触发与实际执行依据，E2另须至少两步实际承接（planned/not_recorded不计）。'+hint)
    if previous is not None:
        # 隔离候选允许分批补齐所选任务；旧判据不可覆盖，生产默认仍为一次保存。
        rows = previous['quality_score']['observations'] + rows
        old_cases = {case['id']: case for case in previous.get('efficiency_cases', [])}
        for case in cases:
            if case['id'] in old_cases and old_cases[case['id']] != case:
                raise ValueError('已核能力案例不能改写')
            old_cases[case['id']] = case
        cases = list(old_cases.values())
    placeholders = [dict(item_code=key,quality_score=dict(observations=rows if key == code else [])) for key in ITEM_CODES]
    calculation = next(row for row in aggregate(placeholders)['items'] if row['item_code'] == code)
    item = dict(item_code=code,state='scored' if calculation['score'] is not None else 'unobservable',
                score=float(calculation['score']) if calculation['score'] is not None else None,
                necessary_gap=calculation['necessary_gap'],blocking=False,assessments=[],linked_items=[],adjacent_band_reason=None,
                summary=f"已评{sum(row['state']=='scored' for row in rows)}条任务判据，缺证{sum(row['state']=='unobservable' for row in rows)}条，不适用{sum(row['state']=='not_applicable' for row in rows)}条。",
                band_reason='按任务、质量判据、子项逐级等权计算；缺证不补零，覆盖与表现分开说明。',limitations=[],
                quality_score=dict(version=VERSION,exact=calculation['exact'],level_scores={str(k):v for k,v in LEVEL_SCORES.items()},
                                   facets=calculation['facets'],observations=rows))
    if code.startswith('E'):
        item['efficiency_cases'] = cases
    current = copy.deepcopy(saved)
    current['items'] = [old for old in current['items'] if old['item_code'] != code] + [item]
    return dict(saved=code,score=calculation['score'],remaining=[key for key in ITEM_CODES if key not in {item['item_code'] for item in current['items']}]),current


def save_item(directory, evidence, saved, args, *, append=False):
    result,current=prepare_item(directory,evidence,saved,args,append=append)
    save(directory/'task-agent-staged.json',current)
    return result


def finish(directory,evidence,saved,args):
    fields(args, ('summary','limitations'))
    text(args['summary'], 10000)
    pending = directory/'pending-task-facts.json'
    if pending.exists() and json.loads(pending.read_text()):
        raise ValueError('八项已保留；仅处理以下退回事实后再次finish_analysis，确无依据用withdraw_rejected_facts(task_id,reason)，不要重评或重写任务：'+json.dumps(json.loads(pending.read_text()),ensure_ascii=False))
    validate(saved['analysis'],evidence,partial=True)
    period = evidence.manifest['period']
    calculation = aggregate(saved['items'],source_complete=evidence.manifest.get('source_complete',True),
                            is_month=period['start'][8:10]=='01' and period['end'][8:10]=='01')['calculation']
    index = json.loads((directory/'task-index.json').read_text())
    used = {ref['event_id'] for task in saved['analysis']['tasks'] for fact in task['process'] for ref in fact['refs']}
    value = dict(input_attributions=saved['analysis']['input_attributions'],tasks=saved['analysis']['tasks'],rubric=rubric(),
                 fact_constraints={},fact_reviews=[],facts=[dict(limitations=[])],
                 coverage=dict(frozen_records=len(evidence.allowed),fact_records=len(used),unprocessed_records=len(evidence.allowed)-len(used),
                               source_complete=evidence.manifest.get('source_complete',True),all_facts_ready=True,
                               task_package=dict(**index,analyzed_tasks=len(saved['analysis']['tasks']),evidence_records=len(used),
                                                 all_records_indexed=True,all_records_deeply_read=False)))
    candidate = dict(version=VERSION,case_id=evidence.manifest['case_id'],period=period,items=sorted(saved['items'],key=lambda row:ITEM_CODES.index(row['item_code'])),
                     calculation=calculation,summary=args['summary'],limitations=args['limitations'],analysis=saved['analysis'],
                     semantic_validation='not_independently_verified')
    if 'claim_support' in saved:candidate['claim_support']=saved['claim_support']
    report = assemble(directory,candidate,value)
    save(directory/'submitted.json',candidate)
    save(directory/'validation.json',dict(candidate_sha256=digest(candidate)))
    save(directory/'report.json',report)
    return dict(state='candidate_saved',tasks=len(value['tasks']),calculation=calculation)


def dispatch(directory,operation,args):
    directory = Path(directory)
    if operation not in {'quality_item','quality_finish'}:
        if operation in {'item','finish'}:
            raise ValueError('新规则不接受模型直接给分')
        return task_agent.dispatch(directory,operation,args)
    evidence = Evidence(directory)
    try:
        if (directory/'submitted.json').exists():
            raise ValueError('完整候选已提交，不重复评审')
        saved = task_agent.state(directory,evidence)
        return save_item(directory,evidence,saved,args) if operation == 'quality_item' else finish(directory,evidence,saved,args)
    finally:
        evidence.close()


if __name__ == '__main__':
    request = json.load(sys.stdin)
    print(json.dumps(dispatch(Path(sys.argv[1]),request['operation'],request['args']),ensure_ascii=False))
