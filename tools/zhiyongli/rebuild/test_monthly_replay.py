"""整月复用事实须覆盖真实来源，缺周总分不构成额外门槛。"""
import json
import unittest

from . import test_period as fixtures
from .evidence import freeze_period,INTERACTION_POLICY
from .monthly_replay import preflight


class MonthlyReplayTests(unittest.TestCase):
    def setUp(self):
        fixtures.PeriodTests.setUp(self)
        fixtures.PeriodTests.field_review_scope(self,'limitations')
        self.month=self.root/'month'
        freeze_period(self.root/'timeline.sqlite',self.root/'source.sqlite',self.month,'fixture',
            '2026-11-01T00:00:00+08:00','2026-12-01T00:00:00+08:00',[179,230],interaction_policy=INTERACTION_POLICY)
        self.entry=dict(facts=str(self.root/'field-facts'),review=str(self.root/'field-review'))

    def ref(self,*args,**kwargs):return fixtures.PeriodTests.ref(self,*args,**kwargs)
    def tearDown(self):fixtures.PeriodTests.tearDown(self)

    def test_reviewed_facts_are_reused_without_weekly_total_and_keep_quality_issue(self):
        result=preflight(self.month,[self.entry])
        self.assertTrue(result['ready_to_prepare'])
        self.assertEqual(result['coverage']['missing_fact_records'],0)
        self.assertEqual(result['coverage']['pending_review_records'],0)
        self.assertEqual(result['candidates'][0]['review_issues'],1)
        self.assertEqual(result['candidates'][0]['source_equivalence']['records'],result['coverage']['frozen_records'])
        self.assertEqual(result['qualification'],'four_dimensions_observed')

    def test_missing_facts_or_review_does_not_become_no_activity(self):
        result=preflight(self.month,[])
        self.assertFalse(result['ready_to_prepare']);self.assertGreater(result['coverage']['missing_fact_records'],0)
        result=preflight(self.month,[dict(self.entry,review=None)])
        self.assertFalse(result['ready_to_prepare']);self.assertGreater(result['coverage']['pending_review_records'],0)

    def test_duplicate_sources_or_review_for_another_candidate_are_rejected(self):
        with self.assertRaisesRegex(ValueError,'重复覆盖'):preflight(self.month,[self.entry,self.entry])
        review=self.root/'field-review/submitted.json';value=json.loads(review.read_text());value['candidate_sha256']='other'
        review.write_text(json.dumps(value))
        with self.assertRaisesRegex(ValueError,'没有绑定当前候选'):preflight(self.month,[self.entry])


if __name__=='__main__':unittest.main()
