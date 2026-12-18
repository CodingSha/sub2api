"""新流程的故障、覆盖、追加和独立复核边界；合成测试不是实际员工能力真值。"""
import copy
import json
from pathlib import Path
import unittest
import urllib.error
from unittest.mock import patch

from . import candidate_protocol as protocol, candidate_agent, candidate_review, candidate_inventory, candidate_decision
from .assessment_support import analyze
from .evidence import Evidence
from .formal import build as formal
from .inventory import save, file_fingerprint
from .production_runner import ProductionRunner, Incomplete
from .quality_agent import save_item
from .quality_rule import ITEM_CODES
from .task_agent import state
from . import test_task_quality as fixtures
from .timeline import digest
from .candidate_run import run, phase, launch, validate_output
from .candidate_item_selection import enabled as item_selection_enabled
from .candidate_faults import classify
from .backend_bundle import convert


class SupportTests(unittest.TestCase):
    def test_shared_source_metadata_roundtrip_keeps_exceptions_and_absence(self):
        from . import candidate_wire
        rows=[dict(event_id='r'+str(index+1),protocol_role='assistant',kind='tool_result',side='response',
                   requires_input_attribution=False,chars=4,truncated=False,restricted=False,
                   context_group='group',occurred_at=None,source_issues=[],offset_unit='unicode_codepoints',
                   start=0,end=4,spans=[dict(span_id='L1',start=0,end=4,text='完整原文')]) for index in range(10)]
        rows[0].update(protocol_role='user',requires_input_attribution=True,occurred_at='2026-12-07T08:00:00+08:00')
        rows[1].pop('source_issues')
        rows[2]['spans'].append(dict(kind='answer',text='特殊片段',start=1,end=3))
        value=dict(records=rows,next_cursor=None);before=copy.deepcopy(value)
        packed=candidate_wire.encode(value)
        self.assertIn('record_defaults',packed)
        self.assertNotIn('source_issues',packed['record_defaults'])
        self.assertEqual(packed['records'][0]['protocol_role'],'user')
        self.assertEqual(candidate_wire.decode(packed),value)
        self.assertEqual(candidate_wire.encode(packed),packed)
        self.assertEqual(value,before)
        self.assertLess(len(json.dumps(packed,ensure_ascii=False)),len(json.dumps(value,ensure_ascii=False)))

    def test_shared_metadata_cannot_supply_source_identity_or_unmarked_fields(self):
        from . import candidate_wire
        for key in ['event_id','start','end','spans']:
            with self.assertRaisesRegex(ValueError,'元数据'):
                candidate_wire.decode(dict(span_columns=candidate_wire.COLUMNS,records=[],record_defaults={key:None}))
        with self.assertRaisesRegex(ValueError,'编码声明'):
            candidate_wire.decode(dict(records=[],record_defaults=dict(kind='text')))
        with self.assertRaisesRegex(ValueError,'编码声明'):
            candidate_wire.encode(dict(records=[],record_defaults=dict(kind='text')))

    def test_known_execution_capacity_stop_is_not_an_unknown_network_failure(self):
        for state,category in [('budget_exhausted','request_budget_exhausted'),('context_budget_exhausted','context_capacity_exhausted'),('output_limit','output_capacity_exhausted')]:
            result=classify(RuntimeError(),execution_segments=[dict(state=state)])
            self.assertEqual(result,dict(category=category,retryable=False))
        self.assertEqual(classify(RuntimeError(),execution_segments=[dict(state='completed')])['category'],'unknown_requires_review')
        self.assertEqual(classify(TimeoutError(),execution_segments=[dict(state='budget_exhausted')])['category'],'transient_transport')

    def test_only_explicit_tool_error_stop_is_classified_as_contract_failure(self):
        segment=dict(state='needs_review',stop_cause='needs_review',tool_errors=10,tool_error_limit=10)
        self.assertEqual(classify(RuntimeError(),execution_segments=[segment]),dict(category='execution_contract_stop',retryable=False))
        self.assertEqual(classify(RuntimeError(),execution_segments=[dict(segment,tool_errors=9)])['category'],'unknown_requires_review')
        self.assertEqual(classify(RuntimeError(),execution_segments=[dict(state='needs_review')])['category'],'unknown_requires_review')

    def test_tool_invocation_alone_cannot_prove_a_completed_or_failed_workflow_step(self):
        from types import SimpleNamespace
        evidence=SimpleNamespace(_row=lambda event_id:event_id,_header=lambda row:dict(kind='tool_call'))
        analysis=dict(tasks=[dict(id='t1',process=[dict(id='f1',refs=[dict(event_id='r1',span_id='L1')])])])
        case=dict(task_id='t1',steps=[dict(name='调用检索',state='completed',fact_ids=['f1'])])
        for state in ['completed','failed']:
            case['steps'][0]['state']=state
            with self.assertRaisesRegex(ValueError,'只有工具调用'):
                candidate_agent.check_completed_steps(evidence,analysis,[case])
        case['steps'][0]['state']='invoked'
        candidate_agent.check_completed_steps(evidence,analysis,[case])
        case.update(execution_state='failed',execution_fact_ids=['f1'])
        with self.assertRaisesRegex(ValueError,'不能证明failed'):
            candidate_agent.check_completed_steps(evidence,analysis,[case])
        case['execution_state']='invoked'
        case['steps'][0]['state']='completed'
        evidence._header=lambda row:dict(kind='tool_result')
        candidate_agent.check_completed_steps(evidence,analysis,[case])

    def test_deterministic_http_errors_and_unknown_500_never_auto_retry(self):
        for code in (400,401,403,404,409,422,500):
            error=urllib.error.HTTPError('http://127.0.0.1',code,'synthetic',None,None)
            self.assertFalse(classify(error)['retryable'])
        self.assertTrue(classify(TimeoutError())['retryable'])
        self.assertTrue(classify(urllib.error.HTTPError('http://127.0.0.1',503,'synthetic',None,None))['retryable'])
        self.assertFalse(classify(ValueError())['retryable'])
    def test_incomplete_source_never_gains_total_from_support_analysis(self):
        result=analyze(fixtures.items(),source_complete=False)
        self.assertIsNone(result['calculation']['score'])
        self.assertTrue(all(row['calculation']['score'] is None for row in result['leave_one_task_out']))

    def test_missing_subitem_is_visible_without_imputation(self):
        data = fixtures.items()
        data[0]['quality_score']['observations'] = []
        support = analyze(data)
        self.assertEqual(support['calculation']['score'], '85.0')
        self.assertEqual(support['missing_items'], ['P1'])
        self.assertEqual(support['missing_facets'], ['P11','P12','P13'])
        self.assertIsNone(support['leave_one_task_out'][0]['calculation']['score'])

    def test_perturbation_does_not_rewrite_real_judgments(self):
        data = fixtures.items(); original = copy.deepcopy(data)
        result = analyze(data)
        self.assertEqual(data, original)
        self.assertEqual(result['adjacent_level_sensitivity']['experiments'], 48)
        self.assertNotEqual(result['adjacent_level_sensitivity']['maximum_absolute_total_change'], '0')


class CandidateTests(unittest.TestCase):
    setUpBase = fixtures.QualityAgentTests.setUpBase
    task = fixtures.QualityAgentTests.task
    ref = fixtures.QualityAgentTests.ref
    observation = fixtures.QualityAgentTests.observation
    save = fixtures.QualityAgentTests.save
    report = fixtures.QualityAgentTests.report

    def setUp(self):
        fixtures.QualityAgentTests.setUp(self)
        protocol.initialize(self.directory)
        save(self.directory/'execution-policy.json', dict(require_model_exposure=True))

    def tearDown(self):
        # 先回收已退出读取的SQLite连接，再清理virtiofs上的程序夹具。
        import gc
        gc.collect()
        fixtures.QualityAgentTests.tearDown(self)

    def expose(self, directory, value):
        save(directory/'exposures'/('test-'+digest(value)+'.json'),
             dict(case_id=json.loads((directory/'manifest.json').read_text())['case_id'], result_sha256=[digest(value)]))

    def group(self):
        result = protocol.dispatch(self.directory, 'group', dict(group_id='g1',cursor=0))
        self.expose(self.directory, result)
        record = next(row for row in result['records'] if row['event_id'] == self.ids[0])
        self.reference = dict(event_id=record['event_id'], span_id=record['spans'][0]['span_id'])
        return result

    def test_navigation_occurrence_reference_is_copyable_but_cannot_prove_text_semantics(self):
        from .candidate_wire import decode
        page=protocol.dispatch(self.directory,'batch',dict(cursor=0));group=decode(page)['groups'][0]
        ref=group['occurrence_ref']
        self.assertEqual(ref,dict(event_id=group['record_ids'][0],observation='occurrence'))
        with self.assertRaisesRegex(ValueError,'未交付'):self.evidence.cite(ref)
        self.expose(self.directory,page);proof=self.evidence.cite(ref)
        self.assertIn('metadata',proof);self.assertNotIn('quote',proof)

    def disposition(self, disposition='task'):
        return dict(group_id='g1', disposition=disposition, task_id='t1' if disposition == 'task' else None,
                    reason='合成来源处置，引用不证明AI已经部署', refs=[self.reference])

    def freeze(self,relationship='no_match',selected=True):
        self.group()
        protocol.dispatch(self.directory,'dispositions',dict(items=[self.disposition()]))
        source=candidate_agent.dispatch(self.directory,'all_sources',dict(terms=['部署'],cursor=0))
        self.expose(self.directory,source)
        result=candidate_agent.dispatch(self.directory,'task_sources',dict(terms=['部署'],cursor=0))
        self.expose(self.directory,result)
        execution=candidate_agent.dispatch(self.directory,'execution_sources',dict(terms=['部署'],cursor=0))
        self.expose(self.directory,execution)
        checks=[]
        for code in ITEM_CODES:
            checks.append(dict(item_code=code,search_receipt=result['search_receipt'],source_search_receipt=source['source_search_receipt'],reason='合成测试的反证检索，不认定AI自报为部署成功'))
            if item_selection_enabled(protocol.VERSION):
                checks[-1]['task_ids']=['t1'] if selected else []
        selection=dict(tasks=[dict(task_id='t1',scene='合成只读检查',stages=['current_instruction'],
                                  selected=selected,reason='合成取证选择边界，不代表真实语义校准结论')],counter_checks=checks,
                       execution_checks=[dict(task_id='t1',execution_search_receipt=execution['execution_search_receipt'],relationship=relationship,fact_ids=[],reason='合成范围只含文字；执行回执查询未命中不当作无执行的证明')])
        from .candidate_item_selection import source_links_enabled
        if source_links_enabled(protocol.VERSION):selection['tasks'][0]['source_candidate_ids']=['t1']
        return protocol.dispatch(self.directory,'selection',selection)

    def test_unselected_tasks_finish_without_scores_and_without_claim_instructions(self):
        from .candidate_stages import current
        frozen=self.freeze(selected=False)
        self.assertTrue(all(value==0 for value in frozen['selected_by_item'].values()))
        self.assertIn('save_quality_item',frozen['next'])
        self.assertNotIn('finish_task_claims',frozen['next'])
        self.assertEqual(current(self.directory),dict(name='empty_items'))
        before=protocol.load(self.directory/'task-agent-staged.json')['analysis']
        with self.assertRaisesRegex(ValueError,'不属于冻结选材'):
            candidate_agent.dispatch(self.directory,'quality_item',dict(item_code='P1',
                observations=[dict(task_id='t1',facet_code='P11')],capability_cases=[]))
        for code in ITEM_CODES:
            candidate_agent.dispatch(self.directory,'compact_quality_item',dict(item_code=code,observations=[]))
        self.assertEqual(current(self.directory),dict(name='report'))
        candidate_agent.dispatch(self.directory,'quality_finish',dict(summary='合成未选任务无分收尾，不是实际能力判断',limitations=[]))
        submitted=protocol.load(self.directory/'submitted.json')
        self.assertEqual(submitted['analysis'],before)
        self.assertIsNone(submitted['calculation']['score'])
        self.assertEqual(submitted['semantic_validation'],'not_independently_verified')
        self.assertEqual(len(submitted['items']),8)
        self.assertTrue(all(not item['quality_score']['observations'] for item in submitted['items']))
        self.assertFalse(protocol.load(self.directory/'report.json')['candidate_protocol']['production_import_allowed'])

    def test_unscored_fact_revision_preserves_original_and_freezes_with_selection(self):
        from .candidate_fact_revision import verify
        self.group();protocol.dispatch(self.directory,'dispositions',dict(items=[self.disposition()]))
        path=self.directory/'task-agent-staged.json';saved=protocol.load(path)
        fact=saved['analysis']['tasks'][0]['process'][0]
        args=dict(task_id='t1',fact_id=fact['id'],expected_fact_sha256=digest(fact),
            replacement=dict(id=fact['id'],text='合成更正：明确只做检查',refs=[self.reference],person_stage='current_instruction'),
            reason='合成检查更正留痕，不是员工判断',correction_refs=[self.reference])
        before=path.read_bytes()
        with self.assertRaisesRegex(ValueError,'摘要不符'):
            candidate_agent.dispatch(self.directory,'revise_fact',dict(args,expected_fact_sha256='0'*64))
        self.assertEqual(path.read_bytes(),before)
        candidate_agent.dispatch(self.directory,'revise_fact',args)
        updated=protocol.load(path);verify(updated)
        self.assertEqual(updated['fact_revisions'][0]['before'],fact)
        self.assertEqual(updated['analysis']['tasks'][0]['process'][0]['text'],args['replacement']['text'])
        after=path.read_bytes()
        self.assertEqual(candidate_agent.dispatch(self.directory,'revise_fact',args)['state'],'fact_revision_already_applied')
        self.assertEqual(path.read_bytes(),after)
        corrupt=copy.deepcopy(updated);corrupt['analysis']['tasks'][0]['process'][0]['text']='改写当前事实'
        with self.assertRaisesRegex(ValueError,'当前事实不一致'):verify(corrupt)
        self.freeze()
        with self.assertRaisesRegex(ValueError,'冻结前'):
            candidate_agent.dispatch(self.directory,'revise_fact',args)
        self.assertEqual(path.read_bytes(),after)

    def test_source_query_can_support_multiple_item_checks_but_not_foreign_case(self):
        self.freeze()
        chosen=protocol.load(self.directory/'candidate-selection.json')
        self.assertEqual(len(chosen['counter_checks']),8)
        names={row['search_receipt'] for row in chosen['counter_checks']}
        self.assertEqual(len(names),1)
        path=self.directory/'reads'/names.pop();proof=protocol.load(path)
        proof['input']['case_id']='foreign-case';save(path,proof)
        args={key:chosen[key] for key in ('tasks','counter_checks','unselected_candidates','execution_checks')}
        with self.assertRaisesRegex(ValueError,'真实检索|读取回执签名'):
            protocol.dispatch(self.directory,'selection',args)

    def test_source_query_does_not_accept_task_or_item_identifiers(self):
        with self.assertRaisesRegex(ValueError,'多余'):
            candidate_agent.dispatch(self.directory,'task_sources',dict(terms=['部署'],cursor=0,item_code='P3'))
        with self.assertRaisesRegex(ValueError,'不使用任务编号'):
            candidate_agent.dispatch(self.directory,'search',dict(terms=['部署'],cursor=0,item_code='P1'))

    def test_selection_catalog_requires_exposure_and_rejects_changed_proofs(self):
        query=candidate_agent.dispatch(self.directory,'task_sources',dict(terms=['部署'],cursor=0))
        listed=candidate_agent.dispatch(self.directory,'candidates',dict(cursor=0))
        self.assertEqual(listed['search_receipts']['task_search']['total_exposed'],0)
        self.expose(self.directory,query)
        listed=candidate_agent.dispatch(self.directory,'candidates',dict(cursor=0))
        self.assertEqual(listed['search_receipts']['task_search']['exposed_receipts'][0]['receipt'],query['search_receipt'])
        self.assertEqual(listed['search_receipts']['task_search']['exposed_receipts'][0]['terms'],['部署'])
        self.assertEqual(listed['search_receipts']['task_search']['exposed_receipts'][0]['returned_event_ids'],[])
        self.assertEqual(listed['search_receipts']['source_search']['total_exposed'],0)
        path=self.directory/'reads'/query['search_receipt'];proof=protocol.load(path)
        proof['result']['next_cursor']=999;save(path,proof)
        with self.assertRaisesRegex(ValueError,'摘要不符|签名不符'):
            candidate_agent.dispatch(self.directory,'candidates',dict(cursor=0))

    def test_wrong_search_type_gives_actionable_guidance_without_substitution(self):
        self.freeze()
        path=self.directory/'candidate-selection.json';chosen=protocol.load(path);path.unlink()
        args={key:chosen[key] for key in ('tasks','counter_checks','unselected_candidates','execution_checks')}
        execution=args['execution_checks'][0]['execution_search_receipt']
        args['counter_checks'][0]['search_receipt']=execution
        with self.assertRaisesRegex(ValueError,'必须先调用search_task_sources'):
            protocol.dispatch(self.directory,'selection',args)
        self.assertFalse(path.exists())
        self.assertEqual(args['counter_checks'][0]['search_receipt'],execution)

    def test_short_receipts_preserve_same_verified_source_selection(self):
        original=self.freeze();path=self.directory/'candidate-selection.json';chosen=protocol.load(path);path.unlink()
        args={key:copy.deepcopy(chosen[key]) for key in ('tasks','counter_checks','unselected_candidates','execution_checks')}
        for row in args['counter_checks']:
            for key in ('search_receipt','source_search_receipt'):row[key]=protocol.receipt_handle(row[key])
        for row in args['execution_checks']:row['execution_search_receipt']=protocol.receipt_handle(row['execution_search_receipt'])
        result=protocol.dispatch(self.directory,'selection',args)
        self.assertEqual(result,original)
        saved=protocol.load(path)
        for key in ('analysis_sha256','inventory_sha256','source_dispositions_sha256','source_occurrence_bindings'):
            self.assertEqual(saved[key],chosen[key])
        for row in saved['counter_checks']:
            prior=next(check for check in chosen['counter_checks'] if check['item_code']==row['item_code'])
            for key,kind in [('search_receipt','task'),('source_search_receipt','source')]:
                self.assertEqual(protocol.resolve_receipt(self.directory,row[key],kind),prior[key])

    def test_short_receipts_reject_wrong_kind_missing_and_ambiguous_match(self):
        self.freeze();chosen=protocol.load(self.directory/'candidate-selection.json')
        name=chosen['counter_checks'][0]['search_receipt'];short=protocol.receipt_handle(name)
        self.assertEqual(protocol.resolve_receipt(self.directory,short,'task'),name)
        with self.assertRaisesRegex(ValueError,'执行回执检索的回执名无效'):
            protocol.execution_search(self.directory,self.evidence,short)
        with self.assertRaisesRegex(ValueError,'不存在或有歧义'):
            protocol.resolve_receipt(self.directory,'T'+'0'*12,'task')
        other='candidate-task-search-'+short[1:]+'f'*52+'.json'
        self.assertNotEqual(other,name)
        save(self.directory/'reads'/other,protocol.load(self.directory/'reads'/name))
        with self.assertRaisesRegex(ValueError,'不存在或有歧义'):
            protocol.resolve_receipt(self.directory,short,'task')

    def test_short_execution_receipt_still_requires_actual_exposure(self):
        result=candidate_agent.dispatch(self.directory,'execution_sources',dict(terms=['部署'],cursor=0))
        self.assertEqual(result['receipt_handle'],protocol.receipt_handle(result['execution_search_receipt']))
        with self.assertRaisesRegex(ValueError,'实际交付'):
            protocol.execution_search(self.directory,self.evidence,result['receipt_handle'])
        self.expose(self.directory,result)
        self.assertEqual(protocol.execution_search(self.directory,self.evidence,result['receipt_handle'])['result_sha256'],digest(result))

    def short_finish_fixture(self):
        self.freeze();self.report(workflow=True)
        chosen=protocol.load(self.directory/'candidate-selection.json')
        # 合成报告构造器会追加回复事实；只为此工程夹具重绑选材，不修改真实冻结结果。
        chosen['analysis_sha256']=digest(state(self.directory,self.evidence)['analysis'])
        for row in chosen['counter_checks']:
            for key in ('search_receipt','source_search_receipt'):row[key]=protocol.receipt_handle(row[key])
        for row in chosen['execution_checks']:row['execution_search_receipt']=protocol.receipt_handle(row['execution_search_receipt'])
        save(self.directory/'candidate-selection.json',chosen)
        for name in ('report.json','submitted.json'):(self.directory/name).unlink()
        return chosen

    def test_short_receipts_complete_candidate_report_without_opening_handle_as_file(self):
        self.short_finish_fixture()
        result=candidate_agent.dispatch(self.directory,'quality_finish',dict(summary='工程夹具收尾',limitations=[]))
        self.assertEqual(result['state'],'candidate_pending_independent_review')
        report=protocol.load(self.directory/'report.json')
        self.assertEqual(report['version'],protocol.VERSION)
        self.assertEqual(report['coverage']['source_screening']['source_searches_with_unread_matches'],0)
        self.assertFalse(report['candidate_protocol']['production_import_allowed'])

    def test_missing_short_source_receipt_fails_before_writing_partial_report(self):
        chosen=self.short_finish_fixture()
        for row in chosen['counter_checks']:row['source_search_receipt']='S'+'0'*12
        save(self.directory/'candidate-selection.json',chosen)
        with self.assertRaisesRegex(ValueError,'不存在或有歧义'):
            candidate_agent.dispatch(self.directory,'quality_finish',dict(summary='工程夹具收尾',limitations=[]))
        self.assertFalse((self.directory/'report.json').exists())
        self.assertFalse((self.directory/'submitted.json').exists())

    def test_progress_reports_missing_facets_even_when_item_header_exists(self):
        self.freeze();self.save('P1')
        staged=protocol.load(self.directory/'task-agent-staged.json')
        staged['items'][0]['quality_score']['observations'].pop(1)
        save(self.directory/'task-agent-staged.json',staged)
        result=candidate_agent.dispatch(self.directory,'progress',{})
        self.assertIn('P1',result['remaining'])
        progress=result['assessment_progress']
        self.assertEqual(progress['missing_by_item']['P1']['tasks'],[dict(task_id='t1',facets=['P12'])])
        self.assertEqual(progress['saved_decisions'],2)
        self.assertEqual(progress['remaining_decisions'],22)
        with self.assertRaisesRegex(ValueError,'P12'):
            protocol.check_assessed(self.directory,staged)

    def test_completed_grid_still_rejects_duplicate_or_unselected_decisions(self):
        chosen=self.short_finish_fixture();staged=protocol.load(self.directory/'task-agent-staged.json')
        self.assertEqual(protocol.assessment_progress(chosen,staged)['remaining_decisions'],0)
        row=copy.deepcopy(staged['items'][0]['quality_score']['observations'][0])
        staged['items'][0]['quality_score']['observations'].append(row)
        self.assertEqual(protocol.assessment_progress(chosen,staged)['duplicate_count'],1)
        with self.assertRaisesRegex(ValueError,'duplicates'):
            protocol.check_assessed(self.directory,staged)
        row['task_id']='unselected'
        self.assertEqual(protocol.assessment_progress(chosen,staged)['unexpected_count'],1)
        with self.assertRaisesRegex(ValueError,'unselected'):
            protocol.check_assessed(self.directory,staged)

    def test_selection_preflight_lists_all_blocked_tasks_without_resolving_them(self):
        self.group();protocol.dispatch(self.directory,'dispositions',dict(items=[self.disposition('unresolved')]))
        saved=state(self.directory,self.evidence)['analysis']['tasks'];first=copy.deepcopy(saved[0]);second=dict(first,id='t2')
        pending={'t1':[dict(id='bad1')],'t2':[dict(id='bad2')]};save(self.directory/'pending-task-facts.json',pending)
        before=protocol.load(self.directory/'source-dispositions.json')
        result=protocol.selection_blockers(self.directory,self.evidence,{'t1':first,'t2':second})
        self.assertEqual(result['unresolved_person_input_groups'],{'t1':['g1'],'t2':['g1']})
        self.assertEqual(result['pending_fact_ids'],{'t1':['bad1'],'t2':['bad2']})
        self.assertEqual(protocol.load(self.directory/'source-dispositions.json'),before)
        self.assertEqual(protocol.load(self.directory/'pending-task-facts.json'),pending)

    def test_progress_explicitly_restores_frozen_selection_phase(self):
        self.group()
        progress=candidate_agent.dispatch(self.directory,'progress',{})
        self.assertFalse(progress['evidence_selection']['frozen'])
        self.freeze();path=self.directory/'candidate-selection.json';before=path.read_bytes()
        progress=candidate_agent.dispatch(self.directory,'progress',{})
        self.assertTrue(progress['evidence_selection']['frozen'])
        self.assertEqual(progress['evidence_selection']['selected_task_ids'],['t1'])
        self.assertIn('不重建任务或重复冻结',progress['evidence_selection']['next'])
        self.assertEqual(path.read_bytes(),before)

    def test_related_execution_cannot_freeze_without_a_linked_task_fact(self):
        self.freeze();path=self.directory/'candidate-selection.json';chosen=protocol.load(path);path.unlink()
        args={key:chosen[key] for key in ('tasks','counter_checks','unselected_candidates','execution_checks')}
        check=args['execution_checks'][0];check.update(relationship='related')
        proof=dict(result=dict(records=[dict(event_id='r1')]))
        with patch('tools.zhiyongli.rebuild.candidate_protocol.execution_search',return_value=proof):
            with self.assertRaisesRegex(ValueError,'先save_task_process'):
                protocol.dispatch(self.directory,'selection',args)
        self.assertFalse(path.exists())
        self.assertEqual(check['fact_ids'],[])

    def test_selection_reports_all_execution_errors_without_freezing(self):
        self.freeze();path=self.directory/'candidate-selection.json';chosen=protocol.load(path);path.unlink()
        saved=state(self.directory,self.evidence);other=copy.deepcopy(saved['analysis']['tasks'][0]);other['id']='t2'
        saved['analysis']['tasks'].append(other)
        args={key:chosen[key] for key in ('tasks','counter_checks','unselected_candidates','execution_checks')}
        args['tasks'].append(dict(args['tasks'][0],task_id='t2',selected=False))
        args['execution_checks'].append(dict(args['execution_checks'][0],task_id='t2'))
        with patch('tools.zhiyongli.rebuild.candidate_protocol.check_execution_facts',side_effect=ValueError('合成执行引用不符')) as validate:
            with self.assertRaises(ValueError) as stopped:
                protocol.selection(self.directory,self.evidence,saved,args)
        self.assertEqual(validate.call_count,2)
        self.assertIn('t1',str(stopped.exception));self.assertIn('t2',str(stopped.exception))
        self.assertFalse(path.exists())

    def test_execution_relationship_must_match_real_hits_and_task_source_type(self):
        self.freeze();chosen=protocol.load(self.directory/'candidate-selection.json');check=chosen['execution_checks'][0]
        task=state(self.directory,self.evidence)['analysis']['tasks'][0]
        with self.assertRaisesRegex(ValueError,'实际命中不符'):
            protocol.check_execution_facts(self.evidence,task,dict(result=dict(records=[dict(event_id='r1')])),check)
        check=dict(check,relationship='related',fact_ids=[task['process'][0]['id']])
        with self.assertRaisesRegex(ValueError,'tool_feedback'):
            protocol.check_execution_facts(self.evidence,task,dict(result=dict(records=[dict(event_id='r1')])),check)

    def test_historical_tool_result_cannot_be_linked_as_current_execution(self):
        reader=unittest.mock.Mock();reader.reverse={}
        reader.cite.return_value=dict(record_alias='r1',event_id='event1')
        reader._header.return_value=dict(kind='tool_result',context_only=True)
        task=dict(id='t1',process=[dict(id='t1:p1',subject='tool_feedback',evidence_stage='agent_execution',refs=[dict(event_id='r1',span_id='L1')])])
        check=dict(task_id='t1',execution_search_receipt='fixture',relationship='related',fact_ids=['t1:p1'],reason='仅验证历史背景不能冒充本期执行')
        with self.assertRaisesRegex(ValueError,'context_only'):
            protocol.check_execution_facts(reader,task,dict(result=dict(records=[dict(event_id='r1')])),check)

    def test_saved_task_facts_fill_byte_capacity_without_a_four_fact_cutoff(self):
        self.group()
        saved=state(self.directory,self.evidence);task=saved['analysis']['tasks'][0]
        task['process']=[dict(copy.deepcopy(task['process'][0]),id='t1:fixture'+str(index)) for index in range(6)]
        save(self.directory/'task-agent-staged.json',saved)
        page=candidate_agent.dispatch(self.directory,'saved_task',dict(task_id='t1',cursor=0))
        self.assertEqual(len(page['facts']),6)
        self.assertIsNone(page['next_cursor'])
        self.assertLessEqual(len(json.dumps(page,ensure_ascii=False).encode()),24000)

    def test_saved_fact_pages_deliver_full_task_goal_when_fact_quote_is_narrower(self):
        from .candidate_wire import decode
        self.group()
        saved=state(self.directory,self.evidence);task=saved['analysis']['tasks'][0]
        task['goal_refs']=[dict(event_id='r1',quote='只检查，不修改')]
        task['process'][0]['refs']=[dict(event_id='r1',quote='检查')]
        save(self.directory/'task-agent-staged.json',saved)
        before=(self.directory/'task-agent-staged.json').read_bytes()
        for operation,args in [('saved_task',dict(task_id='t1',cursor=0)),
                               ('saved_tasks',dict(task_ids=['t1'],cursor=0,expected_batch_sha256=None))]:
            page=candidate_agent.dispatch(self.directory,operation,args)
            decoded=decode(page)
            self.assertTrue(any(record['event_id']=='r1' and record['start']==0 and record['end']==7
                                for record in decoded['records']))
            self.assertLessEqual(len(json.dumps(page,ensure_ascii=False).encode()),24000)
        self.assertEqual((self.directory/'task-agent-staged.json').read_bytes(),before)

    def test_saved_task_batch_preserves_tasks_facts_sources_and_binds_pagination(self):
        self.group()
        saved=state(self.directory,self.evidence);first=saved['analysis']['tasks'][0]
        second=copy.deepcopy(first);second['id']='t2'
        second['process']=[dict(row,id=row['id'].replace('t1:','t2:')) for row in second['process']]
        saved['analysis']['tasks'].append(second)
        save(self.directory/'task-agent-staged.json',saved)
        args=dict(task_ids=['t1','t2'],cursor=0,expected_batch_sha256=None)
        page=candidate_agent.dispatch(self.directory,'saved_tasks',args)
        self.assertEqual([row['task']['id'] for row in page['tasks']],['t1','t2'])
        self.assertEqual([row['facts'] for row in page['tasks']],[first['process'],second['process']])
        for row in page['tasks']:
            locations=[item for entry in row['claim_reference_catalogue']['records'] for item in entry['fact_ref_locations']]
            expected=[dict(fact_id=fact['id'],ref_index=index) for fact in row['facts'] for index in range(len(fact['refs']))]
            key=lambda item:(item['fact_id'],item['ref_index'])
            self.assertEqual(sorted(locations,key=key),sorted(expected,key=key))
        self.assertIsNone(page['next_cursor'])
        self.assertLessEqual(len(json.dumps(page,ensure_ascii=False).encode()),22000)
        self.assertTrue(page['records'])
        with self.assertRaisesRegex(ValueError,'事实已变化'):
            candidate_agent.dispatch(self.directory,'saved_tasks',dict(args,task_ids=['t2','t1'],expected_batch_sha256=page['batch_sha256']))
        with self.assertRaisesRegex(ValueError,'事实已变化'):
            candidate_agent.dispatch(self.directory,'saved_tasks',dict(args,cursor=1))
        first['goal']+=' 真实状态修订后的说明'
        save(self.directory/'task-agent-staged.json',saved)
        with self.assertRaisesRegex(ValueError,'事实已变化'):
            candidate_agent.dispatch(self.directory,'saved_tasks',dict(args,expected_batch_sha256=page['batch_sha256']))

    def test_selection_catalog_reports_actual_saved_stages(self):
        self.freeze()
        listed=candidate_agent.dispatch(self.directory,'candidates',dict(cursor=0))
        self.assertEqual(listed['saved_task_ids'],['t1'])
        self.assertEqual(listed['candidates'][0]['saved_stages'],['current_instruction'])
        eligibility=listed['candidates'][0]['selection_eligibility']
        self.assertTrue(eligibility['selectable'])
        self.assertEqual(eligibility['reason_code'],'saved_person_input_present')

    def test_selection_eligibility_never_promotes_agent_activity_or_foreign_occurrences(self):
        from types import SimpleNamespace
        evidence=SimpleNamespace(reverse={'event1':'r1','event2':'r2'},cite=lambda ref:dict(event_id=ref['event_id']))
        task=dict(process=[dict(subject='assistant_claim',refs=[dict(event_id='event1')]),
                           dict(subject='tool_feedback',refs=[dict(event_id='event2')])])
        before=copy.deepcopy(task)
        result=protocol.selection_eligibility(evidence,task,{'r1','r2'})
        self.assertFalse(result['selectable']);self.assertEqual(result['person_instruction_occurrences'],[])
        self.assertEqual(task,before)
        task['process'].append(dict(subject='person_instruction',refs=[dict(event_id='event1')]))
        self.assertEqual(protocol.selection_eligibility(evidence,task,{'r2'})['person_instruction_occurrences'],[])
        self.assertEqual(protocol.selection_eligibility(evidence,task,{'r1','r2'})['person_instruction_occurrences'],['r1'])

    def test_selection_catalog_pages_by_actual_bytes_without_losing_titles_or_eligibility(self):
        self.freeze();saved=protocol.load(self.directory/'task-agent-staged.json')
        template=saved['analysis']['tasks'][0]
        # 这里只构造目录容量夹具，不把重复任务或来源分配作为有效评分选材。
        tasks=[dict(copy.deepcopy(template),id='t'+str(n),title='合成目录长标题😀'*60+str(n)) for n in range(25)]
        saved['analysis']['tasks']=tasks
        dispositions={'g'+str(n):dict(disposition='task',task_id=t['id']) for n,t in enumerate(tasks)}
        navigation=copy.deepcopy(protocol.source_inventory(self.evidence))
        group_template=next(iter(navigation['groups'].values()))
        navigation['groups']={group:dict(group_template,occurrence_ids=['r1'])for group in dispositions}
        got=[];cursor=0
        with patch('tools.zhiyongli.rebuild.task_agent.state',return_value=saved), \
                patch.object(protocol,'state',return_value=dispositions), \
                patch.object(protocol,'source_inventory',return_value=navigation), \
                patch.object(protocol,'selection_blockers',return_value={}), \
                patch.object(protocol,'search_receipt_catalog',return_value={}):
            while True:
                page=protocol.dispatch(self.directory,'candidates',dict(cursor=cursor))
                self.assertLessEqual(len(json.dumps(page,ensure_ascii=False).encode()),24000)
                self.assertTrue(page['candidates']);got.extend(page['candidates'])
                if page['next_cursor'] is None:break
                self.assertGreater(page['next_cursor'],cursor);cursor=page['next_cursor']
        expected={task['id']:task['title'] for task in tasks}
        self.assertEqual({row['candidate_id']:row['saved_task_title'] for row in got},expected)
        self.assertEqual(len(got),len(expected))
        self.assertTrue(all(row['selection_eligibility']['selectable'] for row in got))

    def test_disposition_reports_group_and_task_id_without_changing_the_label(self):
        self.group();row=self.disposition();row['task_id']=None
        other=dict(row,group_id='g-does-not-exist')
        with self.assertRaisesRegex(ValueError,'g1.*task_id.*g-does-not-exist.*来源组未知'):
            protocol.dispatch(self.directory,'dispositions',dict(items=[row,other]))
        self.assertEqual(protocol.state(self.directory),{})
        self.assertEqual(row['disposition'],'task')
        self.assertIsNone(row['task_id'])

    def test_invalid_later_disposition_does_not_write_earlier_revision_history(self):
        self.group();protocol.dispatch(self.directory,'dispositions',dict(items=[self.disposition()]))
        path=self.directory/'source-dispositions.json';before=path.read_bytes()
        row=self.disposition('background');other=dict(row,group_id='g-does-not-exist')
        with self.assertRaisesRegex(ValueError,'本次未保存'):
            protocol.dispatch(self.directory,'dispositions',dict(items=[row,other]))
        self.assertEqual(path.read_bytes(),before)
        self.assertFalse((self.directory/'disposition-history').exists())

    def test_feedback_is_not_an_extra_input_occurrence_and_remains_searchable(self):
        page=protocol.dispatch(self.directory,'batch',dict(cursor=0))
        group=page['groups'][0]
        self.assertEqual(group['input_occurrences'],1)
        self.assertIsNone(group['additional_occurrences_cursor'])
        self.assertGreater(group['canonical_request_context_records'],0)
        result=self.group()
        self.assertEqual({row['event_id'] for row in result['records']},{self.ids[0]})
        self.assertIsNone(result['next_cursor'])
        exhausted=protocol.dispatch(self.directory,'group',dict(group_id='g1',cursor=1))
        self.assertEqual(exhausted['records'],[])
        feedback=candidate_agent.dispatch(self.directory,'all_sources',dict(terms=['部署'],cursor=0))
        self.assertIn(self.ids[1],{row['event_id'] for row in feedback['records']})

    def test_navigation_still_requires_actual_exposure_before_disposition(self):
        self.group()
        for path in (self.directory/'exposures').glob('*.json'):path.unlink()
        with self.assertRaisesRegex(ValueError,'尚未实际交付|未交付|原文'):
            protocol.dispatch(self.directory,'dispositions',dict(items=[self.disposition()]))

    def test_pending_navigation_allows_targeted_evidence_but_cannot_advance_page(self):
        page=protocol.dispatch(self.directory,'batch',dict(cursor=0));self.expose(self.directory,page)
        record=page['records'][0]
        self.reference=dict(event_id=record['event_id'],span_id=record['spans'][0]['span_id'])
        result=candidate_agent.dispatch(self.directory,'context',dict(event_id='r1',cursor=0))
        self.assertEqual(result['current_anchor'],'r1')
        read=candidate_agent.dispatch(self.directory,'record',dict(event_id='r1',start=0,max_chars=20))
        self.assertEqual(read['event_id'],'r1')
        self.assertEqual(protocol.state(self.directory),{})
        with self.assertRaisesRegex(ValueError,'当前批次'):
            protocol.dispatch(self.directory,'batch',dict(cursor=1))
        protocol.dispatch(self.directory,'dispositions',dict(items=[self.disposition('unresolved')]))
        result=candidate_agent.dispatch(self.directory,'context',dict(event_id='r1',cursor=0))
        self.assertEqual(result['current_anchor'],'r1')
        self.assertEqual(protocol.state(self.directory)['g1']['disposition'],'unresolved')

    def test_context_locates_real_reply_without_claiming_task_completion(self):
        with patch('tools.zhiyongli.rebuild.task_index.context',return_value=dict(records=[],next_cursor=7,limitation='程序导航')):
            result=candidate_agent.dispatch(self.directory,'context',dict(event_id='r1',cursor=0,scope='session'))
        self.assertEqual(result['same_request_reply'],'r2')
        self.assertEqual({row['event_id'] for row in result['records']},{'r1','r2'})
        self.assertEqual(result['next_cursor'],7)
        self.assertIn('不自动证明任务完成',result['limitation'])
        self.expose(self.directory,result)
        from .candidate_wire import decode
        record=next(row for row in decode(result)['records'] if row['event_id']=='r2')
        self.assertEqual(self.evidence.cite(dict(event_id='r2',span_id=record['spans'][0]['span_id']))['record_alias'],'r2')

    def test_unknown_role_response_is_linked_without_becoming_an_assistant_reply(self):
        original=self.evidence._row
        response_id=original('r2')['id']
        def opaque_response(alias):
            row=original(alias)
            return dict(row,protocol_role='unknown',kind='opaque') if row['id']==response_id else row
        with patch.object(self.evidence,'_row',side_effect=opaque_response),patch(
                'tools.zhiyongli.rebuild.task_index.context',return_value=dict(records=[],next_cursor=7,limitation='程序导航')):
            result=protocol.task_context(self.evidence,'r1',0,scope='session')
        self.assertIsNone(result['same_request_reply'])
        self.assertEqual(result['same_request_responses'],['r2'])
        response=next(row for row in result['records'] if row['event_id']=='r2')
        self.assertEqual((response['protocol_role'],response['kind']),('unknown','opaque'))
        self.assertEqual(result['next_cursor'],7)

    def test_assessment_context_checkpoint_retains_two_targets_until_task_save(self):
        # 此用例核对旧冻结合同；106起的新合同另由OpenTargetTests验证。
        version='zhiyongli-evidence-candidate-20261210.105'
        marker=protocol.load(self.directory/protocol.MARKER)
        save(self.directory/protocol.MARKER,dict(marker,version=version))
        self.enterContext(patch.object(protocol,'VERSION',version))
        self.group()
        for remaining,alias in [(1,'r1'),(0,'r2')]:
            result=candidate_agent.dispatch(self.directory,'context',dict(event_id=alias,cursor=0))
            self.assertEqual(result['context_checkpoint']['remaining_new_contexts'],remaining)
            self.assertEqual(result['context_checkpoint']['pending_contexts'],['r1','r2'][:2-remaining])
        candidate_agent.dispatch(self.directory,'context',dict(event_id='r1',cursor=0))
        blocked=candidate_agent.dispatch(self.directory,'context',dict(event_id='unopened-target',cursor=0))
        self.assertEqual(blocked['phase'],'checkpoint_required')
        self.assertEqual(blocked['records'],[])
        pending_path=self.directory/'task-reading-progress.json'
        self.assertEqual(protocol.load(pending_path),['r1','r2'])
        candidate_agent.dispatch(self.directory,'task',self.task())
        self.assertEqual(protocol.load(pending_path),[])
        candidate_agent.dispatch(self.directory,'context',dict(event_id='r1',cursor=0))
        self.assertEqual(protocol.load(pending_path),['r1'])

    def test_independent_review_does_not_require_assessment_task_writes(self):
        review=self.make_review();pending=review/'task-reading-progress.json'
        save(pending,['other-target-a','other-target-b'])
        result=candidate_agent.dispatch(review,'context',dict(event_id='r1',cursor=0))
        self.assertNotEqual(result.get('phase'),'checkpoint_required')
        self.assertNotIn('context_checkpoint',result)
        self.assertEqual(protocol.load(pending),['other-target-a','other-target-b'])

    def test_invalid_context_does_not_consume_an_unsaved_target_slot(self):
        self.group()
        pending=self.directory/'task-reading-progress.json';before=pending.read_bytes()
        with self.assertRaises(ValueError):
            candidate_agent.dispatch(self.directory,'context',dict(event_id='invalid-target',cursor=0))
        self.assertEqual(pending.read_bytes(),before)

    def test_review_group_catalog_matches_occurrence_reading_scope(self):
        review=self.make_review()
        page=candidate_review.dispatch(review,'page',dict(cursor=0))
        target=next(row for row in page['targets'] if row['kind']=='group')
        self.assertEqual(target['material']['source_record_ids'],['r1'])
        self.assertIsNone(target['material']['next_source_cursor'])
        self.assertGreater(target['material']['canonical_request_context_records'],0)
        self.assertEqual(target['material']['same_request_responses'],{'r1':['r2']})
        self.assertTrue(any(row['event_id']=='r2' for row in target['required_sources']))

    def test_input_challenge_can_cite_its_actually_delivered_response(self):
        review=self.make_review()
        parent,report,saved,_=candidate_review.inputs(review)
        targets=[dict(id='challenge:response',kind='challenge',value=dict(
            source_kind='input',event_ids=['r1'],request_key='input:g1'))]
        with patch.object(candidate_review,'inputs',return_value=(parent,report,saved,targets)):
            page=candidate_review.dispatch(review,'page',dict(cursor=0));self.expose(review,page)
            from .candidate_wire import decode
            response=next(row for row in decode(page)['records'] if row['event_id']=='r2')
            candidate_review.dispatch(review,'findings',dict(findings=[dict(target_id='challenge:response',
                verdict='supported',decision=None,reason='仅工程夹具：核对对应输出，不证明语义正确',
                refs=[dict(event_id='r2',span_id=response['spans'][0]['span_id'])])]))
        finding=json.loads((review/'candidate-review-staged.json').read_text())['challenge:response']
        self.assertEqual(finding['verdict'],'supported')

    def test_source_triage_gate_cannot_be_bypassed_by_scoring(self):
        with self.assertRaisesRegex(ValueError,'来源处置与选材'):
            candidate_agent.dispatch(self.directory,'quality_item',dict(item_code='P1',observations=[],capability_cases=[]))

    def test_unread_navigation_cannot_be_saved_as_resolved(self):
        result=protocol.dispatch(self.directory,'batch',dict(cursor=0))
        record=result['records'][0]
        self.reference=dict(event_id=record['event_id'],span_id=record['spans'][0]['span_id'])
        for disposition in ('task','unresolved'):
            with self.assertRaisesRegex(ValueError,'实际交付|未交付|原文'):
                protocol.dispatch(self.directory,'dispositions',dict(items=[self.disposition(disposition)]))

    def test_unresolved_navigation_is_preserved_separately_from_delivery(self):
        self.freeze()
        chosen=protocol.load(self.directory/'candidate-selection.json')
        (self.directory/'candidate-selection.json').unlink()
        protocol.dispatch(self.directory,'dispositions',dict(items=[self.disposition('unresolved')]))
        chosen={key:chosen[key] for key in ('tasks','counter_checks','unselected_candidates','execution_checks')}
        chosen['tasks'][0]['selected']=False
        with self.assertRaisesRegex(ValueError,'来源仍未闭环'):
            protocol.dispatch(self.directory,'selection',chosen)
        self.assertFalse((self.directory/'candidate-selection.json').exists())
        self.assertEqual(protocol.state(self.directory)['g1']['disposition'],'unresolved')

    def test_selected_personal_input_cannot_freeze_with_stale_unresolved_navigation(self):
        self.freeze()
        chosen=protocol.load(self.directory/'candidate-selection.json');(self.directory/'candidate-selection.json').unlink()
        chosen={key:chosen[key] for key in ('tasks','counter_checks','unselected_candidates','execution_checks')}
        protocol.dispatch(self.directory,'dispositions',dict(items=[self.disposition('unresolved')]))
        with self.assertRaisesRegex(ValueError,'来源仍未闭环'):
            protocol.dispatch(self.directory,'selection',chosen)
        self.assertFalse((self.directory/'candidate-selection.json').exists())
        self.assertEqual(protocol.state(self.directory)['g1']['disposition'],'unresolved')
        protocol.dispatch(self.directory,'dispositions',dict(items=[self.disposition()]))
        result=protocol.dispatch(self.directory,'selection',chosen)
        self.assertEqual(result['unresolved_navigation_groups'],[])

    def test_selection_freezes_facts_and_dispositions(self):
        self.freeze()
        with self.assertRaisesRegex(ValueError,'已冻结'):
            protocol.dispatch(self.directory,'dispositions',dict(items=[self.disposition('background')]))
        with self.assertRaisesRegex(ValueError,'事实修订'):
            candidate_agent.dispatch(self.directory,'observed_task',dict(task=self.task()['task']))

    def test_search_receipt_cannot_be_forged_or_traversed(self):
        self.freeze()
        chosen=json.loads((self.directory/'candidate-selection.json').read_text())
        chosen['counter_checks'][0]['search_receipt']='../outside.json'
        chosen={key:chosen[key] for key in ('tasks','counter_checks','unselected_candidates','execution_checks')}
        with self.assertRaisesRegex(ValueError,'回执名'):
            protocol.dispatch(self.directory,'selection',chosen)

    def test_selected_task_cannot_silently_disappear_at_finish(self):
        self.freeze()
        with self.assertRaisesRegex(ValueError,'尚未完成'):
            candidate_agent.dispatch(self.directory,'quality_finish',dict(summary='不能提交未完成',limitations=[]))
        self.assertFalse((self.directory/'submitted.json').exists())

    def test_selected_task_cannot_skip_workflow_applicability_as_empty_item(self):
        self.freeze()
        self.report(workflow=True)
        saved=state(self.directory,self.evidence)
        chosen=protocol.load(self.directory/'candidate-selection.json')
        # 合成报告辅助方法补充了工作流事实；绑定这份完整合成事实，再检查漏项边界。
        chosen['analysis_sha256']=digest(saved['analysis']);save(self.directory/'candidate-selection.json',chosen)
        protocol.check_assessed(self.directory,saved)
        next(item for item in saved['items'] if item['item_code']=='E2')['quality_score']['observations']=[]
        with self.assertRaisesRegex(ValueError,'尚未完成'):
            protocol.check_assessed(self.directory,saved)

    def test_marker_prevents_production_entry_and_formalization(self):
        with self.assertRaisesRegex(ValueError,'隔离候选'):
            formal(self.directory)
        runner=ProductionRunner(self.root,runtime=self.root,model_config=self.root/'none',model_slot=self.root/'slot')
        with self.assertRaisesRegex(Incomplete,'隔离候选'):
            runner.evaluate(self.directory)
        self.assertFalse((self.directory/'production-state.json').exists())
        with self.assertRaisesRegex(ValueError,'报告版本'):
            convert(dict(version=protocol.VERSION),user_email='fixture@example.invalid')

    def test_output_cannot_write_under_sources_or_production_state(self):
        for output in (self.directory/'nested',Path('/state/new-candidate'),Path('/data/zhiyongli/state/new-candidate')):
            with self.assertRaisesRegex(ValueError,'隔离|生产状态'):
                validate_output(output,self.directory)
            self.assertFalse(output.exists())

    def test_frozen_manifest_mismatch_stops_candidate(self):
        marker=json.loads((self.directory/'candidate-policy.json').read_text());marker['production_import_allowed']=True
        save(self.directory/'candidate-policy.json',marker)
        with self.assertRaisesRegex(ValueError,'策略'):
            candidate_agent.dispatch(self.directory,'overview',{})

    def test_more_than_four_tasks_can_append_without_regrading_or_changing_default(self):
        self.group()
        saved=state(self.directory,self.evidence)
        task=saved['analysis']['tasks'][0]
        for index in range(2,6):
            child=copy.deepcopy(task);child['id']='t'+str(index)
            for fact in child['process']:fact['id']=child['id']+':p1'
            saved['analysis']['tasks'].append(child)
        def args(ids):
            return dict(item_code='P1',capability_cases=[],observations=[dict(self.observation('P1',i),task_id=key,fact_ids=[key+':p1']) for key in ids for i in (1,2,3)])
        save_item(self.directory,self.evidence,saved,args(['t1','t2','t3','t4']),append=True)
        saved=state(self.directory,self.evidence)
        with self.assertRaisesRegex(ValueError,'已完成'):
            save_item(self.directory,self.evidence,saved,args(['t5']))
        save_item(self.directory,self.evidence,saved,args(['t5']),append=True)
        updated=state(self.directory,self.evidence)
        self.assertEqual(updated['items'][0]['quality_score']['facets'][0]['observed_tasks'],5)
        with self.assertRaisesRegex(ValueError,'重复'):
            save_item(self.directory,self.evidence,updated,args(['t1']),append=True)

    def make_review(self,unresolved=False,execution_uncertain=False):
        self.freeze(relationship='uncertain' if execution_uncertain else 'no_match')
        # 合成报告验证工程绑定；本测试中的审计替身不计入真实模型验收。
        self.report(workflow=True)
        chosen=json.loads((self.directory/'candidate-selection.json').read_text())
        if unresolved:
            dispositions=protocol.state(self.directory)
            dispositions['g1'].update(disposition='unresolved',task_id=None)
            save(self.directory/'source-dispositions.json',dispositions)
            chosen['source_dispositions_sha256']=digest(dispositions)
            chosen['unresolved_navigation_groups']=['g1']
        from .candidate_task_sources import build as source_scope
        fixture_tasks=json.loads((self.directory/'task-agent-staged.json').read_text())['analysis']['tasks']
        chosen['task_source_scopes']={task['id']:source_scope(self.evidence,task) for task in fixture_tasks if any(row['task_id']==task['id'] and row['selected'] for row in chosen['tasks'])}
        chosen['analysis_sha256']=digest(json.loads((self.directory/'task-agent-staged.json').read_text())['analysis'])
        save(self.directory/'candidate-selection.json',chosen)
        report=json.loads((self.directory/'report.json').read_text())
        report.update(version=protocol.VERSION,status='research_candidate',review_sampling=chosen['independent_challenges'])
        if protocol.focused_review(self.directory):
            from .candidate_review_scope import select
            report['review_sampling']['observation_policy']=select(protocol.load(self.directory/'task-agent-staged.json')['items'])
        report.pop('sha256');report['sha256']=digest(report)
        save(self.directory/'report.json',report)
        save(self.directory/'run-state.json',dict(requests=1,request_limit=100,cumulative_requests=1))
        review=self.root/'review'
        with patch('tools.zhiyongli.rebuild.candidate_review.audit',return_value=dict(ready_for_semantic_review=True,cumulative_requests=1)):
            candidate_review.prepare(self.directory,review)
        save(review/'execution-policy.json',dict(require_model_exposure=True))
        return review

    def decision(self,code,ref,*,state='scored',level=3):
        value = dict(applicability='not_applicable' if state=='not_applicable' else 'applicable',
            applicability_reason='合成任务的适用性，只验证合同',scope_refs=[ref],
            behavior_status='observed' if state=='scored' else 'unobserved',
            behavior_kind=candidate_decision.GATES[code][0][0] if state=='scored' else 'unobserved',
            behavior_description='合成行为，不构成员工能力真值',behavior_refs=[ref] if state=='scored' else [],
            requirements=[] if state!='scored' else [dict(condition=candidate_decision.policy()['required_core'][code],need_basis='criterion',
                assessment='observed_partial' if level==2 else 'met',support_refs=[ref],explanation='明确来源，仅测试确定性映射')],
            performance='ordinary',gap_level=None)
        if code in {'E13','E23'} and state=='scored':
            value['requirements'].append(dict(condition='合成流程中执行前确认待处理范围',need_basis='observed_context',
                assessment='met',support_refs=[ref],explanation='仅验证字段及引用合同，不代表真实员工已完成控制'))
        if code=='P22':
            value['material_need']=dict(basis='no_existing_content_needed' if state=='not_applicable' else 'task_specific_content',
                explanation='合成任务的资料需要与本人材料行为分开，仅验证合同',refs=[ref])
        return value

    def observation_cursor(self,review):
        return next(index for index,target in enumerate(candidate_review.inputs(review)[3]) if target['kind']=='observation')

    def test_claim_review_exposes_goal_part_binding_and_e13_hides_initial_support_labels(self):
        from . import candidate_task_claims as claims
        review=self.make_review();saved=protocol.load(self.directory/'task-agent-staged.json');task=saved['analysis']['tasks'][0]
        ref=task['process'][1]['refs'][0]
        claim=dict(id='fixture',label='合成文字',artifact_refs=[ref],limitations=[],
            content_kind='assertion',classification_reason='合成原句包含待核主张',parts=[dict(id='text',assertion='已经部署',
            artifact_refs=[ref],kind='artifact',goal_relation='necessary',goal_reason='合成数据合同',goal_refs=task['goal_refs'],relation='direct',
            source_refs=[ref],scope_status='matched',scope_refs=[ref],explanation='不是实际部署证明',
            support_check=dict(alternative_status='excluded',scenario='仅核文字存在，不推出实际部署',refs=[ref],
                               source_property_quote='已经部署',property_relation='same_property'))])
        stored=dict(claim,input_sha256=digest(claim),judgment_context_id=digest(str(self.directory.resolve())))
        rows={'fixture':stored};coverage=[dict(goal='合成外部结果要求',goal_refs=task['goal_refs'],required_kind='external',
            part_refs=[dict(claim_id='fixture',part_id='text')],reason='文字不能单独证明外部结果')]
        finish=dict(task_id='t1',coverage=coverage,limitations=[])
        value={'t1':dict(task_sha256=digest(task),claims=rows,completion=dict(version=claims.VERSION,review_scope='scoring_relevant_goals',source_scope_sha256=claims.frozen_source_scope(self.directory,task)['sha256'],claims_sha256=digest(rows),
            summary=claims.aggregate([stored],coverage),coverage=coverage,limitations=[],input_sha256=digest(finish),judgment_context_id=digest(str(self.directory.resolve()))))}
        save(self.directory/claims.FILE,value);saved['claim_support']=value;save(self.directory/'task-agent-staged.json',saved)
        for name in ('submitted.json','report.json'):
            body=protocol.load(self.directory/name);body['claim_support']=value
            if name=='report.json':body.pop('sha256');body['sha256']=digest(body)
            save(self.directory/name,body)
        binding=protocol.load(review/'candidate-review-input.json');binding['report_sha256']=protocol.load(self.directory/'report.json')['sha256']
        binding['candidate_sha256']=digest(protocol.load(self.directory/'submitted.json'));save(review/'candidate-review-input.json',binding)
        targets=candidate_review.inputs(review)[3]
        cursor=next(i for i,t in enumerate(targets) if t['kind']=='claim')
        material=candidate_review.dispatch(review,'page',dict(cursor=cursor))['targets'][0]['material']
        self.assertEqual(material['goal_coverage'],coverage)
        cursor=next(i for i,t in enumerate(targets) if t['kind']=='observation' and t['value']['facet_code']=='E13')
        page=candidate_review.dispatch(review,'page',dict(cursor=cursor))
        materials=candidate_review.expand_materials(page)
        material=next(row['material'] for row in materials if row['material']['facet_code']=='E13')
        self.assertEqual(material['required_outputs'],[{k:coverage[0][k] for k in ('goal','goal_refs','required_kind')}])
        self.assertNotIn('summary',material);self.assertNotIn('level',material);self.assertNotIn('claim_support',material)
        catalogue=page['claim_reference_catalogues']['t1']
        locations=[(item['fact_id'],item['ref_index']) for entry in catalogue['records'] for item in entry['fact_ref_locations']]
        self.assertEqual(sorted(locations),sorted((fact['id'],index) for fact in task['process'] for index in range(len(fact['refs']))))
        self.assertNotIn('summary',catalogue);self.assertNotIn('level',catalogue);self.assertNotIn('claim_support',catalogue)
        self.assertLessEqual(len(json.dumps(page,ensure_ascii=False).encode()),24000)

        # 故意错误的上下文分类也必须成为独立复核目标，不能在导出时省掉。
        context=dict(id='context',label='程序上下文分类夹具',artifact_refs=[ref],limitations=[],parts=[],
                     content_kind='context',classification_reason='未经语义认可的程序分类')
        rows['context']=dict(context,input_sha256=digest(context),judgment_context_id=digest(str(self.directory.resolve())))
        value['t1']['completion']['claims_sha256']=digest(rows)
        save(self.directory/claims.FILE,value);saved['claim_support']=value;save(self.directory/'task-agent-staged.json',saved)
        for name in ('submitted.json','report.json'):
            body=protocol.load(self.directory/name);body['claim_support']=value
            if name=='report.json':body.pop('sha256');body['sha256']=digest(body)
            save(self.directory/name,body)
        binding['report_sha256']=protocol.load(self.directory/'report.json')['sha256']
        binding['candidate_sha256']=digest(protocol.load(self.directory/'submitted.json'));save(review/'candidate-review-input.json',binding)
        targets=candidate_review.inputs(review)[3]
        cursor=next(i for i,t in enumerate(targets) if t['id']=='claim:t1:context')
        page=candidate_review.dispatch(review,'page',dict(cursor=cursor))
        material=candidate_review.expand_materials(page)[0]['material']
        self.assertEqual(material['claim']['artifact_refs'],[ref])
        self.assertEqual(material['goal_coverage'],[])
        self.assertIn('实质断言遗漏',material['review_question'])
        self.assertEqual(material['task_goal'],task['goal'])

    def test_review_is_new_session_and_grade_is_hidden(self):
        review=self.make_review()
        self.assertFalse((review/'task-agent-staged.json').exists())
        self.assertFalse((review/'exposures').exists())
        page=candidate_review.dispatch(review,'page',dict(cursor=self.observation_cursor(review)))
        for target in page['targets']:
            self.assertEqual(target['kind'],'observation')
            self.assertNotIn('level',target['material'])
            self.assertNotIn('reason',target['material'])

    def test_next_review_page_delivers_real_page_and_never_changes_saved_findings(self):
        review=self.make_review()
        first=candidate_review.dispatch(review,'next_page',{})
        self.assertTrue(first['targets'])
        self.assertEqual(first,candidate_review.dispatch(review,'page',dict(cursor=0)))
        self.complete_review(review,finish=False)
        path=review/'candidate-review-staged.json';before=path.read_bytes()
        final=candidate_review.dispatch(review,'next_page',{})
        self.assertEqual(final['targets'],[])
        self.assertIsNone(final['next_cursor'])
        self.assertEqual(path.read_bytes(),before)

    def test_review_submission_focus_keeps_all_targets_and_hides_initial_grades(self):
        review=self.make_review()
        ids=[target['id'] for target in candidate_review.inputs(review)[3]]
        focus=candidate_review.submission_focus(review)
        self.assertEqual(set(focus),{'target_id','target_ids','total_targets','saved_findings','remaining_targets','stage','criterion_codes','claim_check_pending'})
        self.assertEqual(focus,dict(target_id=ids[0],target_ids=[ids[0]],total_targets=len(ids),saved_findings=0,remaining_targets=len(ids),
                                   stage=dict(name='review_context',kind='group',task_id=None,item_code=None),criterion_codes=[],claim_check_pending=False))
        self.complete_review(review,finish=False)
        self.assertEqual(candidate_review.submission_focus(review),dict(
            target_id=None,target_ids=[],total_targets=len(ids),saved_findings=len(ids),remaining_targets=0,stage=dict(name='review_finish'),criterion_codes=[],claim_check_pending=False))
        self.assertEqual([target['id'] for target in candidate_review.inputs(review)[3]],ids)

    def test_review_batches_only_same_task_dimension_and_keeps_e13_as_own_check(self):
        review=self.make_review();binding=list(candidate_review.inputs(review))
        observations=[row for row in binding[3] if row['kind']=='observation']
        for code,expected in [('P1',['P11','P22']),('E1',['E11','E12'])]:
            chosen=[row for row in observations if row['value']['facet_code'][0]==code[0]]
            binding[3]=chosen
            with patch('tools.zhiyongli.rebuild.candidate_review.inputs',return_value=tuple(binding)):
                focus=candidate_review.submission_focus(review)
            self.assertEqual(focus['target_ids'],['observation:'+facet[:2]+':t1:'+facet for facet in expected])
            self.assertEqual(focus['remaining_targets'],len(chosen))
        e13=next(row for row in observations if row['value']['facet_code']=='E13')
        binding[3]=[e13]
        with patch('tools.zhiyongli.rebuild.candidate_review.inputs',return_value=tuple(binding)):
            self.assertEqual(candidate_review.submission_focus(review)['target_ids'],[e13['id']])
        first=copy.deepcopy(observations[0]);other=copy.deepcopy(first)
        other['id']='observation:P1:t2:P12';other['value'].update(task_id='t2',facet_code='P12')
        binding[3]=[first,other]
        with patch('tools.zhiyongli.rebuild.candidate_review.inputs',return_value=tuple(binding)):
            self.assertEqual(candidate_review.submission_focus(review)['target_ids'],[first['id']])

    def test_review_selected_criteria_keep_all_judgments_and_reject_batch_atomically(self):
        review=self.make_review();page=candidate_review.dispatch(review,'page',dict(cursor=self.observation_cursor(review)))
        self.expose(review,page)
        targets=[row for row in candidate_review.expand_materials(page) if row['material']['facet_code'][0]=='P']
        ref=dict(event_id=page['records'][0]['event_id'],span_id=page['records'][0]['spans'][0]['span_id'])
        findings=[dict(target_id=row['target_id'],verdict='supported',
                       decision=self.decision(row['material']['facet_code'],ref),reason='合成风险判据独立保存',refs=[ref]) for row in targets]
        self.assertEqual(len(findings),2)
        wrong=copy.deepcopy(findings);wrong[-1]['refs']=[]
        with self.assertRaisesRegex(ValueError,'须引用'):
            candidate_review.dispatch(review,'findings',dict(findings=wrong))
        self.assertFalse((review/'candidate-review-staged.json').exists())
        candidate_review.dispatch(review,'findings',dict(findings=findings))
        stored=protocol.load(review/'candidate-review-staged.json')
        self.assertEqual(set(stored),{row['target_id'] for row in findings})
        for row in findings:self.assertEqual(stored[row['target_id']]['input_sha256'],digest(row))
        before=(review/'candidate-review-staged.json').read_bytes()
        with self.assertRaisesRegex(ValueError,'重复'):
            candidate_review.dispatch(review,'findings',dict(findings=[findings[0],findings[0]]))
        self.assertEqual((review/'candidate-review-staged.json').read_bytes(),before)

    def test_review_requires_execution_hit_and_terminal_windows(self):
        review=self.make_review()
        name=protocol.load(self.directory/'candidate-selection.json')['execution_checks'][0]['execution_search_receipt']
        proof=protocol.load(self.directory/'reads'/name)
        hit=self.evidence.read('r1',0,3);tail=self.evidence.read('r1',3,100)
        proof['result']['records']=[hit,dict(tail,execution_tail=True)]
        proof['result_sha256']=digest(proof['result'])
        save(self.directory/'reads'/name,proof);self.expose(self.directory,proof['result'])
        targets=candidate_review.inputs(review)[3]
        execution=next(row for row in targets if row['id']=='execution:t1')
        self.assertEqual(execution['value']['search_windows'],[
            {key:row[key] for key in ('event_id','start','end')} for row in (hit,tail)])

    def test_review_limits_complex_judgments_without_dropping_any_target(self):
        review=self.make_review();cursor=self.observation_cursor(review);seen=[]
        expected={row['id'] for row in candidate_review.inputs(review)[3] if row['kind']=='observation'}
        while cursor is not None:
            page=candidate_review.dispatch(review,'page',dict(cursor=cursor));self.expose(review,page)
            rows=[row for row in page['targets'] if row['kind']=='observation']
            self.assertLessEqual(len(rows),6)
            self.assertLessEqual(len({row['material']['task_id'] for row in rows}),1)
            self.assertLessEqual(len({row['material']['facet_code'][0] for row in rows}),1)
            self.assertLessEqual(len(json.dumps(page,ensure_ascii=False).encode()),24000)
            seen.extend(row['target_id'] for row in rows);cursor=page['next_cursor']
        self.assertEqual(set(seen),expected)
        self.assertEqual(len(seen),len(expected))

    def test_challenge_pages_use_encoded_size_and_keep_all_original_spans(self):
        from . import candidate_wire
        review=self.make_review()
        # 合成多行材料：原字典超过单页，无损编码后仍能一次交付两条完整来源。
        records=[dict(event_id=alias,start=0,end=1200,spans=[
            dict(span_id='L'+str(index+1),start=index*6,end=(index+1)*6,text='原文完整保留')
            for index in range(200)]) for alias in ('r1','r2')]
        raw=dict(records=records,next_cursor=None)
        self.assertGreater(len(json.dumps(raw,ensure_ascii=False).encode()),22000)
        self.assertLess(len(json.dumps(candidate_wire.encode(raw),ensure_ascii=False).encode()),22000)
        targets=[dict(id='challenge:1',kind='challenge',value=dict(event_ids=['r1','r2']))]
        with patch.object(candidate_review,'inputs',return_value=(None,None,None,targets)),patch.object(
                protocol,'edge_records',side_effect=lambda evidence,alias,maximum:[records[int(alias[1:])-1]]):
            result=candidate_review.dispatch(review,'challenge',dict(target_id='challenge:1',cursor=0))
        self.assertIsNone(result['next_cursor'])
        self.assertEqual(candidate_wire.decode(result)['records'],records)
        self.assertLessEqual(len(json.dumps(result,ensure_ascii=False).encode()),24000)

    def test_review_fact_shorthand_requires_its_own_actual_source_delivery(self):
        review=self.make_review();page=candidate_review.dispatch(review,'page',dict(cursor=self.observation_cursor(review)))
        target=candidate_review.expand_materials(page)[0]
        fact=target['material']['facts'][0]
        decision=self.decision(target['material']['facet_code'],self.ref())
        decision['scope_refs']=[fact['id']];decision['behavior_refs']=[fact['id']]
        decision['requirements'][0].update(condition='@core',support_refs=[fact['id']])
        finding=dict(target_id=target['target_id'],verdict='supported',decision=decision,
                     reason='事实编号只压缩引用，仍须复核会话实际收到原文',refs=[self.ref()])
        with self.assertRaisesRegex(ValueError,'尚未实际交付'):
            candidate_review.dispatch(review,'findings',dict(findings=[finding]))
        self.expose(review,page)
        candidate_review.dispatch(review,'findings',dict(findings=[finding]))
        stored=protocol.load(review/'candidate-review-staged.json')[target['target_id']]
        self.assertEqual(stored['decision']['scope_refs'],fact['refs'])
        self.assertEqual(stored['independent_level'],3)

    def test_review_receives_condition_sources_without_initial_decision(self):
        review=self.make_review()
        inputs=candidate_review.inputs(review)
        target=next(row for row in inputs[3] if row['id']=='observation:P1:t1:P11')
        decision=self.decision('P11',self.ref())
        decision['requirements'][0]['support_refs'].append(self.ref(event=1,quote='已经部署'))
        decision['requirements'][0]['explanation']='INITIAL_REASON_MUST_STAY_HIDDEN'
        target['value']['decision']=decision
        cursor=inputs[3].index(target)
        with patch('tools.zhiyongli.rebuild.candidate_review.inputs',return_value=inputs):
            page=candidate_review.dispatch(review,'page',dict(cursor=cursor))
        self.assertIn('已经部署',json.dumps(page,ensure_ascii=False))
        self.assertNotIn('INITIAL_REASON_MUST_STAY_HIDDEN',json.dumps(page))
        self.assertNotIn('decision',page['targets'][0]['material'])

    def test_workflow_review_receives_linked_execution_facts(self):
        review=self.make_review();inputs=candidate_review.inputs(review)
        cursor=next(index for index,target in enumerate(inputs[3]) if target['id']=='observation:E2:t1:E23')
        page=candidate_review.dispatch(review,'page',dict(cursor=cursor))
        facts=candidate_review.expand_materials(page)[0]['material']['facts']
        self.assertIn('t1:p2',{fact['id'] for fact in facts})
        self.assertIn('已经部署',json.dumps(page,ensure_ascii=False))

    def test_shared_review_material_preserves_fields_and_rejects_missing_values(self):
        review=self.make_review();cursor=self.observation_cursor(review)
        page=candidate_review.dispatch(review,'page',dict(cursor=cursor))
        self.assertTrue(page['material_shared'])
        expanded=candidate_review.expand_materials(page)
        for target in expanded:
            self.assertIn('facts',target['material'])
            self.assertIn('stage_policy',target['material'])
            self.assertNotIn('level',target['material'])
        raw=dict(page,targets=expanded,material_shared={})
        self.assertLess(len(json.dumps(page)),len(json.dumps(raw)))
        page['material_shared']={}
        with self.assertRaisesRegex(ValueError,'材料引用'):
            candidate_review.expand_materials(page)

    def test_review_source_pages_remain_bounded_and_continue_without_loss(self):
        review=self.make_review();inputs=list(candidate_review.inputs(review))
        # 同一合成来源构造九个简短检查目标，只验证分页，不冒称真实抽查。
        template=next(row for row in inputs[3] if row['kind']=='group')
        inputs[3]=[dict(copy.deepcopy(template),id='synthetic-group-'+str(i)) for i in range(9)]
        with patch('tools.zhiyongli.rebuild.candidate_review.inputs',return_value=tuple(inputs)):
            page=candidate_review.dispatch(review,'page',dict(cursor=0))
            following=candidate_review.dispatch(review,'page',dict(cursor=page['next_cursor']))
        self.assertEqual(len(page['targets']),6)
        self.assertEqual(len(following['targets']),3)
        self.assertIsNone(following['next_cursor'])
        self.assertEqual(len({row['target_id'] for row in page['targets']+following['targets']}),9)
        self.assertLessEqual(len(json.dumps(page,ensure_ascii=False).encode()),24000)

    def test_review_pages_do_not_mix_source_and_challenge_targets(self):
        review=self.make_review();inputs=list(candidate_review.inputs(review))
        group=next(row for row in inputs[3] if row['kind']=='group')
        challenge=next(row for row in inputs[3] if row['kind']=='challenge')
        inputs[3]=[group,challenge]
        with patch('tools.zhiyongli.rebuild.candidate_review.inputs',return_value=tuple(inputs)):
            first=candidate_review.dispatch(review,'page',dict(cursor=0))
            following=candidate_review.dispatch(review,'page',dict(cursor=first['next_cursor']))
        self.assertEqual([row['kind'] for row in first['targets']],['group'])
        self.assertEqual([row['kind'] for row in following['targets']],['challenge'])

    def test_review_task_inventory_supports_boundary_check_without_grades(self):
        review=self.make_review();targets=candidate_review.inputs(review)[3]
        cursor=next(index for index,row in enumerate(targets) if row['kind']=='task')
        page=candidate_review.dispatch(review,'page',dict(cursor=cursor))
        material=candidate_review.expand_materials(page)[0]['material']
        self.assertEqual(material['task_inventory'][0]['id'],'t1')
        self.assertIn('反馈纠错',material['review_question'])
        self.assertEqual(set(material['task_inventory'][0]),{'id','title','goal','goal_refs','stages'})

    def test_context_restore_resends_sources_and_page_retry_is_stable(self):
        import shutil
        review=self.make_review();cursor=self.observation_cursor(review)
        first=candidate_review.dispatch(review,'page',dict(cursor=cursor));self.expose(review,first)
        self.assertEqual(candidate_review.dispatch(review,'page',dict(cursor=cursor)),first)
        reader=Evidence(review)
        try:self.assertTrue(candidate_review.exposed_context_windows(review,reader))
        finally:reader.close()
        restored=self.root/'restored-review';shutil.copytree(review,restored)
        reader=Evidence(restored)
        try:self.assertFalse(candidate_review.exposed_context_windows(restored,reader))
        finally:reader.close()
        fresh=candidate_review.dispatch(restored,'page',dict(cursor=cursor))
        self.assertTrue(fresh['records'])
        self.assertNotEqual(fresh['delivery_context'],first['delivery_context'])
        reader=Evidence(restored)
        try:self.assertFalse(candidate_review.exposed_context_windows(restored,reader))
        finally:reader.close()
        self.expose(restored,fresh)
        reader=Evidence(restored)
        try:self.assertTrue(candidate_review.exposed_context_windows(restored,reader))
        finally:reader.close()

    def test_changed_read_response_does_not_erase_a_previously_delivered_citation(self):
        record=self.evidence.read('r1',0,100)
        first=protocol.record_read(self.directory,self.evidence,'retry_probe',{},dict(records=[record]))
        self.expose(self.directory,first)
        path=self.directory/'reads'/('candidate-retry_probe-'+digest({})+'.json');original=path.read_bytes()
        protocol.record_read(self.directory,self.evidence,'retry_probe',{},dict(records=[]))
        self.assertEqual(path.read_bytes(),original)
        self.evidence.cite(dict(event_id='r1',span_id=record['spans'][0]['span_id']))

    def test_target_material_cannot_replace_actual_paged_evidence_delivery(self):
        review=self.make_review();cursor=self.observation_cursor(review)
        page=candidate_review.dispatch(review,'page',dict(cursor=cursor))
        # 模拟大目标先交付说明、原文后续分页；真实原文仍来自冻结测试来源。
        page['records']=[]
        proof_path=next((review/'reads').glob('candidate-task_context-*.json'))
        proof=protocol.load(proof_path);proof.update(result=page,result_sha256=digest(page));save(proof_path,proof)
        self.expose(review,page)
        target=page['targets'][0]
        finding=dict(target_id=target['target_id'],verdict='supported',
            decision=self.decision(target['material']['facet_code'],self.ref()),reason='合成分页交付验证',refs=[self.ref()])
        with self.assertRaisesRegex(ValueError,'必要原文'):
            candidate_review.dispatch(review,'findings',dict(findings=[finding]))
        source=candidate_review.dispatch(review,'target_evidence',dict(target_id=target['target_id'],cursor=0))
        self.assertIsNone(source['next_cursor'])
        with self.assertRaisesRegex(ValueError,'必要原文'):
            candidate_review.dispatch(review,'findings',dict(findings=[finding]))
        self.expose(review,source)
        candidate_review.dispatch(review,'findings',dict(findings=[finding]))
        (review/'exposures'/('test-'+digest(source)+'.json')).unlink()
        with self.assertRaisesRegex(ValueError,'必要原文'):
            candidate_review.dispatch(review,'findings',dict(findings=[finding]))

    def test_review_disagreement_cannot_be_accepted_or_auto_overwritten(self):
        review=self.make_review();page=candidate_review.dispatch(review,'page',dict(cursor=self.observation_cursor(review)));self.expose(review,page)
        target=page['targets'][0];record=page['records'][0]
        finding=dict(target_id=target['target_id'],verdict='supported',decision=self.decision(target['material']['facet_code'],dict(event_id=record['event_id'],span_id=record['spans'][0]['span_id']),level=2),
                     reason='合成反例：不同等级不能自动视为一致',refs=[dict(event_id=record['event_id'],span_id=record['spans'][0]['span_id'])])
        result=candidate_review.dispatch(review,'findings',dict(findings=[finding]))
        self.assertNotIn('disagreed',str(result))
        stored=json.loads((review/'candidate-review-staged.json').read_text())
        self.assertEqual(stored[finding['target_id']]['comparison_status'],'disagreed')
        finding['decision']['requirements'][0]['assessment']='met'
        with self.assertRaisesRegex(ValueError,'已经保存'):
            candidate_review.dispatch(review,'findings',dict(findings=[finding]))
        with self.assertRaisesRegex(ValueError,'尚未全部'):
            candidate_review.dispatch(review,'finish',dict(limitations=[]))

    def complete_review(self,review,*,finish=True):
        targets={target['id']:target for target in candidate_review.inputs(review)[3]}
        page=candidate_review.dispatch(review,'page',dict(cursor=0))
        while True:
            self.expose(review,page);findings=[]
            for row in page['targets']:
                target=targets[row['target_id']]
                alias=target['value']['event_ids'][0] if target['kind']=='challenge' else 'r1'
                reader=Evidence(review)
                try:record=next(record for record in reader._citation_records(alias) if record.get('spans'))
                finally:reader.close()
                observation=target['kind']=='observation'
                findings.append(dict(target_id=target['id'],verdict='supported',
                    decision=self.decision(target['value']['facet_code'],dict(event_id=alias,span_id=record['spans'][0]['span_id']),state=target['value']['state'],level=target['value']['level']) if observation else None,
                    reason='合成提交仅验证完整性及隔离状态，不证明模型判断正确',
                    refs=[dict(event_id=alias,span_id=record['spans'][0]['span_id'])]))
            result=candidate_review.dispatch(review,'save_page',dict(findings=findings,next_cursor=page['next_cursor']))
            if page['next_cursor'] is None:break
            page=result
        if finish:return candidate_review.dispatch(review,'finish',dict(limitations=['合成合同测试，无真实模型准确率结论']))

    def test_review_can_finish_after_context_rotation_using_original_judgment_exposures(self):
        import shutil
        review=self.make_review();self.complete_review(review,finish=False)
        restored=self.root/'restored-finish';shutil.copytree(review,restored)
        result=candidate_review.dispatch(restored,'finish',dict(limitations=['只验证合法旧判断的阅读证明，不是新会话重复阅读']))
        self.assertEqual(result['state'],'sampled_separate_session_model_agreement')
        self.assertFalse(result['production_import_allowed'])

    def test_review_finish_rejects_unproven_original_judgment_context(self):
        import shutil
        review=self.make_review();self.complete_review(review,finish=False)
        restored=self.root/'restored-invalid-finish';shutil.copytree(review,restored)
        staged=protocol.load(restored/'candidate-review-staged.json')
        first=next(iter(staged));staged[first]['judgment_context_id']='0'*64
        save(restored/'candidate-review-staged.json',staged)
        with self.assertRaisesRegex(ValueError,'交付证明|判断会话'):
            candidate_review.dispatch(restored,'finish',dict(limitations=[]))
        self.assertFalse((restored/'submitted.json').exists())

    def test_separate_session_agreement_is_never_production_approval(self):
        review=self.make_review();result=self.complete_review(review)
        self.assertEqual(result['state'],'sampled_separate_session_model_agreement')
        self.assertFalse(result['production_import_allowed'])
        with self.assertRaisesRegex(ValueError,'隔离候选'):formal(review)

    def test_agreement_cannot_clear_unresolved_navigation(self):
        review=self.make_review(unresolved=True);result=self.complete_review(review)
        self.assertEqual(result['state'],'needs_review')
        self.assertIn('unresolved_navigation:g1',protocol.load(review/'submitted.json')['conflicts'])

    def test_agreement_cannot_clear_an_uncertain_execution_relationship(self):
        review=self.make_review(execution_uncertain=True);result=self.complete_review(review)
        self.assertEqual(result['state'],'needs_review')
        self.assertIn('unresolved_execution:t1',protocol.load(review/'submitted.json')['conflicts'])

    def test_review_parent_tampering_is_detected(self):
        review=self.make_review()
        report=json.loads((self.directory/'report.json').read_text());report['summary']='已改变'
        save(self.directory/'report.json',report)
        with self.assertRaisesRegex(ValueError,'原候选'):
            candidate_review.dispatch(review,'page',dict(cursor=0))

    def test_batch_and_review_page_receipts_do_not_overwrite_each_other(self):
        review=self.make_review()
        first=candidate_review.dispatch(review,'page',dict(cursor=0));self.expose(review,first)
        batch=candidate_review.dispatch(review,'batch',dict(cursor=0));self.expose(review,batch)
        proofs=[json.loads(file.read_text())['result'] for file in (review/'reads').glob('candidate-task_context-*.json')]
        self.assertTrue(any('targets' in proof for proof in proofs))
        self.assertTrue(any('groups' in proof for proof in proofs))

    def test_navigation_empty_content_does_not_invent_a_text_span(self):
        piece=dict(event_id='r1',start=0,end=0,next_start=None,unread_middle=False,spans=[])
        with patch('tools.zhiyongli.rebuild.candidate_protocol.edge_records',return_value=[piece]):
            result=protocol.navigation_records(self.evidence,'r1','g1')
        self.assertEqual(result[0]['spans'],[])

    def test_navigation_preserves_whitespace_omitted_by_line_views(self):
        import hashlib,zlib
        from types import SimpleNamespace
        body='目标\n\n  约束';raw=body.encode();sha=hashlib.sha256(raw).hexdigest()
        class Cursor:
            def fetchone(self):return (zlib.compress(raw),)
        class Database:
            def execute(self,*args):return Cursor()
        evidence=SimpleNamespace(db=Database(),_row=lambda alias:dict(body_sha256=sha))
        piece=dict(event_id='r1',start=0,end=len(body),next_start=None,unread_middle=False,
                   spans=[dict(span_id='L1',start=0,end=3,text='目标\n'),dict(span_id='L3',start=4,end=len(body),text='  约束')])
        with patch('tools.zhiyongli.rebuild.candidate_protocol.edge_records',return_value=[piece]):
            result=protocol.navigation_records(evidence,'r1','g1')
        self.assertEqual(result[0]['spans'][0]['text'],body)
        self.assertEqual((result[0]['start'],result[0]['end']),(0,len(body)))

    def test_all_candidate_read_records_disclose_unread_middle_flag(self):
        result=protocol.dispatch(self.directory,'batch',dict(cursor=0))
        self.assertTrue(result['records'])
        self.assertTrue(all('unread_middle' in record for record in result['records']))
        self.assertTrue(all(record['source_group_id']=='g1' for record in result['records']))
        self.expose(self.directory,result)
        with self.assertRaisesRegex(ValueError,'当前批次'):
            protocol.dispatch(self.directory,'batch',dict(cursor=1))

    def test_compact_navigation_preserves_every_source_header_value(self):
        page=protocol.dispatch(self.directory,'batch',dict(cursor=0))
        for group in page['groups']:
            source=self.evidence._header(self.evidence._row(group['record_ids'][0]))
            expanded={**page['source_header_defaults'],**group['source_header']}
            for key in ('protocol_role','kind','requires_input_attribution','chars','truncated','restricted'):
                self.assertEqual(expanded[key],source[key])
            self.assertEqual(expanded['context_only'],source.get('context_only',False))
            self.assertEqual(expanded['source_issue_count'],len(source['source_issues']))

    def test_candidate_catalog_cannot_replace_a_navigation_read_receipt(self):
        page=protocol.dispatch(self.directory,'batch',dict(cursor=0));self.expose(self.directory,page)
        receipt=self.directory/'reads'/('candidate-task_context-'+digest(dict(cursor=0))+'.json')
        original=receipt.read_bytes()
        candidate_agent.dispatch(self.directory,'candidates',dict(cursor=0))
        self.assertEqual(receipt.read_bytes(),original)

    def test_candidate_overview_discloses_the_same_stage_gate_as_scoring(self):
        result=candidate_agent.dispatch(self.directory,'overview',{})
        stages=result['rubric']['eligible_person_stages']
        self.assertEqual(set(stages),set(ITEM_CODES))
        self.assertNotIn('provided_material',stages['E1'])

    def test_fact_readers_disclose_usage_without_changing_facts_or_granting_scores(self):
        self.group();candidate_agent.dispatch(self.directory,'task',self.task())
        saved_path=self.directory/'task-agent-staged.json';before=saved_path.read_bytes()
        from .quality_agent import eligible_primary_fact_ids
        saved=protocol.load(saved_path);task=saved['analysis']['tasks'][0]
        facts={row['id']:row for row in task['process']}
        for operation,args in [('saved_task',dict(task_id='t1',cursor=0)),
                               ('saved_tasks',dict(task_ids=['t1'],cursor=0,expected_batch_sha256=None))]:
            result=candidate_agent.dispatch(self.directory,operation,args)
            groups=result['tasks'] if operation=='saved_tasks' else [result]
            for group in groups:
                usage=group['fact_usage_catalogue']['scored_primary_items']
                self.assertEqual(set(usage),{fact['id'] for fact in group['facts']})
                for key,items in usage.items():
                    self.assertEqual(items,[code for code in ITEM_CODES if key in eligible_primary_fact_ids(facts,code)])
            self.assertEqual(saved_path.read_bytes(),before)

    def test_source_page_rejects_skip_and_allows_identical_retry(self):
        page=protocol.dispatch(self.directory,'batch',dict(cursor=0));self.expose(self.directory,page)
        record=page['records'][0]
        self.reference=dict(event_id=record['event_id'],span_id=record['spans'][0]['span_id'])
        args=dict(items=[self.disposition()],next_cursor=page['next_cursor'])
        with self.assertRaisesRegex(ValueError,'next_cursor'):
            protocol.dispatch(self.directory,'save_batch',dict(args,next_cursor=900))
        first=protocol.dispatch(self.directory,'save_batch',args)
        self.assertEqual(first,protocol.dispatch(self.directory,'save_batch',args))
        changed=copy.deepcopy(args);changed['items'][0]['reason']='试图借重试改写'
        with self.assertRaisesRegex(ValueError,'不能改写'):
            protocol.dispatch(self.directory,'save_batch',changed)

    def test_frozen_sampling_excludes_used_feedback_and_is_reproducible(self):
        inventory=dict(manifest_sha256='fixture',feedback_frame=[dict(request_key=str(i),event_ids=['r'+str(i)]) for i in range(1,21)])
        analysis=dict(tasks=[dict(process=[dict(refs=[dict(event_id='original')])])])
        first=candidate_inventory.challenges(inventory,analysis,alias_for_event={'original':'r1'})
        self.assertEqual(first,candidate_inventory.challenges(inventory,analysis,alias_for_event={'original':'r1'}))
        self.assertEqual(first['frame_size'],19)
        self.assertEqual(len(first['samples']),8)
        self.assertNotIn('r1',[alias for row in first['samples'] for alias in row['event_ids']])

    def test_challenges_cover_unselected_inputs_as_well_as_feedback(self):
        inventory=dict(manifest_sha256='fixture',
            feedback_frame=[dict(request_key=str(i),event_ids=['f'+str(i)]) for i in range(30)],
            groups={'g'+str(i):dict(canonical='u'+str(i),occurrence_ids=['u'+str(i)]) for i in range(10)})
        analysis=dict(tasks=[dict(process=[dict(refs=[dict(event_id='u0')])])])
        result=candidate_inventory.challenges(inventory,analysis)
        self.assertEqual(result,candidate_inventory.challenges(inventory,analysis))
        self.assertEqual(result['input_frame_size'],9)
        self.assertEqual(sum(row['source_kind']=='input' for row in result['samples']),4)
        self.assertEqual(sum(row['source_kind']=='feedback' for row in result['samples']),4)
        self.assertNotIn('u0',[alias for row in result['samples'] for alias in row['event_ids']])

    def test_unselected_task_leads_require_explicit_reasons(self):
        self.freeze()
        chosen=protocol.load(self.directory/'candidate-selection.json');(self.directory/'candidate-selection.json').unlink()
        chosen={key:chosen[key] for key in ('tasks','counter_checks','unselected_candidates','execution_checks')}
        dispositions=protocol.state(self.directory);dispositions['g1']['task_id']='candidate2'
        save(self.directory/'source-dispositions.json',dispositions)
        listed=candidate_agent.dispatch(self.directory,'candidates',dict(cursor=0))
        self.assertEqual(listed['candidates'][0]['candidate_id'],'candidate2')
        self.assertFalse(listed['candidates'][0]['has_saved_task'])
        self.assertIsNone(listed['next_cursor'])
        from .candidate_item_selection import source_links_enabled
        if source_links_enabled(protocol.VERSION):
            chosen['tasks'][0].update(selected=False,source_candidate_ids=[])
            chosen['execution_checks']=[]
            for check in chosen['counter_checks']:check['task_ids']=[]
        with self.assertRaisesRegex(ValueError,'逐一记录未选原因'):
            protocol.dispatch(self.directory,'selection',chosen)
        chosen['unselected_candidates']=[dict(candidate_ids=['candidate2'],reason='合成重复方法线索，仅验证不静默遗漏合同')]
        protocol.dispatch(self.directory,'selection',chosen)
        self.assertEqual(protocol.load(self.directory/'candidate-selection.json')['unselected_candidates'],chosen['unselected_candidates'])

    def test_selected_task_cannot_be_hidden_as_an_unselected_lead(self):
        self.freeze()
        chosen=protocol.load(self.directory/'candidate-selection.json');(self.directory/'candidate-selection.json').unlink()
        chosen={key:chosen[key] for key in ('tasks','counter_checks','unselected_candidates','execution_checks')}
        chosen['unselected_candidates']=[dict(candidate_ids=['t1'],reason='试图隐藏已取证事实')]
        with self.assertRaisesRegex(ValueError,'已有取证事实|同时关联'):
            protocol.dispatch(self.directory,'selection',chosen)

    def test_inventory_routes_every_source_and_does_not_claim_feedback_screened(self):
        inventory=protocol.source_inventory(self.evidence)
        self.assertEqual(sum(inventory['routing'].values()),len(self.ids))
        self.assertEqual(inventory['candidate_navigation_groups'],1)
        self.assertTrue(inventory['feedback_frame'])
        self.assertNotIn(self.ids[1],inventory['groups']['g1']['occurrence_ids'])
        self.assertIn('不等于',inventory['limitation'])

    def test_old_routing_contract_is_rejected_even_with_a_valid_digest(self):
        protocol.source_inventory(self.evidence)
        path=self.directory/'candidate-inventory.json';value=protocol.load(path)
        value['version']='zhiyongli-source-routing-20261206.3'
        value['sha256']=digest({key:row for key,row in value.items() if key!='sha256'})
        save(path,value)
        with self.assertRaisesRegex(ValueError,'路由'):
            protocol.source_inventory(self.evidence)

    def test_pending_rejected_claim_blocks_freezing_but_can_be_withdrawn(self):
        self.freeze()
        chosen=protocol.load(self.directory/'candidate-selection.json');(self.directory/'candidate-selection.json').unlink()
        pending={'t1':[dict(id='f99',error='synthetic rejected')]}
        save(self.directory/'pending-task-facts.json',pending)
        chosen={key:chosen[key] for key in ('tasks','counter_checks','unselected_candidates','execution_checks')}
        with self.assertRaisesRegex(ValueError,'退回事实'):
            protocol.dispatch(self.directory,'selection',chosen)
        candidate_agent.dispatch(self.directory,'withdraw_facts',dict(task_id='t1',reason='不存在的主张撤回，不改已核事实'))
        protocol.dispatch(self.directory,'selection',chosen)
        before=protocol.load(self.directory/'task-agent-staged.json')['analysis']
        save(self.directory/'pending-task-facts.json',pending)
        candidate_agent.dispatch(self.directory,'withdraw_facts',dict(task_id='t1',reason='冻结后仍可撤回未采用主张'))
        self.assertEqual(protocol.load(self.directory/'task-agent-staged.json')['analysis'],before)
        self.assertEqual(protocol.load(self.directory/'pending-task-facts.json'),{})

    def test_navigation_deduplication_does_not_limit_number_of_task_goals(self):
        self.freeze()
        chosen=protocol.load(self.directory/'candidate-selection.json');(self.directory/'candidate-selection.json').unlink()
        saved=protocol.load(self.directory/'task-agent-staged.json')
        # 一条输入可以包含两个目标；仅证明合同不按导航组数限制任务，语义仍须复核。
        task=copy.deepcopy(saved['analysis']['tasks'][0]);task['id']='t2';task['title']='同一输入内的另一待核目标'
        for fact in task['process']:fact['id']='t2:p1'
        saved['analysis']['tasks'].append(task);save(self.directory/'task-agent-staged.json',saved)
        chosen={key:chosen[key] for key in ('tasks','counter_checks','unselected_candidates','execution_checks')}
        child=copy.deepcopy(chosen['tasks'][0]);child['task_id']='t2';chosen['tasks'].append(child)
        check=copy.deepcopy(chosen['execution_checks'][0]);check['task_id']='t2';chosen['execution_checks'].append(check)
        if item_selection_enabled(protocol.VERSION):
            for check in chosen['counter_checks']:check['task_ids'].append('t2')
        protocol.dispatch(self.directory,'selection',chosen)
        bindings=protocol.load(self.directory/'candidate-selection.json')['source_occurrence_bindings']
        self.assertEqual(set(bindings),{'t1','t2'})

    def test_counter_search_can_be_reused_without_mechanical_duplicate_calls(self):
        self.freeze()
        chosen=protocol.load(self.directory/'candidate-selection.json');(self.directory/'candidate-selection.json').unlink()
        chosen={key:chosen[key] for key in ('tasks','counter_checks','unselected_candidates','execution_checks')}
        for check in chosen['counter_checks']:check['search_receipt']=chosen['counter_checks'][0]['search_receipt']
        protocol.dispatch(self.directory,'selection',chosen)

    def test_freezing_requires_a_real_exposed_execution_result_query(self):
        self.freeze()
        chosen=protocol.load(self.directory/'candidate-selection.json');(self.directory/'candidate-selection.json').unlink()
        chosen={key:chosen[key] for key in ('tasks','counter_checks','unselected_candidates','execution_checks')}
        original=chosen['execution_checks'];chosen['execution_checks']=[]
        from .candidate_execution_options import enabled
        if enabled(protocol.VERSION):
            protocol.dispatch(self.directory,'selection',chosen)
            self.assertEqual(protocol.load(self.directory/'candidate-selection.json')['execution_checks'],[])
            (self.directory/'candidate-selection.json').unlink()
        else:
            with self.assertRaisesRegex(ValueError,'每个已选任务'):
                protocol.dispatch(self.directory,'selection',chosen)
        chosen['execution_checks']=original
        path=self.directory/'reads'/original[0]['execution_search_receipt'];proof=protocol.load(path)
        self.assertEqual(proof['input']['args']['kinds'],['tool_result'])
        proof['input']['args']['kinds']=['text'];save(path,proof)
        with self.assertRaisesRegex(ValueError,'只检索工具回执'):
            protocol.dispatch(self.directory,'selection',chosen)

    def test_legacy_selected_task_cannot_omit_its_execution_query(self):
        self.freeze()
        chosen=protocol.load(self.directory/'candidate-selection.json');(self.directory/'candidate-selection.json').unlink()
        args={key:chosen[key]for key in ('tasks','counter_checks','unselected_candidates')}
        marker=protocol.load(self.directory/protocol.MARKER);marker['version']='zhiyongli-evidence-candidate-20261210.111'
        save(self.directory/protocol.MARKER,marker)
        with patch.object(protocol,'VERSION',marker['version']):
            with self.assertRaisesRegex(ValueError,'每个已选任务'):
                protocol.dispatch(self.directory,'selection',args)
        self.assertFalse((self.directory/'candidate-selection.json').exists())

    def test_challenge_requires_its_own_source_not_unrelated_task_input(self):
        review=self.make_review()
        targets=candidate_review.inputs(review)[3]
        cursor=next(index for index,target in enumerate(targets) if target['kind']=='challenge')
        page=candidate_review.dispatch(review,'page',dict(cursor=cursor));self.expose(review,page)
        evidence=Evidence(review)
        try:
            own=evidence.dispatch('read',dict(event_id='r1',start=0,max_chars=100),'own.json');self.expose(review,own)
        finally:evidence.close()
        finding=dict(target_id=targets[cursor]['id'],verdict='supported',decision=None,
                     reason='不能用无关的本人输入为未选反馈抽查背书',refs=[dict(event_id='r1',span_id=own['spans'][0]['span_id'])])
        with self.assertRaisesRegex(ValueError,'不属于本目标'):
            candidate_review.dispatch(review,'findings',dict(findings=[finding]))

    def test_new_frozen_counterexample_can_block_but_cannot_approve_a_target(self):
        review=self.make_review();targets=candidate_review.inputs(review)[3]
        cursor=next(index for index,target in enumerate(targets) if target['kind']=='challenge')
        page=candidate_review.dispatch(review,'page',dict(cursor=cursor));self.expose(review,page)
        value=candidate_review.dispatch(review,'read',dict(event_id='r1',start=0,max_chars=100))
        self.expose(review,value)
        finding=dict(target_id=targets[cursor]['id'],verdict='contradicted',decision=None,
                     reason='合成反例只阻断当前结论，不能借给当前任务加分',
                     refs=[dict(event_id='r1',span_id=value['spans'][0]['span_id'])])
        candidate_review.dispatch(review,'findings',dict(findings=[finding]))
        saved=protocol.load(review/'candidate-review-staged.json')[finding['target_id']]
        self.assertEqual(saved['verdict'],'contradicted')
        self.assertIsNone(saved['independent_level'])
        with self.assertRaisesRegex(ValueError,'尚未全部'):
            candidate_review.dispatch(review,'finish',dict(limitations=[]))

    def test_review_rejects_inventory_tampering(self):
        review=self.make_review()
        value=protocol.load(self.directory/'candidate-inventory.json');value['routing']['synthetic']=1
        save(self.directory/'candidate-inventory.json',value)
        with self.assertRaisesRegex(ValueError,'路由'):
            candidate_review.dispatch(review,'page',dict(cursor=0))

    def test_empty_source_completes_without_model_or_formal_report(self):
        from .evidence import freeze_period
        frozen=self.root/'empty'
        freeze_period(self.root/'timeline.sqlite',self.root/'source.sqlite',frozen,'fixture',
                      '2026-11-23T00:00:00+08:00','2026-11-30T00:00:00+08:00',[179,230])
        output=self.root/'empty-run'
        with patch('tools.zhiyongli.rebuild.candidate_run.launch',side_effect=AssertionError('空来源不能调用模型')):
            result=run(frozen,output,self.root,self.root/'unused-config.json')
        self.assertEqual(result['cumulative_requests'],0)
        self.assertEqual(result['state'],'source_empty')
        report=json.loads((output/'assessment/report.json').read_text())
        self.assertIsNone(report['calculation']['score'])
        self.assertFalse(list(output.rglob('formal-report.json')))

    def freeze_recovery_fixture(self):
        # 模拟已启动的合成候选；走真实快照摘要和恢复逻辑，不请求模型。
        root=self.directory/'implementation/tools/zhiyongli'
        files={}
        for directory,name in [('rebuild','pi_probe.mjs'),('plan','runtime.py')]:
            target=root/directory/name
            target.parent.mkdir(parents=True,exist_ok=True)
            target.write_bytes((Path(__file__).resolve().parents[1]/directory/name).read_bytes())
            files[name if directory=='rebuild' else '../plan/'+name]=file_fingerprint(target)['sha256']
        save(self.directory/'implementation-manifest.json',dict(files=files))

    def test_same_snapshot_recovery_rejects_a_missing_or_changed_implementation(self):
        from .production_runner import recover
        self.freeze_recovery_fixture()
        save(self.directory/'run-state.json',dict(requests=1,request_limit=100))
        snapshot=self.directory/'implementation/tools/zhiyongli/plan/runtime.py'
        target=self.root/'snapshot-recovery'
        original=snapshot.read_bytes()
        snapshot.unlink()
        with self.assertRaisesRegex(Incomplete,'冻结实现文件缺失'):
            recover(self.directory,target,1,preserve_implementation=True)
        self.assertFalse(target.exists())
        snapshot.write_bytes(original+b'\n')
        with self.assertRaisesRegex(Incomplete,'冻结实现摘要不符'):
            recover(self.directory,target,1,preserve_implementation=True)
        self.assertFalse(target.exists())

    def test_context_rotation_preserves_candidate_progress_and_used_budget(self):
        self.freeze_recovery_fixture()
        self.freeze()
        save(self.directory/'execution-budget.json',dict(phase='candidate_assessment',max_requests=100))
        calls=[]
        def fake_launch(directory,*args,**kwargs):
            calls.append(directory)
            if len(calls)==1:
                save(directory/'run-state.json',dict(state='context_budget_exhausted',runtime='pi',runtime_version='1.6.1',
                     model='deepseek-v4.1-flash-local',requests=1,request_limit=100,cumulative_requests=1,producer_pid=2**30))
                save(directory/'request-1.json',dict(payload=dict(model='deepseek-v4.1-flash-local',reasoning_effort='high')))
                save(directory/'response-1.json',dict(stopReason='stop'))
                save(directory/'http-1.json',dict(status=200))
                raise RuntimeError('合成上下文边界')
            inherited=json.loads((directory/'resume-parent.json').read_text())
            self.assertEqual(inherited['cumulative_requests'],1)
            self.assertEqual((directory/'implementation-manifest.json').read_bytes(),
                             (self.directory/'implementation-manifest.json').read_bytes())
            for name in ('implementation/tools/zhiyongli/rebuild/pi_probe.mjs','implementation/tools/zhiyongli/plan/runtime.py'):
                self.assertEqual(inherited['files'][name],file_fingerprint(directory/name)['sha256'])
            self.assertEqual((directory/'candidate-selection.json').read_bytes(),(self.directory/'candidate-selection.json').read_bytes())
            self.assertEqual((directory/'source-dispositions.json').read_bytes(),(self.directory/'source-dispositions.json').read_bytes())
            return dict(cumulative_requests=2)
        with patch('tools.zhiyongli.rebuild.candidate_run.launch',side_effect=fake_launch):
            directory,ledger=phase(self.directory,'candidate_contract.cjs',self.root,self.root/'model',None)
        self.assertNotEqual(directory,self.directory)
        self.assertEqual(len(calls),2)
        self.assertEqual(ledger['cumulative_requests'],2)

    def test_model_tools_inherit_the_validated_python_runtime(self):
        import sys
        class Slot:
            def fileno(self):return 0
        class Child:
            def wait(self,**kwargs):return 1
        with patch('tools.zhiyongli.rebuild.candidate_run.subprocess.Popen',return_value=Child()) as process:
            with self.assertRaisesRegex(RuntimeError,'startup_failed'):
                launch(self.directory,'candidate_contract.cjs',self.root,self.root/'model.json',Slot())
        self.assertEqual(process.call_args.kwargs['env']['ZHIYONGLI_REBUILD_PYTHON'],sys.executable)

    def test_large_window_can_cross_four_contexts_without_resetting_budget(self):
        from .candidate_run import execution_summary
        self.freeze_recovery_fixture()
        save(self.directory/'execution-budget.json',dict(phase='candidate_assessment',max_requests=100))
        calls=[]
        def fake_launch(directory,*args,**kwargs):
            calls.append(directory)
            inherited=protocol.load(directory/'resume-parent.json')['cumulative_requests'] if len(calls)>1 else 0
            self.assertEqual(inherited,len(calls)-1)
            if len(calls)==6:return dict(cumulative_requests=6)
            save(directory/'run-state.json',dict(state='context_budget_exhausted',runtime='pi',
                model='deepseek-v4.1-flash-local',requests=1,resume_requests=inherited,
                request_limit=100,producer_pid=2**30))
            save(directory/'request-1.json',dict(payload=dict(model='deepseek-v4.1-flash-local')))
            save(directory/'response-1.json',dict(stopReason='stop'));save(directory/'http-1.json',dict(status=200))
            raise RuntimeError('合成边界')
        with patch('tools.zhiyongli.rebuild.candidate_run.launch',side_effect=fake_launch):
            _,ledger=phase(self.directory,'candidate_contract.cjs',self.root,self.root/'model',None)
        self.assertEqual(len(calls),6)
        self.assertEqual(ledger['cumulative_requests'],6)
        self.assertEqual(execution_summary(self.directory.parent)['cumulative_requests'],5)

    def test_context_recovery_without_request_progress_stops(self):
        self.freeze_recovery_fixture()
        calls=[]
        def fake_launch(directory,*args,**kwargs):
            calls.append(directory)
            save(directory/'run-state.json',dict(state='context_budget_exhausted',runtime='pi',
                model='deepseek-v4.1-flash-local',requests=0,request_limit=100,producer_pid=2**30))
            raise RuntimeError('没有请求进展')
        with patch('tools.zhiyongli.rebuild.candidate_run.launch',side_effect=fake_launch):
            with self.assertRaisesRegex(RuntimeError,'没有请求进展'):
                phase(self.directory,'candidate_contract.cjs',self.root,self.root/'model',None)
        self.assertEqual(len(calls),2)

    def test_unknown_receipt_never_allows_context_rotation(self):
        save(self.directory/'run-state.json',dict(state='context_budget_exhausted',runtime='pi',runtime_version='1.6.1',
             model='deepseek-v4.1-flash-local',requests=1,request_limit=100,cumulative_requests=1))
        with patch('tools.zhiyongli.rebuild.candidate_run.launch',side_effect=RuntimeError('合成未知回执')) as launch:
            with self.assertRaises(RuntimeError):
                phase(self.directory,'candidate_contract.cjs',self.root,self.root/'model',None)
        self.assertEqual(launch.call_count,1)


if __name__ == '__main__':
    unittest.main()
