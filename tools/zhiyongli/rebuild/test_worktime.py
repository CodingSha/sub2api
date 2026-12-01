"""实际日历、日内边界、历史重传与冻结身份的定向回归。"""
import base64
from datetime import date,datetime,timedelta
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from .worktime import TZ,calendar,contract,contains,working_dates,ready_at,deadline
from .preparation_cadence import due_round
from .stream_source import build_index
from .timeline import build
from .evidence import Evidence,freeze_period

class WorktimeTests(unittest.TestCase):
    def test_boundaries_and_utc(self):
        scope=contract('2026-11-30','2026-12-07')
        for stamp,want in [('2026-11-30T07:59:59+08:00',False),('2026-11-30T08:00:00+08:00',True),
            ('2026-11-30T09:59:59Z',True),('2026-11-30T10:00:00Z',False),('2026-12-05T09:00:00+08:00',False)]:
            self.assertEqual(contains(scope,datetime.fromisoformat(stamp.replace('Z','+00:00')).timestamp()),want,stamp)

    def test_holiday_and_makeup(self):
        self.assertEqual([str(d) for d in working_dates(date(2026,10,5),date(2026,10,12))],['2026-10-08','2026-10-09','2026-10-10'])
        self.assertEqual(working_dates(date(2026,2,16),date(2026,2,23)),[])
        self.assertEqual(deadline(date(2026,10,5)).isoformat(),'2026-10-08T08:00:00+08:00')
        self.assertEqual(deadline(date(2026,2,16)).isoformat(),'2026-02-24T08:00:00+08:00')

    def test_weekly_rounds_and_finalization(self):
        a,b=date(2026,10,5),date(2026,10,12)
        for stamp,want in [('2026-10-05T23:00',None),('2026-10-08T22:59',None),('2026-10-08T23:00',1),
            ('2026-10-09T23:00',2),('2026-10-10T23:00',3),('2026-10-11T23:00',3)]:
            self.assertEqual(due_round('week',a,b,datetime.fromisoformat(stamp).replace(tzinfo=TZ),worktime=True),want)
        self.assertEqual(ready_at(a,b).isoformat(),'2026-10-10T23:00:00+08:00')
        self.assertIsNone(ready_at(date(2026,2,16),date(2026,2,23)))
        self.assertEqual(deadline(date(2026,12,7)).isoformat(),'2026-12-07T08:00:00+08:00')
        self.assertEqual(deadline(date(2027,1,1)).isoformat(),'2027-01-04T08:00:00+08:00')
        with self.assertRaisesRegex(ValueError,'未配置该年份'):deadline(date(2028,1,1))

    def test_cross_year_week_and_sunday_makeup(self):
        self.assertEqual([str(d) for d in working_dates(date(2026,12,28),date(2027,1,4))],['2026-12-28','2026-12-29','2026-12-30','2026-12-31'])
        self.assertEqual(deadline(date(2027,1,4)).isoformat(),'2027-01-04T08:00:00+08:00')
        self.assertTrue(calendar()[0].working(date(2027,1,31)))
        self.assertFalse(calendar()[0].working(date(2027,2,12)))
        self.assertTrue(calendar()[0].working(date(2027,2,14)))

    def test_month_uses_same_scope_and_last_workday(self):
        self.assertEqual(contract('2026-11-30','2026-12-07')['calendar_sha256'],contract('2026-12-01','2027-01-01')['calendar_sha256'])
        at=datetime(2026,12,31,23,tzinfo=TZ)
        self.assertEqual(due_round('month',date(2026,12,1),date(2027,1,1),at,worktime=True),2)
        self.assertEqual(ready_at(date(2026,12,1),date(2027,1,1)).isoformat(),'2027-01-01T00:00:00+08:00')

    def test_only_worktime_and_latest_new_input_become_behavior(self):
        with tempfile.TemporaryDirectory() as name:
            root=Path(name);origin=root/'raw';origin.mkdir();lines=[]
            fields=['1','req1','session','1','scope','fixture','fixture@example.invalid',
                '1','fixture','1','fixture','openai','/chat/completions','POST','model','200','','','f','f','1','127.0.0.1','fixture','2026-11-30 07:59:59+08']
            examples=[('2026-11-30 07:59:59+08',[dict(role='user',content='早上历史输入')]),
                ('2026-11-30 08:00:00+08',[dict(role='user',content='早上历史输入'),dict(role='assistant',content='旧反馈'),dict(role='user',content='当前目标')]),
                ('2026-11-30 08:01:00+08',[dict(role='user',content='当前目标'),dict(role='assistant',content='继续执行')]),
                ('2026-11-30 18:00:00+08',[dict(role='user',content='晚间不纳入')])]
            for i,(stamp,messages) in enumerate(examples):
                row=list(fields);row[0]=str(i+1);row[1]='req'+str(i+1);row[23]=stamp
                row[16]=base64.b64encode(json.dumps(dict(messages=messages),ensure_ascii=False).encode()).decode()
                row[17]=base64.b64encode('当前响应'.encode()).decode();lines.append('\t'.join(row))
            (origin/'fixture.tsv').write_text('\n'.join(lines)+'\n')
            source=root/'source.sqlite';timeline=root/'timeline.sqlite';result=root/'result.json'
            build_index(origin,source,result);build(source,timeline,result)
            args=(timeline,source,root/'scope','fixture','2026-11-30T00:00:00+08:00','2026-12-07T00:00:00+08:00',[999])
            scope=freeze_period(*args,worktime_scope=contract('2026-11-30','2026-12-07'))
            ev=Evidence(root/'scope')
            try:
                headers=[ev._header(ev._row(alias)) for alias in ev.aliases]
                self.assertEqual(sum(h['requires_input_attribution'] for h in headers),1)
                self.assertEqual(sum(h.get('context_only',False) for h in headers),3)
                self.assertTrue(all(contains(scope['period']['worktime_scope'],ev._row(alias)['at_epoch']) for alias in ev.aliases))
                self.assertTrue(all(h['occurred_at'] is None for h in headers))
            finally:ev.close()
            legacy=freeze_period(timeline,source,root/'old','fixture',args[4],args[5],[999])
            self.assertNotEqual(scope['case_id'],legacy['case_id'])

if __name__=='__main__':unittest.main()
