"""准备批次覆盖月底跨周、夜间窗口及封口，不每天复制整月。"""
from datetime import date,datetime,timezone,timedelta
import unittest
from .preparation_cadence import due_round

class CadenceTests(unittest.TestCase):
    def test_weekly_three_preparation_rounds(self):
        tz=timezone(timedelta(hours=8));start=date(2026,11,23);end=date(2026,11,30)
        for stamp,wanted in [('2026-11-23T22:59',None),('2026-11-23T23:00',1),('2026-11-24T22:59',1),('2026-11-24T23:00',1),
            ('2026-11-25T08:59',1),('2026-11-27T23:00',2),('2026-11-28T23:00',2),('2026-11-29T18:00',3),
            ('2026-11-30T00:00',None)]:
            self.assertEqual(due_round('week',start,end,datetime.fromisoformat(stamp).replace(tzinfo=tz)),wanted,stamp)

    def test_monthly_preparation_starts_on_the_last_available_saturday(self):
        tz=timezone(timedelta(hours=8))
        for start,end,saturday in [(date(2026,11,1),date(2026,12,1),date(2026,11,28)),
            (date(2026,12,1),date(2027,1,1),date(2026,12,26)),(date(2026,9,1),date(2026,10,1),date(2026,9,26))]:
            at=datetime.combine(saturday,datetime.min.time(),tzinfo=tz)
            self.assertIsNone(due_round('month',start,end,at-timedelta(seconds=1)))
            self.assertEqual(due_round('month',start,end,at),1)
            self.assertEqual(due_round('month',start,end,datetime.combine(end,datetime.min.time(),tzinfo=tz)-timedelta(seconds=1)),2)
            self.assertIsNone(due_round('month',start,end,datetime.combine(end,datetime.min.time(),tzinfo=tz)))

    def test_final_month_refresh_respects_weekday_and_weekend_windows(self):
        tz=timezone(timedelta(hours=8))
        for start,end,stamp in [(date(2026,11,1),date(2026,12,1),'2026-11-30T23:00'),
            (date(2026,5,1),date(2026,6,1),'2026-05-31T18:00'),
            (date(2026,10,1),date(2026,11,1),'2026-10-31T18:00')]:
            at=datetime.fromisoformat(stamp).replace(tzinfo=tz)
            self.assertEqual(due_round('month',start,end,at-timedelta(seconds=1)),1)
            self.assertEqual(due_round('month',start,end,at),2)

if __name__=='__main__':unittest.main()
