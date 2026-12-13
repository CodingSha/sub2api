"""复核自身核查与评分的一致性；合成夹具不代表真实来源语义已通过。"""
import unittest
from unittest.mock import patch

from . import candidate_protocol as protocol, candidate_review, candidate_review_claims as review_claims
from . import candidate_task_claims as claims, test_candidate as fixtures
from .inventory import save


class ReviewClaimTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.CandidateTests();self.f.setUp();self.addCleanup(self.f.tearDown)
        self.case=self.f.make_review()
        self.inputs=candidate_review.inputs(self.case)
        self.parent,self.report,self.saved,self.targets=self.inputs
        # 显式程序夹具启用分部分合同；不制造原生提交或修改真实模型结果。
        self.saved['claim_support']={};save(self.parent/'task-agent-staged.json',self.saved)
        self.patch=patch.object(candidate_review,'inputs',return_value=self.inputs);self.patch.start();self.addCleanup(self.patch.stop)
        self.task=self.saved['analysis']['tasks'][0];self.ref=self.task['process'][1]['refs'][0]
        for alias in ['r1','r2']:
            value=candidate_review.dispatch(self.case,'read',dict(event_id=alias,start=0,max_chars=1000));self.f.expose(self.case,value)

    def claim(self,unknown=False):
        return dict(id='independent',label='复核自己的实际产物核查',artifact_refs=[self.ref],limitations=[],
            content_kind='assertion',classification_reason='复核自身判断本组含主张',parts=[dict(
            id='p1',assertion='已经部署',artifact_refs=[self.ref],kind='external' if unknown else 'artifact',
            goal_relation='necessary',goal_reason='合成问题',goal_refs=self.task['goal_refs'],
            relation='unresolved' if unknown else 'direct',source_refs=[] if unknown else [self.ref],
            scope_status='unresolved' if unknown else 'matched',scope_refs=[] if unknown else [self.ref],explanation='未知不等于不足',
            support_check=dict(alternative_status='unknown' if unknown else 'excluded',scenario='仅核可见文字，不推出外部结果',refs=[] if unknown else [self.ref],
                               source_property_quote=None if unknown else '已经部署',property_relation='uncertain' if unknown else 'same_property'))])

    def finish(self,unknown=False):
        candidate_review.dispatch(self.case,'task_claim',dict(task_id='t1',claim=self.claim(unknown)))
        return candidate_review.dispatch(self.case,'finish_claims',dict(task_id='t1',coverage=[dict(
            goal='实际目标',goal_refs=self.task['goal_refs'],required_kind='external' if unknown else 'artifact',
            part_refs=[dict(claim_id='independent',part_id='p1')],reason='合成范围')],limitations=[]))

    def finding(self,state='scored',level=3):
        cursor=next(i for i,t in enumerate(self.targets) if t['kind']=='observation' and t['value']['facet_code']=='E13')
        page=candidate_review.dispatch(self.case,'page',dict(cursor=cursor));self.f.expose(self.case,page)
        return dict(target_id=self.targets[cursor]['id'],verdict='supported',
            decision=self.f.decision('E13',self.f.reference,state=state,level=level),reason='合成复核',refs=[self.f.reference])

    def test_actual_review_entry_cannot_use_parent_support_or_skip_own_check(self):
        finding=self.finding()
        with self.assertRaisesRegex(ValueError,'先独立save_task_claim'):
            candidate_review.dispatch(self.case,'findings',dict(findings=[finding]))
        self.assertFalse((self.case/claims.FILE).exists())
        self.assertEqual(review_claims.result(self.case,self.saved),{})

    def test_e13_page_and_submission_stage_match_and_own_check_unblocks_scoring(self):
        cursor=next(i for i,t in enumerate(self.targets) if t['kind']=='observation' and t['value']['facet_code']=='E13')
        previous=next(i for i,t in enumerate(self.targets) if t['kind']=='observation' and t['value']['facet_code']=='E11')
        page=candidate_review.dispatch(self.case,'page',dict(cursor=previous))
        self.assertEqual([row['material']['facet_code'] for row in candidate_review.expand_materials(page)],['E11','E12'])
        page=candidate_review.dispatch(self.case,'page',dict(cursor=cursor))
        self.assertEqual([row['material']['facet_code'] for row in candidate_review.expand_materials(page)],['E13'])
        save(self.case/'candidate-review-staged.json',{row['id']:dict(program_only=True)for row in self.targets[:cursor]})
        self.assertTrue(candidate_review.submission_focus(self.case)['claim_check_pending'])
        self.finish()
        self.assertFalse(candidate_review.submission_focus(self.case)['claim_check_pending'])

    def test_review_e13_requires_complete_goal_beyond_narrow_fact_quote(self):
        self.task['goal_refs']=[dict(event_id='r1',quote='只检查，不修改')]
        self.task['process'][0]['refs']=[dict(event_id='r1',quote='检查')]
        cursor=next(i for i,t in enumerate(self.targets) if t['kind']=='observation' and t['value']['facet_code']=='E13')
        self.targets[cursor]['value']['decision']=None
        page=candidate_review.dispatch(self.case,'page',dict(cursor=cursor))
        target=next(row for row in page['targets'] if row['material']['facet_code']=='E13')
        self.assertIn(dict(event_id='r1',start=0,end=7),target['required_sources'])

    def test_own_unknown_blocks_numeric_grade_but_keeps_unobservable(self):
        self.finish(unknown=True)
        for level in (2,3,4):
            with self.assertRaisesRegex(ValueError,'必要断言部分尚未证实'):
                candidate_review.dispatch(self.case,'findings',dict(findings=[self.finding(level=level)]))
        candidate_review.dispatch(self.case,'findings',dict(findings=[self.finding(state='unobservable')]))
        self.assertEqual(review_claims.result(self.case,self.saved)['t1']['completion']['summary']['necessary_unresolved'],['independent/p1','goal:1'])

    def test_review_can_reach_different_support_without_copying_initial_and_cannot_rewrite(self):
        before=(self.parent/'task-agent-staged.json').read_bytes()
        self.finish();candidate_review.dispatch(self.case,'findings',dict(findings=[self.finding()]))
        self.assertEqual((self.parent/'task-agent-staged.json').read_bytes(),before)
        self.assertEqual(set(review_claims.result(self.case,self.saved)['t1']['claims']),{'independent'})
        with self.assertRaisesRegex(ValueError,'E13已经保存'):
            candidate_review.dispatch(self.case,'task_claim',dict(task_id='t1',claim=self.claim()))

    def test_recovery_keeps_own_claims_and_requires_current_context_source_delivery(self):
        self.finish();before=(self.case/claims.FILE).read_bytes()
        save(self.case/'run-state.json',dict(state='context_budget_exhausted',requests=1,request_limit=100))
        from .production_runner import recover
        target=self.f.root/'review-resumed';recover(self.case,target,1)
        self.assertEqual((target/claims.FILE).read_bytes(),before)
        self.assertTrue(review_claims.result(target,self.saved)['t1']['completion'])
        from .evidence import Evidence
        evidence=Evidence(target)
        try:
            with self.assertRaisesRegex(ValueError,'实际|未读取|未在本次'):
                claims.normalize(evidence,self.task,self.claim())
        finally:evidence.close()
