"""复核保留同任务范围；枚举、独立核查和原意见不可覆盖仍保持。"""
from copy import deepcopy
import unittest
from unittest.mock import patch

from . import candidate_protocol as protocol, candidate_review, test_candidate as fixtures
from .inventory import save


class ReviewTaskContextTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.CandidateTests('runTest');self.f.setUp();self.addCleanup(self.f.tearDown)
        self.case=self.f.make_review()
        self.binding=list(candidate_review.inputs(self.case))
        self.prototype=next(row for row in self.binding[3] if row['kind']=='observation')
        self.targets=[]
        override=patch.object(candidate_review,'inputs',side_effect=self.inputs)
        override.start();self.addCleanup(override.stop)

    def inputs(self, directory):
        return (*self.binding[:3],self.targets)

    def observation(self, facet, task='t1'):
        row=deepcopy(self.prototype)
        row.update(id='observation:'+facet[:2]+':'+task+':'+facet)
        row['value'].update(task_id=task,facet_code=facet)
        return row

    def focus(self):
        return candidate_review.submission_focus(self.case)

    def test_fact_review_and_subitems_preserve_task_context(self):
        self.targets=[dict(id='task:t1',kind='task',value=dict(id='t1'))]
        expected=self.focus()['stage']
        self.assertEqual(expected,dict(name='review_context',kind='task',task_id='t1',item_code=None))
        for facet in ['P11','P21','M11','M21','J11','J21','E11','E23']:
            with self.subTest(facet=facet):
                self.targets=[self.observation(facet)]
                self.assertEqual(self.focus()['stage'],expected)

    def test_task_switch_and_e13_still_change_context(self):
        self.targets=[self.observation('P11')];first=self.focus()['stage']
        self.targets=[self.observation('P21','t2')]
        self.assertNotEqual(self.focus()['stage'],first)
        self.targets=[self.observation('E13')]
        self.assertEqual(self.focus()['stage'],dict(name='review_context',kind='observation',task_id='t1',item_code='E1'))

    def test_shared_context_does_not_expand_submission_to_another_dimension_or_task(self):
        self.targets=[self.observation(c) for c in ['P11','P12','M11']]
        self.assertEqual(self.focus()['target_ids'],[t['id'] for t in self.targets[:2]])
        self.targets=[self.observation('P11'),self.observation('P12','t2')]
        self.assertEqual(self.focus()['target_ids'],[self.targets[0]['id']])

    def test_saved_targets_stay_saved_and_context_never_grants_read_qualification(self):
        self.targets=[self.observation('P11'),self.observation('P21')]
        stored={self.targets[0]['id']:dict(reason='程序进度夹具，不代表语义通过')}
        path=self.case/'candidate-review-staged.json';save(path,stored);before=path.read_bytes()
        self.assertEqual(self.focus()['target_ids'],[self.targets[1]['id']])
        self.assertEqual(path.read_bytes(),before)
        from .evidence import Evidence
        evidence=Evidence(self.case)
        try:self.assertFalse(candidate_review.delivered_targets(self.case,evidence))
        finally:evidence.close()

    def test_112_keeps_the_original_subitem_context_boundary(self):
        marker=protocol.load(self.case/protocol.MARKER)
        legacy='zhiyongli-evidence-candidate-20261210.112'
        save(self.case/protocol.MARKER,dict(marker,version=legacy))
        with patch.object(protocol,'VERSION',legacy):
            self.targets=[self.observation('P11')];first=self.focus()['stage']
            self.targets=[self.observation('P21')];second=self.focus()['stage']
        self.assertEqual(first['item_code'],'P1');self.assertEqual(second['item_code'],'P2')
        self.assertNotEqual(first,second)

    def test_real_uncertainty_can_be_saved_without_choosing_a_score(self):
        self.targets=[self.observation('P11')]
        page=candidate_review.dispatch(self.case,'page',dict(cursor=0));self.f.expose(self.case,page)
        decision=self.f.decision('P11',self.f.reference,state='unobservable')
        decision.update(applicability='unknown',applicability_reason='合成场景存在两种解释，未指定目标等级')
        row=dict(target_id=self.targets[0]['id'],verdict='uncertain',decision=decision,
                 reason='工程夹具：保存未决解释，保留原始判断而非强迫一致',refs=[self.f.reference])
        candidate_review.dispatch(self.case,'findings',dict(findings=[row]))
        saved=protocol.load(self.case/'candidate-review-staged.json')[row['target_id']]
        self.assertEqual(saved['verdict'],'uncertain')
        self.assertEqual(saved['independent_state'],'unobservable')
        self.assertIsNone(saved['independent_level'])


if __name__=='__main__':unittest.main()
