"""部分支持不能抹去未知；必要性与反证分开，正常评分入口必须接入。"""
from copy import deepcopy
import json
import unittest
from unittest.mock import Mock,patch

from . import candidate_agent,candidate_protocol as protocol,candidate_task_claims as claims,test_candidate as fixtures
from .evidence import Evidence
from .inventory import save


class TaskClaimTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.CandidateTests();self.f.setUp();self.addCleanup(self.f.tearDown)
        self.f.group()
        value=candidate_agent.dispatch(self.f.directory,'record',dict(event_id='r2',start=0,max_chars=1000));self.f.expose(self.f.directory,value)
        task=self.f.task();task['task']['process'].append(dict(id='p2',text='AI回复已经部署，仅为实际文字',subject='assistant_claim',
            evidence_stage='agent_execution',refs=[self.f.ref(event=1)]))
        task['task']['outcome_refs']=[self.f.ref(event=1)]
        from .task_agent import dispatch
        dispatch(self.f.directory,'task',task);self.f.freeze()
        self.case=self.f.directory
        for alias in ['r1','r2']:
            value=candidate_agent.dispatch(self.case,'record',dict(event_id=alias,start=0,max_chars=1000));self.f.expose(self.case,value)

    def part(self,key='p1',quote='已经部署',kind='artifact',relation='direct',scope='matched',necessary='necessary'):
        source=[] if relation=='unresolved' else [dict(event_id='r2',quote=quote)]
        return dict(id=key,assertion=quote,artifact_refs=[dict(event_id='r2',quote=quote)],
            kind=kind,goal_relation=necessary,goal_reason='合成目标只用于验证数据合同',goal_refs=[self.f.reference],relation=relation,
            source_refs=source,scope_status=scope,scope_refs=[] if scope=='unresolved' else source,
            explanation='实际文字已交付，是否有外部来源按本部分独立保存',
            support_check=dict(alternative_status='unknown' if relation=='unresolved' else 'excluded',
                               scenario='只核可见文字出现，不推出真实部署；未知部分不排除其他解释',refs=source,
                               source_property_quote=None if relation=='unresolved' else quote,
                               property_relation='uncertain' if relation=='unresolved' else 'same_property'))

    def claim(self,parts=None):
        return dict(id='g1',label='合成产物片段',artifact_refs=[dict(event_id='r2',quote='已经部署')],parts=parts or [self.part()],limitations=[],
                    content_kind='assertion',classification_reason='本组包含实际答复的待核主张')

    def store(self,claim):return candidate_agent.dispatch(self.case,'task_claim',dict(task_id='t1',claim=claim))

    def finish(self,kind='artifact',part_refs=None):
        row=protocol.load(self.case/claims.FILE)['t1']
        return candidate_agent.dispatch(self.case,'finish_claims',dict(task_id='t1',coverage=[dict(goal='合成问题',goal_refs=[self.f.reference],
            required_kind=kind,part_refs=part_refs if part_refs is not None else [dict(claim_id='g1',part_id=p['id']) for p in row['claims']['g1']['parts']],
            reason='保留全部部分，不推定部署真实完成')],limitations=[]))

    def test_complete_person_requirement_is_not_rejected_by_shorter_task_heading(self):
        task=deepcopy(protocol.load(self.case/'task-agent-staged.json')['analysis']['tasks'][0])
        evidence=Evidence(self.case)
        try:
            full=evidence.cite(self.f.reference)['quote']
            task['goal_refs']=[dict(event_id=self.f.reference['event_id'],quote=full[:2])]
            claim=self.claim();before=deepcopy(claim)
            self.assertEqual(claims.normalize(evidence,task,claim),before)
            marker=protocol.load(self.case/protocol.MARKER);marker['version']='zhiyongli-evidence-candidate-20261209.98'
            save(self.case/protocol.MARKER,marker)
            with self.assertRaisesRegex(ValueError,'目标引用跨出'):claims.normalize(evidence,task,claim)
        finally:evidence.close()

    def test_task_goal_cannot_be_replaced_with_ai_or_uncertain_person_fact(self):
        task=deepcopy(protocol.load(self.case/'task-agent-staged.json')['analysis']['tasks'][0])
        evidence=Evidence(self.case)
        try:
            row=self.claim();row['parts'][0]['goal_refs']=row['artifact_refs']
            with self.assertRaisesRegex(ValueError,'目标引用跨出'):claims.normalize(evidence,task,row)
            full=evidence.cite(self.f.reference)['quote']
            task['goal_refs']=[dict(event_id=self.f.reference['event_id'],quote=full[:2])]
            for stage in ('background','unresolved'):
                for fact in task['process']:
                    if fact['subject']=='person_instruction':fact['evidence_stage']=stage
                with self.assertRaisesRegex(ValueError,'目标引用跨出'):claims.normalize(evidence,task,self.claim())
            self.assertFalse((self.case/claims.FILE).exists())
        finally:evidence.close()

    def test_textual_support_cannot_satisfy_an_external_requirement_or_gain_e13_grade(self):
        self.store(self.claim());result=self.finish('external')
        self.assertEqual(result['summary']['necessary_unresolved'],['goal:1'])
        self.assertEqual(result['summary']['goal_requirements'][0]['matching_parts'],[])
        for level in (2,3,4):
            with self.assertRaisesRegex(ValueError,'不能补2/3分'):
                claims.guard(self.case,protocol.load(self.case/'task-agent-staged.json'),dict(task_id='t1',facet_code='E13'),'scored',level)

    def test_output_classification_is_mandatory_and_context_cannot_contain_claim_parts(self):
        for mutation in ('missing_kind','missing_reason','unknown_kind','context_with_parts','assertion_without_parts'):
            row=self.claim()
            if mutation=='missing_kind':row.pop('content_kind')
            if mutation=='missing_reason':row.pop('classification_reason')
            if mutation=='unknown_kind':row['content_kind']='successful_artifact'
            if mutation=='context_with_parts':row['content_kind']='context'
            if mutation=='assertion_without_parts':row['parts']=[]
            with self.assertRaises(ValueError):self.store(row)
            self.assertFalse((self.case/claims.FILE).exists())

    def test_context_classification_is_untrusted_and_cannot_itself_satisfy_any_goal(self):
        # 故意提供语义错误分类；程序仅验结构，独立复核仍须否定，不能拿此夹具当金标。
        row=self.claim();row.update(content_kind='context',classification_reason='故意错误的程序夹具分类，待独立复核',parts=[])
        self.store(row)
        result=self.finish('artifact',part_refs=[])
        self.assertEqual(result['summary']['parts'],0)
        self.assertFalse(result['summary']['fully_supported'])
        self.assertEqual(result['summary']['necessary_unresolved'],['goal:1'])
        staged=protocol.load(self.case/'task-agent-staged.json')
        for level in (0,1,2,3,4):
            with self.assertRaisesRegex(ValueError,'必要断言部分尚未证实'):
                claims.guard(self.case,staged,dict(task_id='t1',facet_code='E13'),'scored',level)
        stored=claims.state(self.case,staged)['t1']
        self.assertEqual(stored['claims']['g1']['artifact_refs'],row['artifact_refs'])
        self.assertEqual(stored['completion']['version'],claims.VERSION)
        before=(self.case/claims.FILE).read_bytes()
        changed=deepcopy(row);changed['classification_reason']='事后改成有利解释'
        with self.assertRaisesRegex(ValueError,'已冻结'):self.store(changed)
        self.assertEqual((self.case/claims.FILE).read_bytes(),before)

    def test_context_windows_do_not_hide_unclassified_output_and_do_not_need_fake_goal_parts(self):
        row=self.claim();row.update(content_kind='context',classification_reason='仅验证窗口分类，不证明语义',parts=[],
                                    artifact_refs=[dict(event_id='r2',quote='已经')])
        self.store(row)
        with patch.object(protocol,'focused_review',return_value=False):
            with self.assertRaisesRegex(ValueError,'未核对正文'):self.finish('external',part_refs=[])
        last=self.claim([self.part(quote='部署')]);last['id']='last';last['artifact_refs']=[dict(event_id='r2',quote='部署')]
        self.store(last)
        result=self.finish('external',part_refs=[dict(claim_id='last',part_id='p1')])
        self.assertEqual(result['summary']['parts'],1)
        self.assertEqual(result['summary']['necessary_unresolved'],['goal:1'])
        self.assertEqual(set(protocol.load(self.case/claims.FILE)['t1']['claims']),{'g1','last'})

    def test_possible_or_unknown_alternative_cannot_be_saved_as_supported(self):
        for status in ('possible','unknown'):
            row=self.claim();row['parts'][0]['support_check']['alternative_status']=status
            before=deepcopy(row)
            with self.assertRaisesRegex(ValueError,'其他解释，不能登记支持'):
                self.store(row)
            self.assertEqual(row,before)
            self.assertFalse((self.case/claims.FILE).exists())

    def test_literal_assertion_cannot_expand_original_or_borrow_text_outside_its_artifact_window(self):
        for assertion in ('生产部署已经全部成功','只检查','已经部署；真实验证成功'):
            row=self.claim();row['parts'][0]['assertion']=assertion;before=deepcopy(row)
            with self.assertRaisesRegex(ValueError,'assertion须逐字来自'):
                self.store(row)
            self.assertEqual(row,before)
            self.assertFalse((self.case/claims.FILE).exists())
        row=self.claim([self.part(quote='已经')]);row['parts'][0]['assertion']='部署'
        with self.assertRaisesRegex(ValueError,'assertion须逐字来自'):self.store(row)
        result=self.store(self.claim())
        self.assertEqual(result['saved'],'g1')

    def test_small_output_batches_do_not_rewrite_legacy_contract_or_limit_total_groups(self):
        row=self.claim([self.part(key='p'+str(n)) for n in range(5)])
        with self.assertRaisesRegex(ValueError,'输出容量'):self.store(row)
        self.assertFalse((self.case/claims.FILE).exists())
        evidence=Evidence(self.case)
        try:
            marker=protocol.load(self.case/protocol.MARKER);marker['version']='zhiyongli-evidence-candidate-20261208.77'
            save(self.case/protocol.MARKER,marker)
            legacy={key:value for key,value in row.items() if key not in {'content_kind','classification_reason'}}
            self.assertEqual(claims.normalize(evidence,protocol.load(self.case/'task-agent-staged.json')['analysis']['tasks'][0],legacy),legacy)
            marker['version']=protocol.VERSION;save(self.case/protocol.MARKER,marker)
        finally:evidence.close()
        for n in range(5):
            group=self.claim();group['id']='g'+str(n)
            self.store(group)
        self.assertEqual(len(protocol.load(self.case/claims.FILE)['t1']['claims']),5)

    def test_legacy_candidate_keeps_its_original_assertion_contract_without_rewriting_state(self):
        evidence=Evidence(self.case)
        try:
            for version in (74,75):
                marker=protocol.load(self.case/protocol.MARKER);marker['version']='zhiyongli-evidence-candidate-20261208.'+str(version)
                save(self.case/protocol.MARKER,marker)
                row=self.claim()
                for key in ('content_kind','classification_reason'):row.pop(key)
                for key in ('source_property_quote','property_relation'):row['parts'][0]['support_check'].pop(key)
                if version==74:row['parts'][0]['assertion']='旧版转述保留，不追认新版语义'
                before=deepcopy(row)
                saved=protocol.load(self.case/'task-agent-staged.json')
                self.assertEqual(claims.normalize(evidence,saved['analysis']['tasks'][0],row),before)
        finally:evidence.close()

    def test_property_uncertainty_cannot_be_overridden_by_support_or_counterevidence_label(self):
        for relation in ('direct','entailed_inference','contradiction'):
            for alignment in ('different_property','uncertain'):
                row=self.claim([self.part(relation=relation)])
                row['parts'][0]['support_check']['property_relation']=alignment;before=deepcopy(row)
                with self.assertRaisesRegex(ValueError,'属性尚未对应'):self.store(row)
                self.assertEqual(row,before)
                self.assertFalse((self.case/claims.FILE).exists())

    def test_explicit_property_inference_remains_available_without_claiming_direct_support(self):
        row=self.claim();part=row['parts'][0];part['assertion']='部署'
        part['support_check']['property_relation']='entailed_property'
        part['explanation']='可见“已经部署”包含“部署”子串，只核文本属性，不推出真实执行'
        with self.assertRaisesRegex(ValueError,'属性尚未对应'):self.store(row)
        part['relation']='entailed_inference'
        self.store(row)
        self.assertEqual(self.finish()['summary']['necessary_unresolved'],[])

    def test_source_property_quote_cannot_be_invented_or_borrowed_from_another_reference_window(self):
        for quote in (None,'已经部署并在生产验证','只检查','已经'):
            row=self.claim();row['parts'][0]['source_refs']=[dict(event_id='r2',quote='部署')]
            row['parts'][0]['support_check']['source_property_quote']=quote
            with self.assertRaises(ValueError):self.store(row)
            self.assertFalse((self.case/claims.FILE).exists())
        row=self.claim([self.part(relation='unresolved',scope='unresolved')])
        row['parts'][0]['source_refs']=[dict(event_id='r2',quote='已经')]
        row['parts'][0]['support_check'].update(property_relation='different_property',source_property_quote='已经')
        self.store(row)
        self.assertIn('g1/p1',self.finish()['summary']['necessary_unresolved'])

    def test_literal_failure_reports_original_reference_without_repair_or_new_read_qualification(self):
        row=self.claim();row['parts'][0]['support_check']['source_property_quote']='已经 部署'
        before=deepcopy(row)
        with self.assertRaisesRegex(ValueError,'source_property_quote须逐字来自') as error:self.store(row)
        feedback=json.loads(str(error.exception).split('当前引用原窗口=',1)[1])
        self.assertEqual(feedback['provided_quote'],'已经 部署')
        self.assertEqual(feedback['cited_windows'][0]['quote_prefix'],'已经部署')
        self.assertEqual(feedback['cited_windows'][0]['ref'],row['parts'][0]['source_refs'][0])
        self.assertFalse(feedback['semantic_support_verified'])
        self.assertFalse(feedback['new_read_qualification'])
        self.assertEqual(row,before)
        self.assertFalse((self.case/claims.FILE).exists())

    def test_literal_diagnostic_limits_its_preview_without_fusing_or_normalizing_windows(self):
        refs=[dict(event_id='r1',span_id='L1'),dict(event_id='r2',span_id='L1')]
        evidence=Mock();evidence.cite.side_effect=[dict(start=0,end=1500,quote='甲'*1500),
                                                 dict(start=10,end=15,quote='乙\n 丙丁')]
        before=deepcopy(refs)
        result=json.loads(claims.literal_reference_feedback(evidence,refs,'甲乙 丙丁'))
        self.assertEqual(result['cited_windows'][0]['quote_prefix'],'甲'*1000)
        self.assertEqual(result['cited_windows'][0]['total_quote_chars'],1500)
        self.assertTrue(result['cited_windows'][0]['prefix_truncated'])
        self.assertEqual(result['cited_windows'][1]['quote_prefix'],'乙\n 丙丁')
        self.assertFalse(result['cited_windows'][1]['prefix_truncated'])
        self.assertEqual(refs,before)

    def test_excluded_alternative_requires_delivered_source_and_strict_fields(self):
        for mutate in (
            lambda check:check.update(refs=[]),
            lambda check:check.update(refs=[dict(event_id='r1',start=10000,end=10001)]),
            lambda check:check.update(extra=True),
            lambda check:check.pop('scenario'),
        ):
            row=self.claim();mutate(row['parts'][0]['support_check']);before=deepcopy(row)
            with self.assertRaises(ValueError):self.store(row)
            self.assertEqual(row,before)
            self.assertFalse((self.case/claims.FILE).exists())

    def test_unresolved_with_possible_alternative_remains_unknown(self):
        row=self.claim([self.part(relation='unresolved',scope='unresolved')])
        row['parts'][0]['support_check']['alternative_status']='possible'
        self.store(row)
        result=self.finish()
        self.assertFalse(result['summary']['fully_supported'])
        self.assertIn('g1/p1',result['summary']['necessary_unresolved'])

    def test_each_goal_uses_its_own_parts_and_cannot_borrow_supported_parts_from_another_goal(self):
        self.store(self.claim([self.part(quote='已经'),self.part('p2','部署','external','unresolved','unresolved')]))
        row=protocol.load(self.case/claims.FILE)['t1']['claims']['g1']
        coverage=[dict(goal='合成产物文字',goal_refs=[self.f.reference],required_kind='artifact',part_refs=[dict(claim_id='g1',part_id='p1')],reason='仅核文字'),
            dict(goal='合成外部结果',goal_refs=[self.f.reference],required_kind='external',part_refs=[dict(claim_id='g1',part_id='p2')],reason='缺证不自动给分')]
        summary=claims.aggregate([row],coverage)
        self.assertEqual([r['status'] for r in summary['goal_requirements']],['supported','unknown'])
        self.assertIn('goal:2',summary['necessary_unresolved'])
        coverage[1]['part_refs']=[dict(claim_id='another',part_id='part')]
        with self.assertRaisesRegex(ValueError,'具体断言部分'):claims.aggregate([row],coverage)

    def test_required_goal_does_not_lose_counterevidence_when_part_was_labeled_incidental(self):
        row=self.claim([self.part(relation='contradiction',necessary='incidental')]);self.store(row)
        summary=self.finish()['summary']
        self.assertIn('goal:1',summary['necessary_contradicted'])
        with self.assertRaisesRegex(ValueError,'明确反证'):
            claims.guard(self.case,protocol.load(self.case/'task-agent-staged.json'),dict(task_id='t1',facet_code='E13'),'scored',3)

    def test_returned_part_references_are_structured_and_legacy_strings_never_get_guessed(self):
        result=self.store(self.claim())
        self.assertEqual(result['part_refs'],[dict(claim_id='g1',part_id='p1')])
        before=(self.case/claims.FILE).read_bytes()
        for ref in ['g1:p1','g1/p1','p1']:
            with self.assertRaises(ValueError):self.finish(part_refs=[ref])
            self.assertEqual((self.case/claims.FILE).read_bytes(),before)
        self.finish(part_refs=result['part_refs'])

    def test_visible_reply_cannot_be_skipped_as_empty_claim_closure(self):
        with self.assertRaisesRegex(ValueError,'已有可见答复'):
            candidate_agent.dispatch(self.case,'finish_claims',dict(task_id='t1',coverage=[dict(goal='合成问题',goal_refs=[self.f.reference],
                required_kind='external',part_refs=[],reason='不能借空核查跳过已见产物')],limitations=[]))
        self.assertFalse((self.case/claims.FILE).exists())

    def test_input_only_task_keeps_unknown_output_without_blocking_personal_behavior_assessment(self):
        saved=protocol.load(self.case/'task-agent-staged.json');saved['analysis']['tasks'][0]['process']=saved['analysis']['tasks'][0]['process'][:1]
        saved['analysis']['tasks'][0]['outcome_refs']=saved['analysis']['tasks'][0]['goal_refs']
        save(self.case/'task-agent-staged.json',saved)
        # 本测试显式构造无产物的程序场景，不把改写后的任务冒充原冻结事实。
        from .candidate_task_sources import build as source_scope
        chosen=protocol.load(self.case/'candidate-selection.json')
        chosen['task_source_scopes']={'t1':source_scope(self.f.evidence,saved['analysis']['tasks'][0])}
        save(self.case/'candidate-selection.json',chosen)
        result=candidate_agent.dispatch(self.case,'finish_claims',dict(task_id='t1',coverage=[dict(goal='实际结果尚未观察',goal_refs=[self.f.reference],
            required_kind='execution',part_refs=[],reason='已核事实只有本人要求，不补造执行')],limitations=[]))
        self.assertFalse(result['summary']['fully_supported']);self.assertEqual(result['summary']['necessary_unresolved'],['goal:1'])
        claims.guard(self.case,saved,dict(task_id='t1',facet_code='E13'),'unobservable',None)

    def test_compound_partial_support_is_aggregated_without_overall_label_or_imputation(self):
        row=self.claim([self.part(quote='已经'),self.part('p2','部署','external','unresolved','unresolved')])
        self.store(row);result=self.finish()
        self.assertFalse(result['summary']['fully_supported']);self.assertEqual(result['summary']['necessary_unresolved'],['g1/p2'])
        saved=protocol.load(self.case/'task-agent-staged.json')
        with self.assertRaisesRegex(ValueError,'不能补2/3分'):claims.guard(self.case,saved,dict(task_id='t1',facet_code='E13'),'scored',3)
        with self.assertRaisesRegex(ValueError,'不能补2/3分'):claims.guard(self.case,saved,dict(task_id='t1',facet_code='E13'),'scored',2)
        claims.guard(self.case,saved,dict(task_id='t1',facet_code='E13'),'unobservable',None)

        injected=deepcopy(row);injected['fully_supported']=True
        e=Evidence(self.case)
        try:
            with self.assertRaises(ValueError):claims.normalize(e,saved['analysis']['tasks'][0],injected)
        finally:e.close()

    def test_incidental_unknown_is_visible_without_creating_an_unrelated_quality_requirement(self):
        self.store(self.claim([self.part(quote='已经'),self.part('p2','部署','external','unresolved','unresolved','incidental')]))
        result=self.finish();self.assertFalse(result['summary']['fully_supported']);self.assertEqual(result['summary']['necessary_unresolved'],[])
        claims.guard(self.case,protocol.load(self.case/'task-agent-staged.json'),dict(task_id='t1',facet_code='E13'),'scored',3)

    def test_positive_counterevidence_blocks_adequate_but_does_not_automatically_assign_low_grade(self):
        self.store(self.claim([self.part(relation='contradiction')]))
        self.finish();saved=protocol.load(self.case/'task-agent-staged.json')
        with self.assertRaisesRegex(ValueError,'明确反证'):claims.guard(self.case,saved,dict(task_id='t1',facet_code='E13'),'scored',3)
        claims.guard(self.case,saved,dict(task_id='t1',facet_code='E13'),'scored',2)

    def test_cannot_omit_unknown_half_and_ref_errors_locate_actual_field(self):
        with self.assertRaisesRegex(ValueError,'未核对部分'):self.store(self.claim([self.part(quote='已经')]))
        with self.assertRaisesRegex(ValueError,r'parts\[0\].source_refs\[0\]'):self.store(self.claim([self.part(kind='external')]))
        self.assertFalse((self.case/claims.FILE).exists())

    def test_actual_candidate_quality_entry_requires_claim_check_before_e13_score(self):
        args=dict(task_id='t1',items=[dict(item_code='E1',observations=[dict(facet_code='E1'+str(i),fact_ids=['t1:p1'],context_fact_ids=['t1:p2'],
            decision=self.f.decision('E1'+str(i),self.f.reference),evidence_state='sufficient',evidence_note='合成观察，不是语义真值',limitations=[]) for i in (1,2,3)],
            capability_cases=[dict(id='c1',capability_kind='direct_model',capability_name='模型文字回复',workflow_origin='none',trigger_mode='direct_request',trigger='只检查',trigger_fact_ids=['t1:p1'],
                definition='合成模型回复',definition_fact_ids=[],execution_state='partial',steps=[],execution_fact_ids=['t1:p2'],effect='仅证明回复存在',limitations=[])])])
        with self.assertRaisesRegex(ValueError,'先save_task_claim'):candidate_agent.dispatch(self.case,'compact_quality_batch',args)
        self.store(self.claim());self.finish()
        candidate_agent.dispatch(self.case,'compact_quality_batch',args)
        stored=protocol.load(self.case/'task-agent-staged.json')
        self.assertTrue(any(o['facet_code']=='E13' for item in stored['items'] for o in item['quality_score']['observations']))
        with self.assertRaisesRegex(ValueError,'E13已经保存'):self.store(self.claim())

    def test_immutable_claims_and_checkpoint_survive_recovery_without_new_reading(self):
        self.store(self.claim())
        changed=self.claim();changed['parts'][0]['explanation']='改写结论'
        with self.assertRaisesRegex(ValueError,'不覆盖'):self.store(changed)
        save(self.case/'run-state.json',dict(state='context_budget_exhausted',requests=1,request_limit=100))
        from .production_runner import recover
        target=self.f.root/'recovered';recover(self.case,target,1)
        self.assertEqual((target/claims.FILE).read_bytes(),(self.case/claims.FILE).read_bytes())
        result=candidate_agent.dispatch(target,'read_claims',dict(task_id='t1',cursor=0))
        self.assertEqual(result['records'],[])

    def test_batched_checkpoint_read_preserves_all_judgments_and_the_wire_limit(self):
        for index in range(32):
            row=self.claim([self.part(relation='unresolved',scope='unresolved')]) if index%2 else self.claim()
            row['id']='g'+str(index);self.store(row)
        original=(self.case/claims.FILE).read_bytes();stored=json.loads(original)['t1']['claims']
        pages=[];received=[];cursor=0
        while True:
            page=candidate_agent.dispatch(self.case,'read_claims',dict(task_id='t1',cursor=cursor))
            self.assertLessEqual(len(json.dumps(page,ensure_ascii=False).encode()),24000)
            self.assertEqual(page['records'],[])
            self.assertEqual(page['summary'],claims.aggregate(list(stored.values())))
            self.assertEqual(page['part_refs'],claims.part_references(page['claims']))
            pages.append(page);received.extend(page['claims'])
            if page['next_cursor'] is None:break
            self.assertGreater(page['next_cursor'],cursor);cursor=page['next_cursor']
        self.assertGreater(len(pages),1)
        self.assertLess(len(pages),len(stored))
        self.assertEqual(received,list(stored.values()))
        self.assertEqual((self.case/claims.FILE).read_bytes(),original)

    def test_legacy_checkpoint_still_reads_one_group_and_end_cursor_is_empty(self):
        marker=protocol.load(self.case/protocol.MARKER);marker['version']='zhiyongli-evidence-candidate-20261208.78'
        save(self.case/protocol.MARKER,marker);evidence=Evidence(self.case)
        try:
            saved=protocol.load(self.case/'task-agent-staged.json')
            for index in range(3):
                row=self.claim();row['id']='g'+str(index)
                for key in ('content_kind','classification_reason'):row.pop(key)
                claims.dispatch(self.case,evidence,saved,'claim',dict(task_id='t1',claim=row))
            first=claims.dispatch(self.case,evidence,saved,'read',dict(task_id='t1',cursor=0))
            self.assertEqual([c['id'] for c in first['claims']],['g0'])
            self.assertEqual(first['next_cursor'],1)
            end=claims.dispatch(self.case,evidence,saved,'read',dict(task_id='t1',cursor=3))
            self.assertEqual(end['claims'],[]);self.assertIsNone(end['next_cursor'])
            for cursor in (-1,4,True):
                with self.assertRaisesRegex(ValueError,'游标无效'):
                    claims.dispatch(self.case,evidence,saved,'read',dict(task_id='t1',cursor=cursor))
        finally:evidence.close()
