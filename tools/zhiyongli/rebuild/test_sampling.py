"""抽样保持真实周期、来源和稳定选择；不把片段数量或重复文本当作表现。"""
import json
import unittest

from . import test_evidence as fixtures
from .evidence import Evidence,freeze_period
from .sampling import prepare,choose_windows,control_navigation_hint


def group(number,*,body=None,count=1):
    return dict(request_row=number,event_ids=['event-'+str(number)],inputs=[dict(
        event_id=str(number)+'-'+str(i),body_sha256=body or 'body-'+str(number),chars=40,control_hint=False) for i in range(count)])


class SamplingTests(unittest.TestCase):
    def test_control_wrappers_do_not_displace_business_inputs(self):
        control=group(1);control['inputs'][0]['control_hint']=True
        business=group(2)
        result=choose_windows({('control','2026-11-02'):[control],('business','2026-11-02'):[business]},
            window_limit=1,input_limit=4,seed='fixed',monthly=True)
        self.assertEqual(result[0]['bucket'][0],'business')
        self.assertTrue(control_navigation_hint('Generate the session title from this JSON array of human messages:'))
        self.assertFalse(control_navigation_hint('请修复会话标题生成逻辑'))
        self.assertTrue(control_navigation_hint('Team message from lead:请核对实现'))
        self.assertTrue(control_navigation_hint('assistant: 工具调用ops_grep'))
        self.assertEqual(len(choose_windows({('control','2026-11-02'):[control]},
            window_limit=1,input_limit=4,seed='fixed',monthly=True)),1)

    def test_month_spreads_across_weeks_and_does_not_repeat_same_payload(self):
        buckets={('a','2026-11-02'):[group(1)],('b','2026-11-03'):[group(2)],
                 ('c','2026-11-09'):[group(3)],('d','2026-11-16'):[group(4)],
                 ('e','2026-11-23'):[group(5,body='body-1')]}
        result=choose_windows(buckets,window_limit=4,input_limit=4,seed='fixed',monthly=True)
        self.assertEqual(len(result),4)
        self.assertEqual(len({row['signature'] for row in result}),4)
        self.assertIn('2026-11-09',[row['date'] for row in result])
        self.assertIn('2026-11-16',[row['date'] for row in result])
        self.assertEqual(result,choose_windows(buckets,window_limit=4,input_limit=4,seed='fixed',monthly=True))

    def test_context_stays_with_bounded_inputs_and_oversized_request_is_not_split(self):
        groups=[group(i) for i in range(1,8)]
        groups.insert(1,dict(request_row=11,event_ids=['tool-context'],inputs=[]))
        result=choose_windows({('session','2026-11-02'):groups},window_limit=2,input_limit=4,seed='fixed',monthly=False)
        self.assertEqual(len(result),1);self.assertLessEqual(result[0]['inputs'],4)
        self.assertFalse(choose_windows({('x','2026-11-02'):[group(1,count=5)]},window_limit=2,input_limit=4,seed='fixed',monthly=False))

    def test_sample_keeps_original_period_and_source_provenance_and_cannot_reselect(self):
        fixtures.EvidenceTests.setUp(self)
        try:
            population=self.root/'population'
            freeze_period(self.root/'timeline.sqlite',self.root/'source.sqlite',population,'fixture',
                '2026-11-02T00:00:00+08:00','2026-11-09T00:00:00+08:00',[179,230])
            output=self.root/'sample';value=prepare(population,output)
            original=json.loads((population/'manifest.json').read_text())
            self.assertEqual(value['period'],original['period'])
            self.assertEqual(value['sampling']['population_records'],len(original['records']))
            self.assertEqual(value['sampling']['selected_candidate_inputs'],1)
            self.assertEqual(value['records'],original['records'])
            e=Evidence(output)
            try:self.assertEqual(e.read('r1')['spans'][0]['text'],'只检查，不修改')
            finally:e.close()
            with self.assertRaisesRegex(ValueError,'不能自动重选'):prepare(population,output)
        finally:fixtures.EvidenceTests.tearDown(self)


if __name__=='__main__':unittest.main()
