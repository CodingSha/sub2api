"""同类目标合交仍逐项核证；合成重复目标仅验证传输和原子性。"""
from copy import deepcopy
import unittest
from unittest.mock import patch

from . import candidate_protocol as protocol, candidate_review
from . import test_candidate as fixtures
from .inventory import save


class DeliveredReviewBatchTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.CandidateTests('runTest');self.f.setUp();self.addCleanup(self.f.tearDown)
        self.case=self.f.make_review()
        binding=list(candidate_review.inputs(self.case))
        group=next(row for row in binding[3] if row['kind']=='group')
        # 两个明确的程序目标共用合成资料，不冒充两个真实员工行为。
        self.targets=[dict(deepcopy(group),id='group:fixture-'+str(n)) for n in (1,2)]
        binding[3]=self.targets
        override=patch.object(candidate_review,'inputs',return_value=tuple(binding))
        override.start();self.addCleanup(override.stop)

    def page(self):
        page=candidate_review.dispatch(self.case,'page',dict(cursor=0))
        self.f.expose(self.case,page)
        return page

    def findings(self):
        return [dict(target_id=row['id'],verdict='supported',decision=None,
                     reason='合成程序目标：只验证引用、原子写入和提交范围',refs=[self.f.reference])
                for row in self.targets]

    def test_unexposed_page_does_not_expand_enum_and_exposed_targets_can_save_together(self):
        focus=candidate_review.submission_focus(self.case)
        self.assertEqual(focus['target_ids'],[self.targets[0]['id']])
        self.page();focus=candidate_review.submission_focus(self.case)
        self.assertEqual(focus['target_ids'],[row['id'] for row in self.targets])
        original=self.findings();before=deepcopy(original)
        result=candidate_review.dispatch(self.case,'findings',dict(findings=original))
        self.assertEqual(result['saved'],2)
        self.assertEqual(result['remaining'],0)
        self.assertEqual(result['targets'],[])
        stored=protocol.load(self.case/'candidate-review-staged.json')
        self.assertEqual(set(stored),set(focus['target_ids']))
        self.assertEqual(original,before)
        self.assertIsNone(candidate_review.submission_focus(self.case)['target_id'])

    def test_save_returns_next_page_without_granting_unexposed_target_qualification(self):
        for n in range(3,8):
            self.targets.append(dict(deepcopy(self.targets[0]),id='group:fixture-'+str(n)))
        page=self.page()
        first=[row['target_id'] for row in page['targets']]
        self.assertEqual(len(first),6)
        rows=[row for row in self.findings() if row['target_id'] in first]
        result=candidate_review.dispatch(self.case,'findings',dict(findings=rows))
        self.assertEqual([row['target_id'] for row in result['targets']],[self.targets[-1]['id']])
        from .evidence import Evidence
        evidence=Evidence(self.case)
        try:
            self.assertNotIn(self.targets[-1]['id'],candidate_review.delivered_targets(self.case,evidence))
            self.f.expose(self.case,result)
            self.assertIn(self.targets[-1]['id'],candidate_review.delivered_targets(self.case,evidence))
        finally:evidence.close()

    def test_pending_page_expands_only_declaration_and_saving_still_requires_exposure(self):
        page=candidate_review.dispatch(self.case,'page',dict(cursor=0))
        ids=[row['id'] for row in self.targets]
        self.assertEqual(candidate_review.submission_focus(self.case)['target_ids'],ids)
        from .evidence import Evidence
        evidence=Evidence(self.case)
        try:self.assertFalse(candidate_review.delivered_targets(self.case,evidence))
        finally:evidence.close()
        with self.assertRaisesRegex(ValueError,'尚未实际交付'):
            candidate_review.dispatch(self.case,'findings',dict(findings=self.findings()))
        self.assertFalse((self.case/'candidate-review-staged.json').exists())
        self.f.expose(self.case,page)
        result=candidate_review.dispatch(self.case,'findings',dict(findings=self.findings()))
        self.assertEqual(result['saved'],2)

    def test_114_pending_page_keeps_original_declaration_scope(self):
        candidate_review.dispatch(self.case,'page',dict(cursor=0))
        marker=protocol.load(self.case/protocol.MARKER)
        legacy='zhiyongli-evidence-candidate-20261210.114'
        save(self.case/protocol.MARKER,dict(marker,version=legacy))
        with patch.object(protocol,'VERSION',legacy):
            self.assertEqual(candidate_review.submission_focus(self.case)['target_ids'],[self.targets[0]['id']])

    def test_missing_reference_rejects_entire_batch_and_does_not_advance(self):
        self.page();rows=self.findings();rows[1]['refs']=[]
        with self.assertRaisesRegex(ValueError,'须引用'):
            candidate_review.dispatch(self.case,'findings',dict(findings=rows))
        self.assertFalse((self.case/'candidate-review-staged.json').exists())
        self.assertEqual(candidate_review.submission_focus(self.case)['target_ids'],[t['id'] for t in self.targets])

    def test_legacy_stays_single_and_partial_save_does_not_repeat_saved_target(self):
        self.page()
        marker=protocol.load(self.case/protocol.MARKER)
        legacy='zhiyongli-evidence-candidate-20261209.95'
        save(self.case/protocol.MARKER,dict(marker,version=legacy))
        with patch.object(protocol,'VERSION',legacy):
            self.assertEqual(candidate_review.submission_focus(self.case)['target_ids'],[self.targets[0]['id']])
        save(self.case/protocol.MARKER,marker)
        candidate_review.dispatch(self.case,'findings',dict(findings=self.findings()[:1]))
        self.assertEqual(candidate_review.submission_focus(self.case)['target_ids'],[self.targets[1]['id']])

    def test_challenge_batch_stays_within_two_targets_and_cannot_skip_kind(self):
        self.targets.append(dict(deepcopy(self.targets[0]),id='challenge:fixture-3'))
        for target in self.targets:target['kind']='challenge'
        with patch.object(protocol,'delivered_review_batches',return_value=True), \
             patch.object(candidate_review,'delivered_targets',return_value={t['id']:{} for t in self.targets}):
            self.assertEqual(candidate_review.submission_focus(self.case)['target_ids'],[t['id'] for t in self.targets[:2]])
            self.targets[1]['kind']='group'
            self.assertEqual(candidate_review.submission_focus(self.case)['target_ids'],[self.targets[0]['id']])
