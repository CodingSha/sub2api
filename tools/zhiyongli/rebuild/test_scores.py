"""验证缺维、真实零分、必要缺口优先、月内天数和未舍入评级边界。"""
from fractions import Fraction
import unittest

from .scores import display,monthly,monthly_assessment,rating,weekly


def item(code,score=None,state=None,gap=None,blocking=False):
    return dict(item_code=code,score=score,state=state or ('scored' if score is not None else 'no_opportunity'),
                necessary_gap=(score is not None and score<=40) if gap is None else gap,blocking=blocking)


class ScoreTests(unittest.TestCase):
    def month_periods(self):
        dates=[('2026-11-01','2026-11-02'),('2026-11-02','2026-11-09'),('2026-11-09','2026-11-16'),
               ('2026-11-16','2026-11-23'),('2026-11-23','2026-11-30'),('2026-11-30','2026-12-01')]
        return [dict(start=a,end=b,source_complete=True,items=[item(k+'1',80) for k in 'PMJE']) for a,b in dates]

    def test_missing_dimensions_do_not_contribute_zero_or_reweight(self):
        result=weekly([item('P1',80),item('M1'),item('J1'),item('E1')],source_complete=True)
        self.assertIsNone(result['score'])
        self.assertEqual(result['dimensions'][0]['score'],'80.0')
        self.assertEqual(result['status'],'observation_only')

    def test_true_zero_and_necessary_gap_priority(self):
        result=weekly([item('P1',80),item('M1',80),item('J1',0),item('J2',100),item('E1',80)],source_complete=True)
        self.assertEqual(result['score'],'56.0')
        self.assertEqual(result['dimensions'][2]['exact'],'0')

    def test_unknown_source_or_critical_pending_cannot_be_no_activity(self):
        items=[item(key+'1',80) for key in 'PMJE']
        for kwargs in [dict(source_complete=False),dict(source_complete=True,critical_pending=True)]:
            result=weekly(items,**kwargs)
            self.assertEqual(result['status'],'data_pending');self.assertIsNone(result['score'])

    def test_month_aggregates_items_by_calendar_days_and_requires_three_weeks(self):
        dates=[('2026-11-01','2026-11-02'),('2026-11-02','2026-11-09'),('2026-11-09','2026-11-16'),
               ('2026-11-16','2026-11-23'),('2026-11-23','2026-11-30'),('2026-11-30','2026-12-01')]
        periods=[dict(start=a,end=b,source_complete=True,items=[item(k+'1',70 if index==0 else 80) for k in 'PMJE'])
                 for index,(a,b) in enumerate(dates)]
        result=monthly(periods,'2026-11-01','2026-12-01',formal_week_ids=['2026-11-02','2026-11-09','2026-11-16'],gap_dispositions={})
        self.assertEqual(result['exact'],'239/3');self.assertEqual(result['score'],'79.7');self.assertEqual(result['rating'],'L3')
        self.assertEqual(result['items'][0]['covered_days'],30)
        unqualified=monthly(periods,'2026-11-01','2026-12-01',formal_week_ids=['2026-11-02','2026-11-09'],gap_dispositions={})
        self.assertIsNone(unqualified['score']);self.assertIsNone(unqualified['rating'])

    def test_rounded_ninety_does_not_invent_l5(self):
        value=Fraction(8999,100)
        self.assertEqual(display(value),'90.0');self.assertEqual(rating(value),'L4')

    def test_gap_needs_month_end_disposition_and_recovery_does_not_rewrite_week(self):
        periods=self.month_periods();periods[1]['items'][2]=item('J1',40)
        kwargs=dict(formal_week_ids=['2026-11-02','2026-11-09','2026-11-16'])
        pending=monthly(periods,'2026-11-01','2026-12-01',gap_dispositions={},**kwargs)
        self.assertEqual(pending['status'],'data_pending');self.assertIsNone(pending['score'])
        unresolved=monthly(periods,'2026-11-01','2026-12-01',gap_dispositions={
            '2026-11-02:J1':dict(status='unresolved',evidence_checked=True)},**kwargs)
        self.assertEqual(unresolved['score'],'68.0')
        recovered=monthly(periods,'2026-11-01','2026-12-01',gap_dispositions={
            '2026-11-02:J1':dict(status='recovered',evidence_checked=True,recovered_on='2026-11-16')},**kwargs)
        self.assertEqual(recovered['score'],'77.2')
        self.assertEqual(periods[1]['items'][2]['score'],40)

    def test_month_qualification_cannot_use_unrelated_or_duplicate_week_ids(self):
        for ids in [['2026-10-05','2026-10-12','2026-10-19'],['2026-11-02']*3]:
            with self.assertRaisesRegex(ValueError,'正式周ID'):
                monthly(self.month_periods(),'2026-11-01','2026-12-01',formal_week_ids=ids,gap_dispositions={})

    def test_whole_month_uses_four_dimensions_without_three_week_totals(self):
        items=[item(code+'1',80) for code in 'PMJE']
        result=monthly_assessment(items,'2026-11-01','2026-12-01',source_complete=True)
        self.assertEqual(result['score'],'80.0');self.assertEqual(result['rating'],'L4')
        self.assertFalse(result['qualification']['formal_week_gate'])
        self.assertEqual(result['qualification']['missing_dimensions'],[])
        items[2]=item('J1',state='unobservable')
        result=monthly_assessment(items,'2026-11-01','2026-12-01',source_complete=True)
        self.assertEqual(result['status'],'observation_only');self.assertIsNone(result['rating'])
        self.assertEqual(result['qualification']['missing_dimensions'],['J'])

    def test_month_pending_source_or_review_and_partial_dates_cannot_get_rating(self):
        items=[item(code+'1',80) for code in 'PMJE']
        for options in [dict(source_complete=False),dict(source_complete=True,critical_pending=True)]:
            result=monthly_assessment(items,'2026-11-01','2026-12-01',**options)
            self.assertEqual(result['status'],'data_pending');self.assertIsNone(result['score']);self.assertIsNone(result['rating'])
        with self.assertRaisesRegex(ValueError,'完整自然月'):
            monthly_assessment(items,'2026-11-16','2026-11-23',source_complete=True)


if __name__=='__main__':unittest.main()
