"""把已核事实接入周期判断，核对来源与引文后精确算分，不让模型自由生成总分。"""
import argparse
import json
from pathlib import Path
import sys

from .analysis import array,fields,text,validate as validate_facts,LEGACY_VERSION,VERSION as FACT_VERSION
from .evidence import Evidence,MAX_RESULT_BYTES
from .execution import audit
from .inventory import save
from .rules import rubric
from .scores import monthly_assessment,weekly,STATES
from .timeline import digest


VERSION='zhiyongli-period-review-20261128.9'
MODEL_INPUT_BYTES_LIMIT=120000


def estimated_model_input_bytes(value):
    """估算周期首轮事实材料的JSON体积；超限时先分片，不发送必然超窗的长会话。"""
    payload={key:value[key] for key in ('period','rubric','facts','input_attributions','tasks','coverage','limitation') if key in value}
    return len(json.dumps(payload,ensure_ascii=False,separators=(',',':')).encode())


def fact_units(batch):
    """事实头、逐条过程和原文都分页，不能只分页原文而把全部元数据塞进首屏。"""
    units=[dict(input_attribution=row) for row in batch['input_attributions']]
    constraints=batch.get('fact_constraints',{})
    for task in batch['tasks']:
        units.append(dict(task={k:task[k] for k in ('id','title','goal','goal_state','goal_refs')}))
        for fact in task['process']:
            unit=dict(fact=dict(fact,task_id=task['id']))
            if fact.get('id') in constraints:unit['fact_constraint']=constraints[fact['id']]
            units.append(unit)
        units.append(dict(task_outcome=dict(task_id=task['id'],**{k:task[k] for k in ('outcome','outcome_refs','limitations')})))
    for fact in batch.get('goal_facts',[]):
        unit=dict(goal_fact=fact)
        if fact['id'] in constraints:unit['fact_constraint']=constraints[fact['id']]
        units.append(unit)
    units.extend(dict(limitation=note) for note in batch['limitations'])
    units.extend(dict(outcome_context=fact) for fact in batch.get('outcome_facts',[]))
    units.extend(dict(record=record) for record in batch['records'])
    return units


def fact_page(batch,cursor):
    units=fact_units(batch)
    if type(cursor) is not int or not 0<=cursor<=len(units):raise ValueError('事实分页位置无效')
    public=dict(batch_id=batch['batch_id'],cursor=cursor,entries=[],records=[],next_cursor=None)
    for index,unit in enumerate(units[cursor:],cursor):
        field,content=('records',unit['record']) if 'record' in unit else ('entries',unit)
        attempt={**public,field:[*public[field],content],
                 'next_cursor':index+1 if index+1<len(units) else None}
        if len(json.dumps(attempt,ensure_ascii=False).encode())>MAX_RESULT_BYTES:
            if not public['entries'] and not public['records']:raise ValueError('单条事实或原文超过交付容量，须在模型执行前缩小来源分区')
            public['next_cursor']=index;break
        public=attempt
    return public


def require_reads(directory,value,evidence):
    expected=[('read',{})]+([] if 'reconsideration' in value else [('facts',dict(batch_id=batch['batch_id'],cursor=0)) for batch in value['facts']])
    for read_op,read_args in expected:
        receipt=directory/'reads'/('period-'+read_op+'-'+digest(read_args)+'.json')
        if not receipt.exists():raise ValueError('周期目录及事实分区尚未逐项交付，须先完成分页读取')
        proof=json.loads(receipt.read_text())
        if digest(proof['result'])!=proof['result_sha256'] or not evidence._exposed(proof['result_sha256']):
            raise ValueError('周期材料尚未实际进入模型输入')
        next_cursor=proof['result'].get('next_cursor')
        if read_op=='facts' and next_cursor is not None:
            if type(next_cursor) is not int or next_cursor<=read_args['cursor']:raise ValueError('事实分页没有向前推进')
            expected.append(('facts',dict(batch_id=read_args['batch_id'],cursor=next_cursor)))


def prepare(directory,fact_directories,rule_id,*,source_complete,fact_review_directories=None,task_group_directory=None,
            reconsideration_parent=None,reconsideration_review=None,sequential_items=False,next_item_in_receipt=False,
            monthly_whole_evidence=False):
    """范围必须先冻结；事实覆盖和来源可用性分开，不把建索引当成模型读过。"""
    if type(source_complete) is not bool:raise ValueError('须明确研究批次来源是否已封口')
    if type(sequential_items) is not bool:raise ValueError('分项交付方式须为明确布尔值')
    if type(monthly_whole_evidence) is not bool:raise ValueError('月综合方式须明确选择')
    if type(next_item_in_receipt) is not bool or next_item_in_receipt and not sequential_items:
        raise ValueError('回执交付下一项须明确启用逐项评审')
    definition=rubric(rule_id);reviewed=definition.get('stage_owner')=='facts_and_review'
    if next_item_in_receipt and definition.get('assessment_unit')!='quality_aspect':
        raise ValueError('回执交付下一项目前仅接受质量属性候选规则')
    if reviewed and (fact_review_directories is None or len(fact_review_directories)!=len(fact_directories)):
        raise ValueError('本规则须逐分区绑定已完成的事实阶段复查')
    evidence=Evidence(directory);facts=[];seen=set();attributions=[];tasks=[];constraints={};reviews=[];goal_facts=[];task_checks={};quality_issues=[];compatibilities=[]
    try:
        if not evidence.manifest.get('period'):raise ValueError('周期评审不能使用单案例冒充完整周')
        if monthly_whole_evidence:
            period=evidence.manifest['period']
            monthly_assessment([],period['start'][:10],period['end'][:10],source_complete=False)
        for index,parent in enumerate(fact_directories):
            ledger=audit(parent)
            if not ledger['ready_for_semantic_review']:raise ValueError('事实执行未完整结束或回执未核清')
            candidate=json.loads((parent/'submitted.json').read_text())
            if candidate.get('version') not in {FACT_VERSION,LEGACY_VERSION}:raise ValueError('周期入口只接受已登记的事实产物，不能把用途路由直接当成评审事实')
            if candidate['judgments']:raise ValueError('正式事实层不能提前归项或计分')
            original=Evidence(parent)
            try:
                validate_facts(candidate,original)
                records=set(original.allowed)
                if not records<=set(evidence.allowed) or records&seen:raise ValueError('事实分区越界或重复')
                if original.manifest['timeline']!=evidence.manifest['timeline']:raise ValueError('事实来源身份不符')
                if original.manifest.get('interaction_policy')!=evidence.manifest.get('interaction_policy'):
                    if not monthly_whole_evidence:raise ValueError('事实与周期的人机问答来源合同不一致，不能复用旧归属')
                    from .evidence import source_contract_compatibility
                    compatibilities.append(source_contract_compatibility(original,evidence))
                seen|=records
                prefix='f'+str(index+1)+':'
                local_constraints={}
                if reviewed:
                    review_dir=fact_review_directories[index];review_ledger=audit(review_dir)
                    review=json.loads((review_dir/'submitted.json').read_text())
                    from .review import read_packet
                    review_packet=read_packet(review_dir)
                    if not review_ledger['ready_for_semantic_review'] or review.get('candidate_sha256')!=digest(candidate) or review_packet['candidate_sha256']!=digest(candidate):
                        raise ValueError('事实复查尚未完整结束或不对应当前事实候选')
                    findings={(r['target_type'],r['target_id']):r for r in review['findings']}
                    sections={(row['task_id'],row['section']):row['target_id'] for row in review.get('task_review_fields',[])}
                    def task_review(task_id,section):
                        target=sections.get((task_id,section)) if sections else task_id
                        return findings.get(('task',target))
                    task_checks.update({prefix+task['id']:task_review(task['id'],'outcome') for task in candidate['tasks']})
                    for target in review.get('task_review_fields',[]):
                        finding=findings.get(('task',target['target_id']))
                        if not finding:raise ValueError('任务字段复查尚未逐项完成')
                        if finding['status']!='supported':quality_issues.append(dict(task_id=prefix+target['task_id'],section=target['section'],
                            status=finding['status'],reason=finding['reason'],issues=finding['issues'],review_sha256=digest(review)))
                    for task in candidate['tasks']:
                        task_finding=task_review(task['id'],'goal')
                        for fact in task['process']:
                            finding=findings.get(('fact',task['id']+'/'+fact['id']))
                            if not finding or not finding.get('stage_check') or not task_finding:
                                raise ValueError('事实复查缺少逐条阶段处置，不能以整任务通过替代')
                            proposed_stage=finding['stage_check']['stage'];stages=sorted({fact['evidence_stage'],proposed_stage})
                            stage_only=finding['status']=='revise' and set(finding['issues'])=={'criterion'} and len(stages)>1
                            input_findings=[findings.get(('input',ref['event_id'])) for ref in fact['refs']
                                            if any(r['event_id']==ref['event_id'] for r in candidate['input_attributions'])]
                            blocked=task_finding['status']!='supported' or any(not row or row['status']!='supported' for row in input_findings)
                            blocked |= finding['status']!='supported' and not stage_only
                            key=prefix+task['id']+':'+fact['id']
                            local_constraints[key]=dict(possible_stages=stages,blocked=blocked,status=finding['status'],
                                reason=finding['reason'],stage_reason=finding['stage_check']['reason'],
                                extraction_stage=fact['evidence_stage'],review_stage=proposed_stage)
                    reviews.append(dict(batch_id=prefix[:-1],candidate_sha256=digest(candidate),review_sha256=digest(review),
                        implementation_manifest_sha256=review_ledger['implementation_manifest_sha256']))
                    constraints.update(local_constraints)
                def convert(value):
                    if isinstance(value,list):return [convert(v) for v in value]
                    if not isinstance(value,dict):return value
                    if 'event_id' in value and ('span_id' in value or 'quote' in value or 'observation' in value):
                        proof=original.cite(value)
                        if 'quote' in proof:return dict(event_id=evidence.reverse[proof['event_id']],
                            start=proof['start'],end=proof['end'],quote=proof['quote'])
                        return dict(event_id=evidence.reverse[proof['event_id']],observation=value['observation'])
                    result={key:convert(item) for key,item in value.items()}
                    if 'event_id' in result:result['event_id']=evidence.reverse[original.aliases.get(result['event_id'],result['event_id'])]
                    return result
                content=convert(candidate)
                for row in content['tasks']:row['id']=prefix+row['id']
                for task in content['tasks']:
                    for fact in task['process']:
                        if 'id' in fact:fact['id']=task['id']+':'+fact['id']
                input_kinds={row['event_id']:row['kind'] for row in content['input_attributions']}
                local_goals=[]
                for task in content['tasks']:
                    if task['goal_state']=='observed' and task['goal_refs'] and all(
                            input_kinds.get(ref['event_id']) in {'person_instruction','mixed'} for ref in task['goal_refs']):
                        # 目标头本身也是可引用事实，不要求模型在process中重复抄写目标。
                        local_goals.append(dict(id=task['id'],task_id=task['id'],evidence_stage='current_instruction',
                            subject='person_instruction',text=task['goal'],refs=task['goal_refs']))
                        if reviewed:
                            original_id=task['id'][len(prefix):];target=task_review(original_id,'goal')
                            original_task=next(row for row in candidate['tasks'] if row['id']==original_id)
                            inputs=[findings.get(('input',ref['event_id'])) for ref in original_task['goal_refs']]
                            local_constraints[task['id']]=dict(possible_stages=['current_instruction'],
                                blocked=target['status']!='supported' or any(not row or row['status']!='supported' for row in inputs),
                                status=target['status'],reason=target['reason'],stage_reason='直接引用已观察目标；不证明方法、反馈或结果发生。',
                                extraction_stage='current_instruction',review_stage='current_instruction')
                goal_facts+=local_goals
                if reviewed:constraints.update(local_constraints)
                attributions+=content['input_attributions'];tasks+=content['tasks']
                cited={}
                def collect(item):
                    if isinstance(item,list):
                        for child in item:collect(child)
                    elif isinstance(item,dict):
                        if 'event_id' in item and ('quote' in item or 'observation' in item):cited[digest(item)]=item
                        else:
                            for child in item.values():collect(child)
                collect(content)
                records=[];intervals={};observations={}
                for ref in cited.values():
                    if 'quote' in ref:intervals.setdefault(ref['event_id'],[]).append((ref['start'],ref['end']))
                    else:observations[ref['event_id']]=ref
                for event_id,ranges in intervals.items():
                    merged=[]
                    for start,end in sorted(ranges):
                        if merged and start<=merged[-1][1]:merged[-1][1]=max(end,merged[-1][1])
                        else:merged.append([start,end])
                    for start,end in merged:
                        while start<end:
                            piece=evidence.read(event_id,start,min(6000,end-start));records.append(piece);start=piece['end']
                records.extend(evidence._header(evidence._row(event_id)) for event_id in observations if event_id not in intervals)
                batch=dict(batch_id=prefix[:-1],case_id=candidate['case_id'],candidate_sha256=digest(candidate),
                    input_attributions=content['input_attributions'],tasks=content['tasks'],limitations=content['limitations'],records=records)
                if definition.get('stage_owner') in {'incremental_facts','facts_and_review'}:batch['goal_facts']=local_goals
                if reviewed:batch['fact_constraints']=local_constraints
                facts.append(batch)
            finally:original.close()
        missing=set(evidence.allowed)-seen
        associations=None
        if task_group_directory is not None:
            from .task_groups import apply_groups
            tasks,goal_facts,facts,associations=apply_groups(task_group_directory,fact_directories,tasks,goal_facts,constraints,facts)
            if associations['case_id']!=evidence.manifest['case_id']:raise ValueError('任务关联与本周期冻结范围不符')
            for group in associations['groups']:
                checks=[task_checks.get(key) for key in group['task_ids']]
                task_checks[group['representative_task_id']]=dict(status='supported' if all(
                    row and row['status']=='supported' for row in checks) else 'uncertain',reason='保留各来源任务的复查限制。')
        outcome_facts=[]
        if definition.get('assessment_unit')=='quality_aspect':
            for task in tasks:
                if not task['outcome_refs']:continue
                context=dict(id=task['id']+':outcome',task_id=task['id'],subject='background',evidence_stage='agent_execution',
                    text='可见AI/工具结果情境（不证明本人已验收）：'+task['outcome'],refs=task['outcome_refs'])
                outcome_facts.append(context)
                check=task_checks.get(task['id'])
                constraints[context['id']]=dict(possible_stages=['agent_execution'],blocked=not check or check['status']!='supported',
                    status=check['status'] if check else 'uncertain',reason=check['reason'] if check else '任务结果尚未复查',
                    stage_reason='结果情境不属于本人行为。',extraction_stage='agent_execution',review_stage='agent_execution')
            for batch in facts:
                ids={task['id'] for task in batch['tasks']}
                batch['outcome_facts']=[context for context in outcome_facts if context['task_id'] in ids]
        value=dict(version=VERSION,case_id=evidence.manifest['case_id'],period=evidence.manifest['period'],
            rubric=definition,facts=facts,input_attributions=attributions,tasks=tasks,
            coverage=dict(frozen_records=len(evidence.allowed),fact_records=len(seen),unprocessed_records=len(missing),
                          source_complete=source_complete,all_facts_ready=not missing),
            limitation='研究批次候选，不是正式发布成绩；原始采集不能证明全部工作，事实摘要不能替代决定性原文。')
        value['coverage']['estimated_model_input_bytes']=estimated_model_input_bytes(value)
        if evidence.manifest.get('sampling'):
            value['coverage']['sampling']=evidence.manifest['sampling']
        value['coverage']['requires_sharding']=value['coverage']['estimated_model_input_bytes']>MODEL_INPUT_BYTES_LIMIT
        if value['coverage']['requires_sharding']:
            value['limitation']+='；事实材料超过单次周期模型预检上限，必须按来源单元分片后再汇总。'
        if value['rubric'].get('stage_owner') in {'incremental_facts','facts_and_review'} and any(
                'id' not in fact or 'evidence_stage' not in fact for task in tasks for fact in task['process']):
            raise ValueError('本规则要求事实层已确定编号与证据阶段，不能在评分层倒填')
        if reviewed:value.update(fact_constraints=constraints,fact_reviews=reviews)
        if quality_issues:value['quality_issues']=quality_issues
        if outcome_facts:value['outcome_facts']=outcome_facts
        if sequential_items:value['item_delivery']='sequential_items_v2' if next_item_in_receipt else 'sequential_items_v1'
        if monthly_whole_evidence:value['assessment_kind']='month_whole_evidence_candidate'
        if compatibilities:value['source_interpretation_equivalences']=compatibilities
        if associations is not None:value['task_associations']=associations
        if definition.get('stage_owner') in {'incremental_facts','facts_and_review'}:value['goal_facts']=goal_facts
        page_count=0
        for batch in facts:
            cursor=0
            while True:
                page=fact_page(batch,cursor);page_count+=1
                if page['next_cursor'] is None:break
                cursor=page['next_cursor']
        if (reconsideration_parent is None)!=(reconsideration_review is None):raise ValueError('定向审定须同时绑定原候选和复查')
        if reconsideration_parent is not None:
            from .reconsideration import bind
            bind(directory,value,reconsideration_parent,reconsideration_review,page_count)
        target=directory/'period-packet.json'
        if target.exists() and json.loads(target.read_text())!=value:raise ValueError('周期材料已冻结，修订须另建版本')
        save(target,value);save(directory/'period-packet-sha.json',dict(sha256=digest(value)))
        return value
    finally:evidence.close()


def packet(directory):
    if (directory/'derived-period.json').exists():
        from .period_reuse import verify as verify_reuse
        verify_reuse(directory)
    from .reconsideration import verify
    verify(directory)
    value=json.loads((directory/'period-packet.json').read_text())
    if digest(value)!=json.loads((directory/'period-packet-sha.json').read_text())['sha256']:
        raise ValueError('周期材料签名不符')
    return value


def result_for(directory,value,items):
    sampled=bool(value['coverage'].get('sampling'))
    options=dict(source_complete=value['coverage']['source_complete'] and value['coverage']['all_facts_ready'],
                 critical_pending=bool(value.get('quality_issues')) and not sampled,expected_items=[item['item_code'] for item in value['rubric']['items']])
    if value.get('assessment_kind')=='month_whole_evidence_candidate':
        result=monthly_assessment(items,value['period']['start'][:10],value['period']['end'][:10],**options)
    else:result=weekly(items,**options)
    if sampled:result['quality_gate']='score_relevant_disputes_v1'
    return result


def validation_context(value):
    """新事实的阶段元数据另行核对；来源校验继续复用原文、主体及任务合同。"""
    tasks=[{**task,'process':[{k:v for k,v in fact.items() if k not in {'id','evidence_stage'}}
                            for fact in task['process']]} for task in value['tasks']]
    return dict(version=LEGACY_VERSION,case_id=value['case_id'],input_attributions=value['input_attributions'],tasks=tasks,
                judgments=[],limitations=[])


def validate_fact_support(row,facts,evidence,context=()):
    """本人支持原文须落在引用事实中；AI旁证不改变本人的事实阶段。"""
    def ranges(refs):
        result={}
        for ref in refs:
            proof=evidence.cite(ref)
            if 'quote' in proof:result.setdefault(proof['event_id'],[]).append((proof['start'],proof['end']))
        return result
    fact_ranges={fact['id']:ranges(fact['refs']) for fact in facts}
    context_ranges=[ranges(fact['refs']) for fact in context]
    support=ranges(row['support']);person_support={}
    for event_id,spans in support.items():
        header=evidence._header(evidence._row(event_id))
        if header['requires_input_attribution']:
            person_support[event_id]=spans
    missing=[]
    for fact_id,by_event in fact_ranges.items():
        if not any(start<right and left<end for event_id,spans in person_support.items() for start,end in spans
                   for left,right in by_event.get(event_id,[])):
            missing.append(fact_id)
    if missing:
        raise ValueError('行为的本人支持原文未对应引用事实'+','.join(missing)+
                         '；请删除跨事实支持引文，或把fact_ids改为实际包含该原句的事实，不能借用其他事实的阶段')
    for event_id,spans in person_support.items():
        intervals=sorted(span for by_event in [*fact_ranges.values(),*context_ranges] for span in by_event.get(event_id,[]))
        for start,end in spans:
            covered=start
            for left,right in intervals:
                if left>covered:break
                covered=max(covered,right)
            if covered<end:raise ValueError('行为的本人支持原文超出所引用事实；不能借用其他事实的阶段')


def expand_behavior(row,value,facts,evidence):
    """评分层选择事实，不重写行为、目标或原文；减少重复表达引起的自相矛盾。"""
    focused=value['rubric'].get('action_focus_required',False)
    fields(row,('id','item_code','fact_ids','effect','reason','context_fact_ids','counter_fact_ids','responsibility','limitations')+
           (('focuses',) if focused else ()))
    def selected(keys):
        array(keys,10)
        if len(set(keys))!=len(keys) or any(key not in facts for key in keys):raise ValueError('事实选择重复或越界')
        return [facts[key] for key in keys]
    primary=selected(row['fact_ids']);counter=selected(row['counter_fact_ids']);context=selected(row['context_fact_ids'])
    if not primary or len({fact['task_id'] for fact in primary+counter+context})!=1:raise ValueError('一个行为须选择同一目标下的非空事实')
    task_id=primary[0]['task_id'];task=next(task for task in value['tasks'] if task['id']==task_id)
    def refs(rows):return list({digest(ref):ref for fact in rows for ref in fact['refs']}.values())
    action_refs=refs(primary);behavior='；'.join(fact['text'] for fact in primary)
    if focused:
        array(row['focuses'],3)
        if not row['focuses'] or {focus.get('fact_id') for focus in row['focuses']}!=set(row['fact_ids']):
            raise ValueError('每条被评事实须选择具体本人原句focuses，不能借整条复合事实重复归项')
        action_refs=[]
        for focus_index,focus in enumerate(row['focuses']):
            fields(focus,('fact_id','quote'));text(focus['quote'],400);matches={};available=[]
            for ref in facts[focus['fact_id']]['refs']:
                proof=evidence.cite(ref)
                if 'quote' not in proof:continue
                available.append(proof['quote'])
                position=proof['quote'].find(focus['quote'])
                while position>=0:
                    start=proof['start']+position;end=start+len(focus['quote'])
                    selected_ref=dict(event_id=evidence.reverse[proof['event_id']],start=start,end=end,quote=focus['quote'])
                    matches[(proof['event_id'],start,end)]=selected_ref
                    position=proof['quote'].find(focus['quote'],position+1)
            if len(matches)!=1:raise ValueError(row['id']+'/focuses['+str(focus_index)+']：focus原句须在'+focus['fact_id']+
                '的已读引用中唯一逐字定位，不能扩到其他事实或改写；该事实可选原文='+json.dumps(available,ensure_ascii=False))
            selected_ref=next(iter(matches.values()));evidence.cite(selected_ref);action_refs.append(selected_ref)
        if len({digest(ref) for ref in action_refs})!=len(action_refs):raise ValueError('判定内focus原句重复')
        behavior='；'.join(focus['quote'] for focus in row['focuses'])
    responsibility=row['responsibility']
    if responsibility is not None:
        fields(responsibility,('knowable','controllable','alternative','impact','fact_ids'))
        relevant=selected(responsibility['fact_ids'])
        if any(fact['task_id']!=task_id for fact in relevant):raise ValueError('归责依据须对应同一目标')
        responsibility={**{k:v for k,v in responsibility.items() if k!='fact_ids'},'refs':refs(relevant)}
    return dict({k:v for k,v in row.items() if k not in {'counter_fact_ids','responsibility'}},task_id=task_id,
        need=task['goal'],behavior=behavior,support=action_refs+refs(context),counter=refs(counter),
        responsibility=responsibility)


def validate_item(row,value,evidence,existing):
    fields(row,('item_code','state','score','necessary_gap','blocking','summary','band_reason','adjacent_band_reason',
                'assessments','linked_items','limitations'))
    codes={item['item_code'] for item in value['rubric']['items']}
    code=row['item_code']
    if code not in codes or row['state'] not in STATES:raise ValueError('周期分项或状态不在冻结规则中')
    if value['rubric'].get('opportunity_policy')=='observed_scope_only':
        if row['state']=='no_opportunity':raise ValueError('本规则只评已观察范围；未见行为用unobservable，不推断确无适用机会')
        if row['state']=='unobservable' and row['linked_items'] and not row['assessments']:
            raise ValueError('本项作用已有其他主归时须保留linked，不写成没有本人行为')
    for key in ('summary','band_reason'):text(row[key])
    if row['adjacent_band_reason'] is not None:text(row['adjacent_band_reason'])
    if value['rubric'].get('band_explanation')=='observed_quality_only' and row['adjacent_band_reason'] is not None:
        raise ValueError('本候选只记录有据的本档质量，不填写相邻档未观察义务')
    if type(row['blocking']) is not bool or type(row['necessary_gap']) is not bool:raise ValueError('分项标记须为明确布尔值')
    array(row['linked_items'],12);array(row['limitations'],30);array(row['assessments'],30)
    if any(key not in codes or key==code for key in row['linked_items']):raise ValueError('关联分项越界或自关联')
    if row['state'] in {'data_pending','needs_review'} and not row['blocking']:raise ValueError('技术待处理或待复核不能绕过总分资格')
    if row['state']=='linked' and not row['linked_items']:raise ValueError('关联状态须注明主要归项')
    if row['state']=='scored':
        if not row['assessments']:raise ValueError('数值判断缺少本人行为依据')
        if row['blocking']:raise ValueError('关键待核的分项不能同时作为已评分项')
        if row['score'] not in value['rubric']['bands'] or type(row['score']) is not int:raise ValueError('不是固定档位')
        if row['necessary_gap']!=(row['score']<=40):raise ValueError('必要缺口与档位不一致')
        effect='shortfall' if row['score']<=60 else 'support'
        if not any(a['effect']==effect for a in row['assessments']):raise ValueError('档位缺少相应正证或可归责不足')
    elif row['score'] is not None or row['necessary_gap']:raise ValueError('无数值状态不得补分')
    if value['rubric'].get('stage_owner')=='facts_and_review' and any(a['effect']=='unresolved' for a in row['assessments']):
        if row['state']!='needs_review' or not row['blocking']:raise ValueError('纳入分项的未决依据须保留待复核，不能据此生成数值')
    judgments=[]
    for item in [*existing,row]:
        for assessment in item['assessments']:
            judgments.append(dict({k:v for k,v in assessment.items() if k not in {'evidence_stage','fact_ids','context_fact_ids','focuses'}},item_code=item['item_code']))
    proof={}
    validate_facts(dict(validation_context(value),judgments=judgments),evidence,proof)
    return proof


def materialize(row,behaviors):
    """模型只引用行为ID；程序检查每个行为的唯一主归，再组装阅读内容。"""
    fields(row,('item_code','state','score','necessary_gap','blocking','summary','band_reason','adjacent_band_reason',
                'behavior_ids','linked_items','limitations'))
    array(row['behavior_ids'],30)
    if len(set(row['behavior_ids']))!=len(row['behavior_ids']):raise ValueError('分项内行为ID重复')
    assessments=[]
    for key in row['behavior_ids']:
        if key not in behaviors:raise ValueError('行为尚未登记，请先保存有原文依据的行为')
        behavior=behaviors[key]
        if behavior['item_code']!=row['item_code']:raise ValueError('行为已经主归其他分项；本项只能说明关联，不重复计分')
        assessments.append({k:v for k,v in behavior.items() if k!='item_code'})
    return {**{k:v for k,v in row.items() if k!='behavior_ids'},'assessments':assessments}


def active_item(value,staged):
    saved={row['item_code'] for row in staged.get('items',[])}
    return next((row['item_code'] for row in value['rubric']['items'] if row['item_code'] not in saved),None)


def dispatch(directory,operation,args):
    if operation=='assess':
        fields(args,('behaviors','item'))
        def files():return [directory/'period-staged.json',*(directory/'behavior-stages').glob('*.json'),*(directory/'reads').glob('period-next-*.json')]
        before={path:path.read_bytes() for path in files() if path.is_file()}
        try:
            if args['behaviors']:dispatch(directory,'behaviors',dict(items=args['behaviors']))
            return dispatch(directory,'item',dict(item=args['item']))
        except (ValueError,OSError):
            # 分项不通过时撤回本次行为登记，防止留下不能主归、又不能回改的孤立行为。
            for path in files():
                if path in before:path.write_bytes(before[path])
                elif path.exists():path.unlink()
            raise
    value=packet(directory);evidence=Evidence(directory)
    try:
        if operation=='read':
            public={key:value[key] for key in ('version','case_id','period','rubric','coverage','limitation')}
            if 'assessment_kind' in value:public['assessment_kind']=value['assessment_kind']
            if 'task_associations' in value:public['task_associations']=value['task_associations']
            if 'reconsideration' in value:
                from .reconsideration import read_context
                public['reconsideration']={key:row for key,row in value['reconsideration'].items() if key not in {'frozen_behaviors','frozen_items'}}
                public['records'],public['person_fact_catalog']=read_context(value,evidence)
            public['fact_batches']=[dict(batch_id=batch['batch_id'],tasks=len(batch['tasks']),
                                        inputs=len(batch['input_attributions'])) for batch in value['facts']]
            staged_path=directory/'period-staged.json'
            if staged_path.exists():
                staged=json.loads(staged_path.read_text())
                public['saved_progress']=staged if 'reconsideration' not in value and value.get('item_delivery')!='sequential_items_v2' else dict(version=staged['version'],
                    behaviors={key:{field:row[field] for field in ('id','item_code','fact_ids','focuses','reason') if field in row} for key,row in staged['behaviors'].items()},
                    items=[{field:row[field] for field in ('item_code','state','score','summary','behavior_ids')} for row in staged['items']])
                saved={row['item_code'] for row in staged['items']}
                public['remaining_items']=[row['item_code'] for row in value['rubric']['items'] if row['item_code'] not in saved]
            if value.get('item_delivery') in {'sequential_items_v1','sequential_items_v2'}:
                staged=json.loads(staged_path.read_text()) if staged_path.exists() else {}
                current=active_item(value,staged)
                public['active_item_code']=current
                public['item_delivery']=value['item_delivery']
                public['item_catalog']=[dict(item_code=row['item_code'],name=row['name']) for row in value['rubric']['items']]
                public['rubric']=dict(value['rubric'],items=[row for row in value['rubric']['items'] if row['item_code']==current])
        elif operation=='facts':
            if set(args)-{'batch_id','cursor'} or 'batch_id' not in args:raise ValueError('事实读取参数不符')
            args=dict(batch_id=args['batch_id'],cursor=args.get('cursor',0))
            batch=next((batch for batch in value['facts'] if batch['batch_id']==args['batch_id']),None)
            if batch is None:raise ValueError('事实分区不在本周期')
            public=fact_page(batch,args['cursor'])
        elif operation=='context':
            fields(args,('fact_id','ref_index','reason'));text(args['reason'])
            if len(args['reason'])>200:raise ValueError('须简要说明具体事实疑点')
            if value['rubric'].get('stage_policy')!='temporal_boundary':raise ValueError('旧周期合同不提供此补读入口')
            require_reads(directory,value,evidence)
            facts={fact['id']:fact for task in value['tasks'] for fact in task['process']}
            facts.update({fact['id']:fact for fact in value.get('goal_facts',[])})
            if args['fact_id'] not in facts:raise ValueError('补读须绑定本期已有事实')
            refs=facts[args['fact_id']]['refs'];index=args['ref_index']
            if type(index) is not int or not 0<=index<len(refs):raise ValueError('事实引用序号越界')
            previous=list((directory/'reads').glob('period-context-*.json'))
            destination=directory/'reads'/('period-context-'+digest(args)+'.json')
            if len(previous)>=6 and not destination.exists():raise ValueError('本周期定向补读已达6次，未解决的取证问题须保留待核，不能在评分阶段重做全文取证')
            proof=evidence.cite(refs[index])
            if 'quote' not in proof:raise ValueError('元数据观察没有正文前后文')
            start=max(0,proof['start']-600)
            public=evidence.read(proof['event_id'],start,min(6000,proof['end']-start+600))
            public['period_context']=dict(fact_id=args['fact_id'],ref_index=index,reason=args['reason'],
                limitation='仅交付该事实引用附近原文；未提供部分仍未读，不替代事实层或扩大本人归属。')
        elif operation in {'behaviors','item','finish'}:
            if (directory/'submitted.json').exists():raise ValueError('周期已经完成，修订另建版本')
            if (directory/'review-required.json').exists():raise ValueError('周期已转待复核')
            if value['rubric'].get('stage_owner') in {'incremental_facts','facts_and_review'}:require_reads(directory,value,evidence)
            stage_path=directory/'period-staged.json'
            staged=json.loads(stage_path.read_text()) if stage_path.exists() else dict(version=VERSION,behaviors={},items=[])
            if staged['version']!=VERSION:raise ValueError('周期阶段版本不符')
            behaviors=staged['behaviors'];items=staged['items']
            if operation=='item' and value['rubric'].get('band_explanation')=='observed_quality_only':
                fields(args,('item',))
                if not isinstance(args['item'],dict):raise ValueError('分项须为对象')
                if args['item'].get('adjacent_band_reason') is not None:
                    raise ValueError('本候选只记录有据的本档质量，不填写相邻档未观察义务')
                args=dict(args,item=dict(args['item'],adjacent_band_reason=None))
            if value.get('item_delivery') in {'sequential_items_v1','sequential_items_v2'} and operation in {'behaviors','item'}:
                current=active_item(value,staged)
                incoming=args.get('items',[]) if operation=='behaviors' else [args.get('item',{})]
                if current is None or any(row.get('item_code')!=current for row in incoming):
                    raise ValueError('只能保存当前分项'+str(current)+'；已保存项不重评，后续项须先读取')
                receipt=directory/'reads'/('period-read-'+digest({})+'.json')
                delivered=json.loads(receipt.read_text())
                ready=delivered['result'].get('active_item_code')==current and digest(delivered['result'])==delivered['result_sha256'] and evidence._exposed(delivered['result_sha256'])
                next_receipt=directory/'reads'/('period-next-'+current+'.json')
                if not ready and value.get('item_delivery')=='sequential_items_v2' and next_receipt.exists():
                    delivered=json.loads(next_receipt.read_text())
                    expected=next(item for item in value['rubric']['items'] if item['item_code']==current)
                    ready=delivered['result'].get('next_item')==expected and digest(delivered['result'])==delivered['result_sha256'] and evidence._exposed(delivered['result_sha256'])
                if not ready:
                    raise ValueError('当前分项判据尚未交付，先read_period读取下一项')
            if operation=='behaviors':
                fields(args,('items',));array(args['items'],3)
                proposed=dict(behaviors)
                facts_by_id={fact['id']:dict(fact,task_id=task['id']) for task in value['tasks'] for fact in task['process'] if 'id' in fact}
                facts_by_id.update({fact['id']:fact for fact in value.get('goal_facts',[])})
                facts_by_id.update({fact['id']:fact for fact in value.get('outcome_facts',[])})
                for row in args['items']:
                    if value['rubric'].get('behavior_form')=='fact_selection':row=expand_behavior(row,value,facts_by_id,evidence)
                    if not isinstance(row,dict) or not isinstance(row.get('id'),str):raise ValueError('行为缺少唯一ID')
                    if row.get('item_code') not in {r['item_code'] for r in value['rubric']['items']}:raise ValueError('行为主归不在本期规则')
                    if value['rubric'].get('stage_owner') in {'incremental_facts','facts_and_review'}:
                        fields(row,('id','task_id','item_code','fact_ids','need','behavior','reason','effect','support','counter','responsibility','limitations')+
                               (('context_fact_ids',) if value['rubric'].get('behavior_form')=='fact_selection' else ())+
                               (('focuses',) if value['rubric'].get('action_focus_required') else ()))
                        array(row['fact_ids'],10)
                        if not row['fact_ids'] or any(key not in facts_by_id or facts_by_id[key]['task_id']!=row['task_id'] for key in row['fact_ids']):
                            raise ValueError('须引用本任务事实层已登记的编号，不能新增或改写事实阶段')
                        if len(set(row['fact_ids']))!=len(row['fact_ids']):raise ValueError('事实编号重复')
                        context=[facts_by_id[key] for key in row.get('context_fact_ids',[])]
                        validate_fact_support(row,[facts_by_id[key] for key in row['fact_ids']],evidence,context)
                        constraints=value.get('fact_constraints',{})
                        stages={stage for key in row['fact_ids'] for stage in constraints.get(key,{}).get(
                            'possible_stages',[facts_by_id[key]['evidence_stage']])}
                        blocked=any(constraints.get(key,{}).get('blocked') for key in row['fact_ids']+row.get('context_fact_ids',[]))
                        if blocked and row['effect']!='unresolved':raise ValueError('所引用事实仍有事实、主体或范围争议，只能保留未决')
                        definition=next(r for r in value['rubric']['items'] if r['item_code']==row['item_code'])
                        eligible={stage for facet in definition['observation_facets'] for stage in facet['eligible_stages']}
                        if not stages<=eligible and row['effect']!='unresolved':
                            raise ValueError(row['id']+'引用的事实阶段为'+','.join(sorted(stages))+'，本项允许'+','.join(sorted(eligible))+'；阶段归属事实层，不能更改标签出分')
                        row=dict(row,evidence_stage=next(iter(stages)) if len(stages)==1 else 'mixed')
                    if value['rubric'].get('evidence_stages') and value['rubric'].get('stage_owner')!='facts_and_review':
                        definition=next(r for r in value['rubric']['items'] if r['item_code']==row['item_code'])
                        eligible={stage for facet in definition['observation_facets'] for stage in facet['eligible_stages']}
                        if row.get('evidence_stage') not in eligible|{'mixed'} and not (row.get('evidence_stage')=='unresolved' and row.get('effect')=='unresolved'):
                            raise ValueError('本项不接受该证据阶段；允许='+','.join(sorted(eligible))+'；需按实际行为主归或保留未决，不能把未来要求改称已发生行为')
                    from .reconsideration import check_frozen,require_current_sources
                    check_frozen(value,row,'behaviors')
                    require_current_sources(value,row,evidence)
                    proposed[row['id']]=row
                claims={}
                quality_reasons={}
                for key,row in proposed.items():
                    if value['rubric'].get('assessment_unit')=='quality_aspect':
                        refs={digest(ref):ref for fact_id in row['fact_ids'] for ref in facts_by_id[fact_id]['refs']}
                        pointers=[]
                        for ref in refs.values():
                            proof=evidence.cite(ref)
                            pointers.append((proof['event_id'],proof.get('start',-1),proof.get('end',-1),ref.get('observation','')))
                        source_key=tuple(sorted(set(pointers)))
                        signature=(row['item_code'],row['task_id'],source_key,row['effect'])
                        reason_key=(row['task_id'],source_key,' '.join(row['reason'].split()))
                        if reason_key in quality_reasons and proposed[quality_reasons[reason_key]]['item_code']!=row['item_code']:
                            raise ValueError('相同事实跨分项重复了同一质量说明；须说明不同属性的实际依据，不能换项重复计分')
                        quality_reasons[reason_key]=key
                    else:signature=(row['task_id'],' '.join(row['behavior'].split()))
                    if signature in claims:
                        raise ValueError('同一目标的相同行为已登记为'+claims[signature]+'；请复用原ID并补充依据，不创建重复ID')
                    claims[signature]=key
                validate_facts(dict(validation_context(value),
                    judgments=[{k:v for k,v in row.items() if k not in {'evidence_stage','fact_ids','context_fact_ids','focuses'}} for row in proposed.values()]),evidence)
                existing=[materialize(row,proposed) for row in items]
                for row in existing:validate_item(row,value,evidence,[r for r in existing if r is not row])
                stages=directory/'behavior-stages';stages.mkdir(exist_ok=True,mode=0o700)
                save(stages/(str(len(list(stages.glob('*.json')))+1)+'.json'),dict(previous_sha256=digest(behaviors),items=args['items']))
                staged['behaviors']=proposed;save(stage_path,staged)
                return dict(saved_behaviors=[r['id'] for r in args['items']],primary_items={key:row['item_code'] for key,row in proposed.items()})
            if operation=='item':
                fields(args,('item',));row=args['item'];others=[item for item in items if item['item_code']!=row['item_code']]
                from .reconsideration import check_frozen
                check_frozen(value,row,'items')
                validate_item(materialize(row,behaviors),value,evidence,[materialize(r,behaviors) for r in others])
                staged['items']=others+[row];save(stage_path,staged)
                result=dict(saved_item=row['item_code'],staged_items=len(staged['items']),state='staged_not_submitted')
                if value.get('item_delivery')=='sequential_items_v1':
                    result.update(next_item_code=active_item(value,staged),next_operation='read_period' if active_item(value,staged) else 'finish_analysis')
                elif value.get('item_delivery')=='sequential_items_v2':
                    current=active_item(value,staged)
                    result.update(next_item_code=current,next_item=next((item for item in value['rubric']['items'] if item['item_code']==current),None),
                                  next_operation='evaluate_next_item' if current else 'finish_analysis')
                    if current:save(directory/'reads'/('period-next-'+current+'.json'),
                        dict(input=dict(case_id=value['case_id'],operation='period_next_item',args=dict(after_item=row['item_code'])),
                             result=result,result_sha256=digest(result)))
                return result
            fields(args,('summary','limitations')+(('review_dispositions',) if 'reconsideration' in value else ()))
            text(args['summary']);array(args['limitations'],30)
            require_reads(directory,value,evidence)
            used=[key for row in items for key in row['behavior_ids']]
            if len(used)!=len(set(used)) or set(used)!=set(behaviors):raise ValueError('所有已登记行为须各在唯一主归分项中处置，不能遗漏或重复')
            items=[materialize(row,behaviors) for row in items];proofs={}
            for row in items:proofs.update(validate_item(row,value,evidence,[r for r in items if r is not row]))
            calculated=result_for(directory,value,items)
            from .reconsideration import finish as finish_reconsideration
            reconsidered=finish_reconsideration(value,staged,args,evidence)
            result=dict(version=VERSION,case_id=value['case_id'],packet_sha256=digest(value),rule_id=value['rubric']['rule_id'],
                rule_sha256=value['rubric']['sha256'],period=value['period'],summary=args['summary'],
                limitations=args['limitations'],items=sorted(items,key=lambda row:[r['item_code'] for r in value['rubric']['items']].index(row['item_code'])),
                behaviors=list(behaviors.values()),calculation=calculated,publication='research_candidate',semantic_validation='not_independently_verified')
            if reconsidered is not None:result['reconsideration']=reconsidered
            if value.get('quality_issues'):result['quality_issues']=value['quality_issues']
            save(directory/'submitted.json',result);save(directory/'citations.json',proofs)
            save(directory/'validation.json',dict(candidate_sha256=digest(result),structural_validation='passed'))
            return dict(state='candidate_saved',calculation=calculated,publication='research_candidate')
        else:raise ValueError('未知周期操作')
        save(directory/'reads'/('period-'+operation+'-'+digest(args)+'.json'),
             dict(input=dict(case_id=value['case_id'],operation='batch' if operation=='facts' else 'read' if operation=='context' else 'period_read',args=args),
                  result=public,result_sha256=digest(public)))
        return public
    finally:evidence.close()


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--scope',type=Path,required=True)
    directory=parser.parse_args().scope;request=json.load(sys.stdin)
    try:result=dispatch(directory,request['operation'],request['args'])
    except ValueError as error:
        if request['operation'] in {'behaviors','item','finish','assess'}:
            attempts=directory/'period-errors';attempts.mkdir(exist_ok=True)
            number=len(list(attempts.glob('*.json')))+1
            save(attempts/(str(number)+'.json'),dict(request=request,error=str(error)))
            limit=6 if json.loads((directory/'manifest.json').read_text()).get('sampling') else 2
            if number>=limit:save(directory/'review-required.json',dict(state='needs_review',reason=str(error),save_error_limit=limit))
        raise
    print(json.dumps(result,ensure_ascii=False))


if __name__=='__main__':main()
