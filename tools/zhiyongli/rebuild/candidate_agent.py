"""新流程只生成隔离研究候选；原生产合同不选择此入口。"""
import json
from pathlib import Path
import sys

from . import candidate_protocol as protocol, candidate_decision, quality_agent, task_agent, candidate_wire, candidate_payload
from .assessment_support import analyze
from .evidence import Evidence
from .inventory import save
from .timeline import digest


def pending_grading_batch(chosen, saved):
    """按当前冻结选材计算下一个任务及其尚未完成的子项。"""
    from .candidate_item_selection import by_item

    actual={(row.get('task_id'), row.get('facet_code'))
            for item in saved.get('items', [])
            for row in item.get('quality_score', {}).get('observations', [])}
    for task in chosen.get('tasks', []):
        if not task.get('selected'):
            continue
        task_id=task['task_id']
        remaining=[]
        for code in (code for code, task_ids in by_item(chosen).items() if task_id in task_ids):
            if any((task_id, code+str(index)) not in actual for index in (1, 2, 3)):
                remaining.append(code)
        if remaining:
            return task_id, remaining
    return None, []


def validate_pending_grading_batch(chosen, saved, task_id, item_codes):
    pending_task_id,pending_codes=pending_grading_batch(chosen,saved)
    if pending_task_id is None:
        raise ValueError('当前没有待保存的评分批次')
    if task_id != pending_task_id or any(code not in pending_codes for code in item_codes):
        raise ValueError('当前批次只允许任务'+str(pending_task_id)+'的子项：'+','.join(pending_codes))


def check_capability_triggers(analysis,cases):
    """能力触发须来自已核本人输入，辅助复用及未知主体不能替代实际委托。"""
    tasks={task['id']:task for task in analysis['tasks']}
    for case in cases:
        task=tasks.get(case['task_id'])
        if task is None:raise ValueError('能力应用须指向已保存任务')
        facts={fact['id']:fact for fact in task['process']}
        ids=case.get('trigger_fact_ids')
        if not isinstance(ids,list) or any(not isinstance(value,str) and not (isinstance(value,dict) and set(value)=={'fact_id','ref_index'}) for value in ids):
            raise ValueError('能力触发须为事实编号或明确的fact_id/ref_index')
        keys=[value if isinstance(value,str) else value['fact_id'] for value in ids]
        if not keys or any(key not in facts or facts[key].get('subject') not in {'person_instruction','submitted_material'}
                          or facts[key].get('evidence_stage') in {'background','unresolved'} for key in keys):
            raise ValueError('能力触发只接受已核本人指令或提交输入；自动辅助、历史背景及未知主体不能作触发，改引真实业务输入，不改写原事实以过关')
        if any(isinstance(value,dict) for value in ids):quality_agent.fact_refs(facts,ids,selectors=True)


def check_completed_steps(evidence, analysis, cases):
    """工具发起只证明调用，不能单独把步骤登记为已完成或已失败。"""
    tasks={task['id']:task for task in analysis['tasks']}
    for case in cases:
        if case['task_id'] not in tasks:raise ValueError('能力应用须指向已保存任务')
        facts={fact['id']:fact for fact in tasks[case['task_id']]['process']}
        for step in case['steps']:
            if step['state'] not in {'completed','failed'}:continue
            refs=quality_agent.fact_refs(facts,step['fact_ids'],selectors=True)
            if refs and all(evidence._header(evidence._row(ref['event_id']))['kind']=='tool_call' for ref in refs):
                raise ValueError('步骤“'+step['name']+'”只有工具调用，不能证明'+step['state']+'；补实际结果或如实登记invoked/not_recorded，不改成员工低分')
        if case.get('execution_state')=='failed':
            refs=quality_agent.fact_refs(facts,case['execution_fact_ids'],selectors=True)
            if refs and all(evidence._header(evidence._row(ref['event_id']))['kind']=='tool_call' for ref in refs):
                raise ValueError('能力应用只有工具调用，不能证明failed；当前未捕获执行终态，不把采集缺口写成失败')



def prepare_quality_item(directory,evidence,saved,chosen,args):
    from .candidate_fact_revision import verify
    verify(saved)
    errors=[]
    try:check_capability_triggers(saved['analysis'],args['capability_cases'])
    except ValueError as error:errors.append(str(error))
    try:check_completed_steps(evidence,saved['analysis'],args['capability_cases'])
    except ValueError as error:errors.append(str(error))
    allowed = {row['task_id'] for row in chosen['tasks'] if row['selected']}
    if any(row['task_id'] not in allowed for row in args['observations']):
        raise ValueError('判据不属于冻结选材；变更选择须另建候选')
    from .candidate_item_selection import expected as selected_decisions
    selected_pairs=selected_decisions(chosen)
    if any((row['task_id'],row['facet_code']) not in selected_pairs for row in args['observations']):
        raise ValueError('判据不属于本子项冻结的取证任务；不能跨子项借用或改写选择')
    normalized=[];decisions={}
    tasks={task['id']:task for task in saved['analysis']['tasks']}
    for row in args['observations']:
        try:
            if 'state' in row or 'level' in row or 'decision' not in row:
                raise ValueError('候选不接收直接state/level；须先提交行为与必要条件decision')
            state,level=candidate_decision.derive(row['facet_code'],row['decision'])
            from .candidate_task_claims import guard
            guard(directory,saved,row,state,level)
            task=tasks[row['task_id']]
            events={evidence.cite(ref)['event_id'] for fact in task['process'] for ref in fact['refs']}
            if row['facet_code']=='E13':
                from .candidate_task_claims import construction_events,state as claim_state
                events.update(construction_events(evidence,claim_state(directory,saved),task['id']))
            person_events={evidence.aliases.get(attr['event_id'],attr['event_id']) for attr in saved['analysis']['input_attributions'] if attr['kind'] in {'person_instruction','mixed'}}
            candidate_decision.validate_references(evidence,row['decision'],allowed=events,person_events=person_events,material_events={evidence.aliases.get(a['event_id'],a['event_id']) for a in saved['analysis']['input_attributions'] if a['kind'] in {'person_instruction','mixed','provided_material'}})
            from .candidate_review import missing_sources
            required=[]
            for ref in candidate_decision.references(row['decision']):
                proof=evidence.cite(ref)
                required.append(dict(event_id=proof['record_alias'],start=proof['start'],end=proof['end']))
            used=set(row['fact_ids']+row['context_fact_ids'])
            required.extend(protocol.tool_tail_requirements(evidence,[ref for fact in task['process'] if fact['id'] in used for ref in fact['refs']]))
            from .candidate_source_context import requirements as source_context
            required.extend(source_context(evidence,candidate_decision.references(row['decision'])))
            if missing_sources(evidence,required):
                raise ValueError('当前判断会话缺少原文或工具终态，先read_saved_task_facts重新交付；不以继承摘要代替阅读')
        except (ValueError,KeyError,TypeError) as error:
            errors.append(row.get('task_id','?')+'/'+row.get('facet_code','?')+'：'+str(error))
            continue
        normalized.append(dict({key:value for key,value in row.items() if key!='decision'},state=state,level=level))
        decisions[(row['task_id'],row['facet_code'])]=row['decision']
    if errors:
        raise ValueError('本次未保存；一次修正以下全部候选判据问题：'+json.dumps(errors,ensure_ascii=False)+'。引用须来自本任务已核事实；未知不能补分，预算或取证未完成不能冒充员工缺证。')
    result,staged=quality_agent.prepare_item(directory,evidence,saved,dict(args,observations=normalized),append=True,allow_generic_tool=True,select_case_refs=True)
    item=next(item for item in staged['items'] if item['item_code']==args['item_code'])
    for row in item['quality_score']['observations']:
        key=(row['task_id'],row['facet_code'])
        if key in decisions:row['decision']=decisions[key]
    return result,staged

def dispatch(directory, operation, args):
    directory = Path(directory)
    protocol.verify(directory)
    if operation == 'records':
        from .candidate_record_batch import read
        evidence = Evidence(directory)
        try:return read(directory, evidence, args)
        finally:evidence.close()
    if operation in {'claim_sources','claim_source_overview'}:
        from .analysis import fields
        from .candidate_task_sources import page,overview
        fields(args,('task_id','cursor','expected_scope_sha256'))
        evidence=Evidence(directory)
        try:
            saved=task_agent.state(directory,evidence)
            task=next((task for task in saved['analysis']['tasks'] if task['id']==args['task_id']),None)
            if task is None:raise ValueError('任务材料读取须使用已保存的task_id')
            reader=overview if operation=='claim_source_overview' else page
            value=reader(evidence,task,{key:args[key] for key in ('cursor','expected_scope_sha256')})
            return protocol.record_read(directory,evidence,'task_claim_source_overview' if operation=='claim_source_overview' else 'task_claim_sources',args,value)
        finally:evidence.close()
    if operation in {'task_claim','finish_claims','read_claims'}:
        from .candidate_task_claims import dispatch as task_claims
        evidence=Evidence(directory)
        try:return task_claims(directory,evidence,task_agent.state(directory,evidence),
            {'task_claim':'claim','finish_claims':'finish','read_claims':'read'}[operation],args)
        finally:evidence.close()
    if operation=='prior_sources':
        from .analysis import fields
        from .candidate_prior_sources import page
        fields(args,('cursor',));evidence=Evidence(directory)
        try:
            if (directory/'candidate-selection.json').exists():raise ValueError('选材已冻结，不重新读取位置导航')
            return protocol.record_read(directory,evidence,'task_context',dict(args,prior_source_hint=True),page(directory,evidence,args['cursor']))
        finally:evidence.close()
    if operation in {'groups', 'group', 'batch', 'dispositions', 'save_batch', 'selection', 'candidates'}:
        return protocol.dispatch(directory, operation, args)
    if (directory/'submitted.json').exists():
        raise ValueError('候选已冻结；修订与复核须另建目录')
    if operation == 'request_contexts':
        from .candidate_record_batch import request_contexts
        if not protocol.page_scoped_review(directory) or any((directory/name).exists() for name in (
                'candidate-selection.json', 'candidate-review-input.json', 'candidate-resolution-input.json')):
            raise ValueError('合并请求上下文仅供 v116 初评选材')
        evidence = Evidence(directory)
        try:
            result = request_contexts(directory, evidence, args)
            pending_path = directory/'task-reading-progress.json'
            pending = protocol.load(pending_path) if pending_path.exists() else []
            save(pending_path, list(dict.fromkeys(pending+[row['anchor'] for row in result['contexts']])))
            return result
        finally:
            evidence.close()
    if operation == 'record_search':
        from .candidate_record_search import dispatch as search_record
        evidence = Evidence(directory)
        try:return search_record(directory, evidence, args)
        finally:evidence.close()
    if operation=='revise_fact':
        from .candidate_fact_revision import revise
        evidence=Evidence(directory)
        try:return revise(directory,evidence,task_agent.state(directory,evidence),args)
        finally:evidence.close()
    if operation=='observed_task':
        from .candidate_review import missing_sources
        evidence=Evidence(directory)
        try:
            refs=[ref for fact in args['task']['process'] for ref in fact['refs']]
            tails=protocol.tool_tail_requirements(evidence,refs)
            required=missing_sources(evidence,tails)
            from .candidate_source_context import requirements as source_context
            required+=missing_sources(evidence,source_context(evidence,refs))
            if required:
                records=[]
                for window in required:
                    piece=evidence.read(window['event_id'],window['start'],window['end']-window['start'])
                    piece['execution_tail' if window in tails else 'source_heading_context']=True
                    proposed=dict(records=records+[piece])
                    if len(json.dumps(candidate_wire.encode(proposed),ensure_ascii=False).encode())>22000:break
                    records.append(piece)
                if not records:raise ValueError('单条工具终态超过交付容量，须定向补读')
                return protocol.record_read(directory,evidence,'task_context',
                    dict(before_fact_submission=digest(args),first_missing_event=required[0]['event_id']),
                    dict(state='execution_context_required',saved_task=None,accepted=[],records=records,
                         remaining_windows=len(required)-len(records),
                         next='本次未保存事实。核对工具终态及引用所在原文标题层级后再重交；标题只证明原文位置，不自动证明适用型号或事实为真。同一回执可含多个页面，不把整条回执当成同一版本的文档；命令或print也不是成功输出。'))
        finally:evidence.close()
    if operation=='context':
        from .analysis import fields
        fields(args,('event_id','cursor','scope') if 'scope' in args else ('event_id','cursor'))
        evidence=Evidence(directory)
        try:
            # 新候选由来源范围、页容量及累计预算约束读取；旧冻结版本保留两目标边界。
            if not (directory/'candidate-review-input.json').exists():
                pending_path=directory/'task-reading-progress.json'
                pending=protocol.load(pending_path) if pending_path.exists() else []
                if not protocol.open_context_targets(directory) and len(pending)>=2 and args['event_id'] not in pending:
                    return protocol.record_read(directory,evidence,'task_context',args,
                        dict(records=[],phase='checkpoint_required',pending_contexts=pending,
                             next='已打开两个目标。先save_input_attributions及save_task_process保存已核事实；任务结果未知可如实记录，后续再补事实。确不纳入则discard_context说明理由，不把未完成取证当成员工缺证。'))
            result=protocol.task_context(evidence,**args)
            if not (directory/'candidate-review-input.json').exists():
                if args['event_id'] not in pending:
                    pending=[*pending,args['event_id']]
                    save(pending_path,pending)
                result['context_checkpoint']=dict(pending_contexts=pending,
                    remaining_new_contexts=None if protocol.open_context_targets(directory) else max(0,2-len(pending)),
                    next='可按实际疑点继续核对冻结来源；已有可靠事实及时保存。取证读取不自动形成本人事实或评分，未读和未知须保留。'if protocol.open_context_targets(directory)
                        else '已打开的原文锚点仍可续读；满两个后先保存已核事实或明确不纳入理由，再打开新锚点。未读和结果未知须保留，不为释放名额补造事实。')
            return protocol.record_read(directory,evidence,'task_context',args,result)
        finally:evidence.close()
    if operation=='record':
        from .analysis import fields
        fields(args,('event_id','start','max_chars'))
        evidence=Evidence(directory)
        try:return protocol.record_read(directory,evidence,'read',args,evidence.read(**args))
        finally:evidence.close()
    if operation=='search':
        raise ValueError('候选任务检索只接受真实terms与cursor，不使用任务编号或评分子项编号')
    if operation=='task_sources':
        from .analysis import fields
        from .task_index import page
        fields(args,('terms','cursor'))
        evidence=Evidence(directory)
        try:
            name='candidate-task-search-'+digest(dict(args=args,context_directory=str(directory.resolve())))+'.json'
            result=page(evidence,**args)
            result['search_receipt']=name
            result['receipt_handle']=protocol.receipt_handle(name)
            result['delivery_context']=digest(str(directory.resolve()))
            result=candidate_wire.encode(result)
            save(directory/'reads'/name,dict(input=dict(case_id=evidence.manifest['case_id'],
                 operation='candidate_task_search',args=args,context_directory=str(directory.resolve())),result=result,result_sha256=digest(result)))
            return result
        finally:evidence.close()
    if operation in {'all_sources','execution_sources'}:
        from .analysis import fields
        fields(args,('terms','cursor'))
        evidence=Evidence(directory)
        try:
            execution=operation=='execution_sources'
            name=('candidate-execution-search-' if execution else 'candidate-source-search-')+digest(dict(args=args,context_directory=str(directory.resolve())))+'.json'
            query=dict(args,limit=6)
            if execution:query['kinds']=['tool_result']
            result=evidence.dispatch('search',query,name)
            if execution:
                result=protocol.execution_windows(evidence,result)
            result['execution_search_receipt' if execution else 'source_search_receipt']=name
            result['receipt_handle']=protocol.receipt_handle(name)
            if execution:result['scope']='tool_result_search_only; no_match_does_not_prove_no_execution'
            result['delivery_context']=digest(str(directory.resolve()))
            result=candidate_wire.encode(result)
            proof=protocol.load(directory/'reads'/name)
            proof['input']['context_directory']=str(directory.resolve())
            proof.update(result=result,result_sha256=digest(result));save(directory/'reads'/name,proof)
            return result
        finally:evidence.close()
    if operation=='saved_tasks':
        from .candidate_saved_facts import batch
        evidence=Evidence(directory)
        try:return protocol.record_read(directory,evidence,'task_context',args,batch(evidence,task_agent.state(directory,evidence),args))
        finally:evidence.close()
    if operation=='saved_task':
        from .candidate_saved_facts import fact_records,reference_selectors,claim_reference_catalogue,fact_usage_catalogue
        from .analysis import fields
        fields(args,('task_id','cursor'))
        evidence=Evidence(directory)
        try:
            saved=task_agent.state(directory,evidence)
            task=next((task for task in saved['analysis']['tasks'] if task['id']==args['task_id']),None)
            if task is None or type(args['cursor']) is not int or args['cursor']<0:
                raise ValueError('已存任务或事实游标无效')
            cursor=args['cursor']; facts=[];records=fact_records(evidence,dict(refs=task['goal_refs']))
            for fact in task['process'][cursor:]:
                pieces=fact_records(evidence,fact)
                combined=list({digest(piece):piece for piece in records+pieces}.values())
                candidate=dict(task={key:value for key,value in task.items() if key!='process'},facts=facts+[fact],records=combined,
                               reference_selectors=reference_selectors(facts+[fact]),
                               fact_usage_catalogue=fact_usage_catalogue(facts+[fact]),
                               claim_reference_catalogue=claim_reference_catalogue(evidence,task,facts+[fact],combined),
                               fact_sha256={row['id']:digest(row) for row in facts+[fact]})
                if len(json.dumps(candidate_wire.encode(candidate),ensure_ascii=False).encode())>22000:break
                facts.append(fact);records=combined
            if not facts and cursor<len(task['process']):raise ValueError('单条任务事实超过交付容量，需定向补读')
            result=dict(task={key:value for key,value in task.items() if key!='process'},facts=facts,records=records,
                        reference_selectors=reference_selectors(facts),
                        fact_usage_catalogue=fact_usage_catalogue(facts),
                        claim_reference_catalogue=claim_reference_catalogue(evidence,task,facts,records),
                        fact_sha256={fact['id']:digest(fact) for fact in facts},
                        next_cursor=cursor+len(facts) if cursor+len(facts)<len(task['process']) else None)
            return protocol.record_read(directory,evidence,'task_context',args,result)
        finally:evidence.close()
    if operation=='named_quality_item':
        from .analysis import fields
        from .candidate_grading import batch
        fields(args,('tool_name','arguments'))
        if args['tool_name']=='save_task_criteria_batch' and not protocol.task_grading_batches(directory):
            raise ValueError('旧冻结合同不接受同任务跨维度合交')
        args=batch(args['tool_name'],args['arguments']);operation='compact_quality_batch'
    if operation not in {'quality_item', 'compact_quality_item', 'compact_quality_batch', 'quality_finish'}:
        if (directory/'candidate-selection.json').exists() and operation in {'observed_task','task','attributions','restore_task'}:
            raise ValueError('选材已冻结，事实修订须另建候选')
        # 沿用原文、主体、阶段、暴露回执校验；预算封口不能绕过选材门槛。
        result = quality_agent.dispatch(directory, operation, args)
        if operation == 'attributions' and protocol.page_scoped_review(directory):
            result['next'] = '归属已保存，不重交。先用save_source_dispositions保存已核导航组，再深入任务；归属不替代处置。未核清的来源定向补读，冻结前须处理全部未决项。'
        if operation in {'overview','progress'}:
            name = 'task-'+operation+'-'+digest(args)+'.json'
            if operation == 'overview':
                definition=task_agent.definition(directory)
                result['rubric']['decision_policy_id']=candidate_decision.VERSION
                result['rubric']['eligible_person_stages']={item['item_code']:sorted({stage for facet in item['observation_facets'] for stage in facet['eligible_stages']})
                    for item in definition['items']}
                evidence=Evidence(directory)
                try:
                    inventory=protocol.source_inventory(evidence)
                    result['source_inventory']={key:inventory[key] for key in ('source_records','routing','candidate_navigation_groups','feedback_request_groups','limitation')}
                finally:evidence.close()
                from .candidate_prior_sources import NOTE
                hint=directory/NOTE
                result['prior_source_navigation']=dict(available=hint.exists(),
                    source_windows=len(protocol.load(hint)['windows']) if hint.exists() else 0,
                    limitation='只提供当前原文位置，不是旧事实或旧分数；可用时read_prior_source_windows按实际目标重新取证。')
            else:
                evidence=Evidence(directory)
                try:
                    result['source_screening']=dict(total_groups=len(protocol.groups(evidence)),disposed_groups=len(protocol.state(directory)),
                        pending_delivered_groups=protocol.pending_groups(directory,evidence),
                        unresolved_groups=[key for key,row in protocol.state(directory).items() if row['disposition']=='unresolved'],
                        next_undisposed_cursor=protocol.navigation_resume_cursor(directory,evidence))
                    if protocol.page_scoped_review(directory):
                        result['source_screening']['session_navigation']=protocol.session_navigation_progress(directory,evidence)
                    selected_path=directory/'candidate-selection.json'
                    selected=protocol.load(selected_path) if selected_path.exists() else None
                    if selected is None and protocol.page_scoped_review(directory):
                        attrs = task_agent.state(directory,evidence)['analysis']['input_attributions']
                        result['source_screening'].update(
                            saved_attribution_count=len(attrs),
                            saved_attributions={evidence.reverse.get(row['event_id'],row['event_id']):row['kind']
                                                for row in attrs[:40]},
                            attributions_truncated=len(attrs)>40)
                    if selected is not None:
                        result['assessment_progress']=protocol.assessment_progress(selected,task_agent.state(directory,evidence))
                        result['remaining']=[code for code in quality_agent.ITEM_CODES if code in result['assessment_progress']['missing_by_item']]
                    result['evidence_selection']=dict(frozen=selected is not None,
                        selected_task_ids=[row['task_id'] for row in selected['tasks'] if row['selected']] if selected else [],
                        next='选材已冻结，直接完成remaining，不重建任务或重复冻结；需要重看原文用read_saved_task_facts。' if selected else '选材未冻结，沿已存任务定向补证后冻结；不重建已有任务。')
                finally:
                    evidence.close()
            proof = protocol.load(directory/'reads'/name)
            proof.update(result=result, result_sha256=digest(result))
            save(directory/'reads'/name, proof)
        return result
    evidence = Evidence(directory)
    try:
        saved = task_agent.state(directory, evidence)
        chosen_path = directory/'candidate-selection.json'
        if not chosen_path.exists():
            raise ValueError('先完成来源处置与选材冻结，再保存评分')
        chosen = protocol.load(chosen_path)
        if operation=='compact_quality_batch':
            from .analysis import fields
            fields(args,('task_id','items'))
            batch=args['items']
            submitted_codes=[item.get('item_code') if isinstance(item,dict) else None for item in batch]
            validate_pending_grading_batch(chosen,saved,args['task_id'],submitted_codes)
            maximum=6 if protocol.task_grading_batches(directory) else 4
            if (not isinstance(batch,list) or not 1<=len(batch)<=maximum
                    or len({item['item_code'] for item in batch})!=len(batch)
                    or len(batch)>4 and any(item['item_code'].startswith('E') for item in batch)
                    or any(len(item['observations'])!=3 for item in batch)
                    or sum(len(item.get('capability_cases',[])) for item in batch)>4):
                raise ValueError('每批同一任务的1至'+str(maximum)+'个不重复子项，每项完整三判据，总共最多4个能力案例')
            if args['task_id'] not in {task['id'] for task in saved['analysis']['tasks']}:
                raise ValueError('批量评分须明确指定已经保存的单个任务')
            staged=saved;results=[];errors=[]
            for item in batch:
                try:
                    rows=item['observations'];cases=item.get('capability_cases',[])
                    if any('task_id' in row for row in rows+cases):
                        raise ValueError('本批任务只在顶层task_id声明，不能在子项中混入另一任务')
                    expanded=dict(item,observations=[dict(row,task_id=args['task_id']) for row in rows],
                                  capability_cases=[dict(row,task_id=args['task_id']) for row in cases])
                    result,staged=prepare_quality_item(directory,evidence,staged,chosen,candidate_payload.quality(expanded,staged))
                    results.append(result)
                except (ValueError,KeyError,TypeError) as error:
                    errors.append(dict(task_id=args['task_id'],item_code=item.get('item_code','?'),error=str(error)))
            if errors:
                raise ValueError('本次未保存任何子项；一次修正全部批量判据问题：'+json.dumps(errors,ensure_ascii=False))
            # 先在内存中核完全部子项，任一错误都不落盘，不能留下部分评分。
            save(directory/'task-agent-staged.json',staged)
            return dict(saved=[row['saved'] for row in results],remaining=results[-1]['remaining'])
        if operation=='compact_quality_item':
            args=candidate_payload.quality(args,saved)
            operation='quality_item'
        if operation == 'quality_item':
            result,staged=prepare_quality_item(directory,evidence,saved,chosen,args)
            save(directory/'task-agent-staged.json',staged)
            return result
        protocol.check_assessed(directory, saved)
        unread_searches=sum(protocol.load(directory/'reads'/protocol.resolve_receipt(directory,name,'source'))['result'].get('next_cursor') is not None
            for name in {row['source_search_receipt'] for row in chosen['counter_checks']})
        readings=evidence.coverage()['records']
        from .candidate_task_claims import state as claim_state
        claims=claim_state(directory,saved)
        if any(not row.get('completion') for row in claims.values()):raise ValueError('断言核查尚未收口，保留技术待完成，不能丢弃未完成核查后发布')
        if claims:
            saved=dict(saved,claim_support=claims)
            save(directory/'task-agent-staged.json',saved)
        result = quality_agent.finish(directory, evidence, saved, args)
        report = protocol.load(directory/'report.json')
        report['coverage']['source_screening']=dict(total_groups=len(protocol.groups(evidence)),
            disposed_groups=len(protocol.state(directory)),
            records_with_text_exposed=sum(row['exposed_chars']>0 for row in readings),
            records_with_full_text_exposed=sum(row['full_text_exposed'] for row in readings),
            fact_readiness_scope='selected_tasks',
            navigation_status='needs_review' if chosen.get('unresolved_navigation_groups') else 'disposed',
            inventory_routing=protocol.source_inventory(evidence)['routing'],
            all_sources_semantically_reviewed=False,
            source_searches_with_unread_matches=unread_searches,
            unresolved_navigation_groups=chosen.get('unresolved_navigation_groups',[]),
            unresolved_execution_tasks=chosen.get('unresolved_execution_tasks',[]),
            limitation='全部来源由程序路由和索引；全部输入正文导航已交付并记录处置，未决项单列；所引用发生和抽查上下文按实际阅读回执核对。正文相同不合并行为，其余反馈没有被冒称已深读。')
        report['review_sampling']=chosen.get('independent_challenges',{})
        report['review_sampling']=dict(report['review_sampling'],execution_result_checks=len(chosen.get('execution_checks',[])))
        from .candidate_execution_options import enabled as saved_execution_facts
        if saved_execution_facts(chosen['version']):
            report['coverage']['source_screening']['execution_evidence_policy']='saved_task_facts_with_targeted_search'
        if protocol.focused_review(directory):
            from .candidate_review_scope import select
            report['review_sampling']['observation_policy']=select(saved['items'])
        from .candidate_item_selection import enabled as item_selection_enabled,by_item
        if item_selection_enabled(chosen['version']):
            report['coverage']['item_task_selection']=dict(policy_id='zhiyongli-item-task-selection-20261210.1',
                tasks_by_item=by_item(chosen),
                limitation='八个子项分别采用声明的代表任务；每项三个判据均已处理，不声称每个任务的全部能力已深评。全期来源导航、已见差异及反证仍保留。')
        from .candidate_item_selection import source_links_enabled,source_selection
        if source_links_enabled(chosen['version']):
            report['coverage']['source_candidate_selection']=source_selection(chosen)
        report.update(version=protocol.VERSION, status='research_candidate',
                      candidate_protocol=dict(version=protocol.VERSION, production_import_allowed=False,
                          selection_sha256=digest(chosen), source_dispositions_sha256=digest(protocol.state(directory))),
                      assessment_support=analyze(saved['items'],source_complete=report['coverage']['source_complete']))
        if claims:report['claim_support']=claims
        report['rule'] = dict(report['rule'], decision_policy=candidate_decision.policy(), rule_id=protocol.VERSION, parent_rule_id=report['rule']['rule_id'], status='isolated_candidate')
        report['rule'].pop('sha256', None); report['rule']['sha256'] = digest(report['rule'])
        report.pop('sha256', None); report['sha256'] = digest(report)
        save(directory/'report.json', report)
        return dict(result, state='candidate_pending_independent_review', production_import_allowed=False)
    finally:
        evidence.close()


if __name__ == '__main__':
    request = json.load(sys.stdin)
    print(json.dumps(dispatch(Path(sys.argv[1]), request['operation'], request['args']), ensure_ascii=False))
