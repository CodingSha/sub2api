"""任务编号不同仍能精确关联，来源关系不能替代模型的语义选择。"""
from copy import deepcopy
import gc
import unittest
from unittest.mock import patch

from . import candidate_protocol as protocol, candidate_agent, candidate_review, candidate_item_selection as selection
from . import test_candidate as fixtures
from .inventory import save
from .quality_rule import ITEM_CODES


class SourceCandidateLinkTests(unittest.TestCase):
    def setUp(self):
        self.legacy='zhiyongli-evidence-candidate-20261210.109'
        self.version='zhiyongli-evidence-candidate-20261210.110'
        with patch.object(protocol,'VERSION',self.legacy):
            self.f=fixtures.CandidateTests();self.f.setUp()
            self.f.freeze()
        self.addCleanup(self.f.tearDown);self.addCleanup(gc.collect)
        self.case=self.f.directory
        chosen=protocol.load(self.case/'candidate-selection.json')
        self.args={key:deepcopy(chosen[key])for key in ('tasks','counter_checks','unselected_candidates','execution_checks')}
        (self.case/'candidate-selection.json').unlink()
        dispositions=protocol.state(self.case)
        dispositions['g1']['task_id']='navigation-candidate-A'
        save(self.case/'source-dispositions.json',dispositions)

    def activate(self):
        marker=protocol.load(self.case/protocol.MARKER)
        save(self.case/protocol.MARKER,dict(marker,version=self.version))
        self.enterContext(patch.object(protocol,'VERSION',self.version))
        self.args['tasks'][0]['source_candidate_ids']=['navigation-candidate-A']
        self.args['tasks'][0].pop('stages')

    def test_actual_identifier_mismatch_fails_legacy_then_freezes_with_explicit_link(self):
        with patch.object(protocol,'VERSION',self.legacy),self.assertRaisesRegex(ValueError,'缺少：navigation-candidate-A'):
            protocol.dispatch(self.case,'selection',self.args)
        before=(self.case/'task-agent-staged.json').read_bytes()
        self.activate();submitted=deepcopy(self.args)
        protocol.dispatch(self.case,'selection',self.args)
        chosen=protocol.load(self.case/'candidate-selection.json')
        self.assertEqual(chosen['source_candidate_bindings'],{'t1':{'navigation-candidate-A':['r1']}})
        task=protocol.load(self.case/'task-agent-staged.json')['analysis']['tasks'][0]
        self.assertEqual(chosen['tasks'][0]['stages'],sorted({f['evidence_stage']for f in task['process']}))
        self.assertEqual(self.args,submitted)
        self.assertEqual((self.case/'task-agent-staged.json').read_bytes(),before)

    def test_candidate_catalog_discloses_real_task_and_exact_shared_input_without_semantic_claim(self):
        self.activate()
        result=candidate_agent.dispatch(self.case,'candidates',dict(cursor=0))
        self.assertEqual(result['saved_tasks'][0]['source_candidate_options'],['navigation-candidate-A'])
        entry=result['candidates'][0]
        self.assertEqual(entry['source_link_options'],[dict(task_id='t1',occurrence_ids=['r1'],shared_occurrence_count=1)])
        self.assertEqual(entry['selection_slot'],'explicit_task_link_or_unselected')
        self.assertIn('不自动证明',result['source_link_note'])

    def test_unknown_duplicate_or_missing_association_does_not_freeze(self):
        self.activate()
        for ids in [[],['t1'],['navigation-candidate-A','navigation-candidate-A']]:
            args=deepcopy(self.args);args['tasks'][0]['source_candidate_ids']=ids
            with self.subTest(ids=ids),self.assertRaises(ValueError):protocol.dispatch(self.case,'selection',args)
            self.assertFalse((self.case/'candidate-selection.json').exists())

    def test_unselected_must_be_explicit_and_cannot_overlap_linked_candidate(self):
        self.activate()
        args=deepcopy(self.args)
        args['unselected_candidates']=[dict(candidate_ids=['navigation-candidate-A'],reason='合成错误的双重声明')]
        with self.assertRaisesRegex(ValueError,'同时关联'):protocol.dispatch(self.case,'selection',args)
        args['tasks'][0]['selected']=False;args['tasks'][0]['source_candidate_ids']=[]
        args['execution_checks']=[]
        for check in args['counter_checks']:check['task_ids']=[]
        protocol.dispatch(self.case,'selection',args)
        self.assertEqual(protocol.load(self.case/'candidate-selection.json')['source_candidate_bindings'],{'t1':{}})

    def test_explicit_invented_stage_is_not_silently_normalized(self):
        self.activate();self.args['tasks'][0]['stages']=['invented-stage']
        with self.assertRaisesRegex(ValueError,'未记录的阶段'):protocol.dispatch(self.case,'selection',self.args)

    def test_report_and_independent_task_material_disclose_exact_selection(self):
        self.activate();self.args['tasks'][0]['selected']=False;self.args['execution_checks']=[]
        for check in self.args['counter_checks']:check['task_ids']=[]
        protocol.dispatch(self.case,'selection',self.args)
        for code in ITEM_CODES:
            candidate_agent.dispatch(self.case,'compact_quality_item',dict(item_code=code,observations=[]))
        candidate_agent.dispatch(self.case,'quality_finish',dict(summary='合成未选任务报告，不生成数值',limitations=[]))
        chosen=protocol.load(self.case/'candidate-selection.json');report=protocol.load(self.case/'report.json')
        expected=selection.source_selection(chosen)
        self.assertEqual(report['coverage']['source_candidate_selection'],expected)
        save(self.case/'run-state.json',dict(requests=1,request_limit=100,cumulative_requests=1))
        review=self.f.root/'link-review'
        with patch.object(candidate_review,'audit',return_value=dict(ready_for_semantic_review=True,cumulative_requests=1)):
            candidate_review.prepare(self.case,review)
        targets=candidate_review.inputs(review)[3]
        cursor=next(n for n,target in enumerate(targets)if target['kind']=='task')
        page=candidate_review.dispatch(review,'page',dict(cursor=cursor))
        material=candidate_review.expand_materials(page)[0]['material']
        self.assertEqual(material['source_candidate_selection'],expected)
        self.assertIn('不以编号相似',material['review_question'])

    def test_many_to_many_links_require_shared_person_input_and_do_not_use_prefixes(self):
        tasks=protocol.load(self.case/'task-agent-staged.json')['analysis']['tasks']
        task=tasks[0];other=dict(deepcopy(task),id='different-task-name')
        navigation=protocol.source_inventory(self.f.evidence)['groups']
        options=selection.source_link_options(self.f.evidence,{task['id']:task,other['id']:other},protocol.state(self.case),navigation)
        declarations=[dict(task_id=key,selected=True,source_candidate_ids=['navigation-candidate-A'])for key in options]
        bindings,linked=selection.source_bindings(declarations,set(),options)
        self.assertEqual(set(bindings),{'t1','different-task-name'});self.assertEqual(linked,{'navigation-candidate-A'})
        agent=deepcopy(task)
        for fact in agent['process']:fact['subject']='assistant_claim'
        self.assertEqual(selection.source_link_options(self.f.evidence,{'t1':agent},protocol.state(self.case),navigation),{'t1':{}})
        with self.assertRaisesRegex(ValueError,'没有共享'):
            selection.source_bindings([declarations[0]],set(),{'t1':{}})

    def test_zero_source_still_has_zero_requests_and_no_score(self):
        self.activate()
        fixture=fixtures.CandidateTests();fixture.setUp()
        try:fixture.test_empty_source_completes_without_model_or_formal_report()
        finally:gc.collect();fixture.tearDown()
