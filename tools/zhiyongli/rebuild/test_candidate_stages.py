"""业务阶段边界绑定真实检查点；恢复不清预算、不授新上下文阅读资格。"""
import unittest
from unittest.mock import patch
from . import test_candidate_time_boundary as fixtures, candidate_stages, candidate_run
from .execution import stage_boundary
from .inventory import save,file_fingerprint
from .quality_rule import ITEM_CODES
from .production_runner import recover


class StageTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.TimeBoundaryTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.case=self.f.parent;self.state=self.f.state
        save(self.case/'candidate-policy.json',dict(version='zhiyongli-evidence-candidate-20261209.94'))
        self.state.update(state='stage_checkpoint',stop_cause='stage_checkpoint',phase='candidate_assessment',business_stage=dict(name='selection'))
        save(self.case/'candidate-selection.json',dict(tasks=[dict(task_id='t1',selected=True)]))
        self.proof=dict(version='zhiyongli-stage-checkpoint-20261208.1',request_sent=False,before=dict(name='selection'),
            after=dict(name='claims',task_id='t1'),requests=2,cumulative_requests=7,
            files={name:file_fingerprint(self.case/name)['sha256'] for name in ['candidate-selection.json','task-agent-staged.json']})
        self.persist()

    def persist(self):
        save(self.case/'run-state.json',self.state);save(self.case/'stage-boundary.json',self.proof)

    def test_stage_recovery_binds_checkpoint_without_changing_used_budget(self):
        self.assertEqual(stage_boundary(self.case,self.state),self.proof)
        with patch.object(candidate_run,'launch',side_effect=[RuntimeError('boundary'),dict(cumulative_requests=8)]):
            child,ledger=candidate_run.phase(self.case,'candidate_contract.cjs',self.case,self.case,None)
        from .resume import verify
        verify(child)
        parent=__import__('json').loads((child/'resume-parent.json').read_text())
        self.assertEqual(parent['files']['stage-boundary.json'],file_fingerprint(self.case/'stage-boundary.json')['sha256'])
        self.assertEqual(parent['cumulative_requests'],7);self.assertEqual(ledger['cumulative_requests'],8)

    def test_inflight_false_stage_or_changed_facts_do_not_form_a_boundary(self):
        for key,value in [('request_sent',True),('after',dict(name='grades',task_id='t1')),('cumulative_requests',0)]:
            save(self.case/'stage-boundary.json',dict(self.proof,**{key:value}))
            with self.assertRaisesRegex(ValueError,'真实阶段'):stage_boundary(self.case,self.state)
        self.persist();self.state['pending_request']=2
        with self.assertRaisesRegex(ValueError,'未发送'):stage_boundary(self.case,self.state)
        del self.state['pending_request'];save(self.case/'task-agent-staged.json',dict(analysis={},items=[],changed=True))
        with self.assertRaisesRegex(ValueError,'冻结事实'):stage_boundary(self.case,self.state)

    def test_stage_is_derived_from_all_pending_criteria_not_old_plan(self):
        self.assertEqual(candidate_stages.current(self.case),dict(name='claims',task_id='t1'))
        save(self.case/'candidate-task-claims.json',{'t1':dict(completion=dict(saved=True))})
        self.assertEqual(candidate_stages.current(self.case),dict(name='grades',task_id='t1'))
        items=[dict(item_code=code,quality_score=dict(observations=[dict(task_id='t1',facet_code=code+str(n)) for n in (1,2,3)])) for code in ITEM_CODES]
        save(self.case/'task-agent-staged.json',dict(analysis={},items=items))
        self.assertEqual(candidate_stages.current(self.case),dict(name='report'))

    def test_unknown_response_cannot_be_recovered_as_a_business_stage_change(self):
        save(self.case/'response-2.json',dict(stopReason='aborted'))
        with self.assertRaisesRegex(ValueError,'未核清'):stage_boundary(self.case,self.state)

    def test_tool_phase_change_checkpoints_before_reusing_the_closed_grading_tool(self):
        items=[dict(item_code=code,quality_score=dict(observations=[dict(task_id='t1',facet_code=code+str(n))for n in(1,2,3)]))for code in ITEM_CODES if code[0]!='E']
        save(self.case/'task-agent-staged.json',dict(analysis={},items=items))
        save(self.case/'candidate-policy.json',dict(version='zhiyongli-evidence-candidate-20261210.104'))
        self.assertEqual(candidate_stages.current(self.case),dict(name='task_assessment',task_id='t1'))
        save(self.case/'candidate-policy.json',dict(version='zhiyongli-evidence-candidate-20261210.105'))
        after=dict(name='task_claims',task_id='t1');before=dict(name='task_grades',task_id='t1')
        self.assertEqual(candidate_stages.current(self.case),after)
        self.state['business_stage']=before
        proof=dict(self.proof,before=before,after=after,
            files={name:file_fingerprint(self.case/name)['sha256']for name in ['candidate-selection.json','task-agent-staged.json']})
        save(self.case/'stage-boundary.json',proof)
        self.assertEqual(stage_boundary(self.case,self.state),proof)
        save(self.case/'candidate-task-claims.json',{'t1':dict(completion=dict(saved=True))})
        self.assertEqual(candidate_stages.current(self.case),before)
        save(self.case/'task-agent-staged.json',dict(analysis={},items=items+[
            dict(item_code=code,quality_score=dict(observations=[dict(task_id='t1',facet_code=code+str(n))for n in(1,2,3)]))for code in ['E1','E2']]))
        self.assertEqual(candidate_stages.current(self.case),dict(name='report'))

    def test_review_boundary_binds_findings_and_keeps_cumulative_usage(self):
        before=dict(name='review_context',kind='observation',task_id='t1',item_code='P1')
        after=dict(before,item_code='P2')
        self.state.update(phase='candidate_independent_review',business_stage=before)
        save(self.case/'execution-budget.json',dict(case_id='synthetic',phase='candidate_independent_review',max_requests=100))
        save(self.case/'candidate-review-input.json',dict(synthetic=True))
        save(self.case/'candidate-review-staged.json',dict(saved_target='synthetic'))
        proof=dict(self.proof,version='zhiyongli-review-checkpoint-20261209.1',before=before,after=after,
                   files={name:file_fingerprint(self.case/name)['sha256'] for name in ['candidate-review-input.json','candidate-review-staged.json']})
        save(self.case/'stage-boundary.json',proof)
        with patch('tools.zhiyongli.rebuild.candidate_review.submission_focus',return_value=dict(stage=after)):
            self.assertEqual(stage_boundary(self.case,self.state),proof)
            child=self.case.parent/'review-child';note=recover(self.case,child,1)
            self.assertEqual(note['cumulative_requests'],7)
            self.assertEqual(file_fingerprint(child/'candidate-review-staged.json')['sha256'],proof['files']['candidate-review-staged.json'])
            save(self.case/'candidate-review-staged.json',dict(changed=True))
            with self.assertRaisesRegex(ValueError,'冻结事实'):stage_boundary(self.case,self.state)
