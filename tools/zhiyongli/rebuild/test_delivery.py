"""交付只按评分相关争议阻断；接口恢复沿用已存结果，结果未知不能继续。"""
import json
from datetime import date
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock,patch

from . import test_period as fixtures
from .delivery import Delivery
from .inventory import save
from .period import dispatch,result_for
from .resume import prepare
from .timeline import digest


class DeliveryTests(unittest.TestCase):
    def test_preparation_stops_before_scoring_and_continues_without_repeating_facts(self):
        with TemporaryDirectory() as temp:
            delivery=Delivery.__new__(Delivery);delivery.root=Path(temp)
            delivery.timeline=Path(temp)/'timeline';delivery.source=Path(temp)/'source'
            delivery.runner=SimpleNamespace(repository=Path(temp),_run_command=Mock(),
                _probe_with_resume=Mock(side_effect=lambda path,contract:path))
            entry=dict(kind='week',user_id='1',key='20261123',start='2026-11-23',end='2026-11-30')
            def freeze(timeline,source,path,*args,**kwargs):
                path.mkdir();save(path/'manifest.json',{})
            def sample(population,path,**kwargs):
                path.mkdir();value=dict(case_id='fixed',sampling=dict(selected_candidate_inputs=1,windows=[{}]))
                save(path/'manifest.json',value);return value
            ledger=dict(cumulative_requests=1,unknown_requests=0,elapsed_seconds=1)
            with patch('tools.zhiyongli.rebuild.delivery.freeze_period',side_effect=freeze), \
                 patch('tools.zhiyongli.rebuild.delivery.prepare_sample',side_effect=sample) as selection, \
                 patch('tools.zhiyongli.rebuild.delivery.prepare_review'), \
                 patch('tools.zhiyongli.rebuild.delivery.prepare_period') as prepare, \
                 patch('tools.zhiyongli.rebuild.delivery.audit',return_value=ledger), \
                 patch('tools.zhiyongli.rebuild.delivery.build_report',return_value=dict(calculation=dict(status='observation_only'))):
                ready=delivery.run_entry(entry,prepare_only=True)
                self.assertEqual(ready['status'],'facts_ready')
                self.assertNotIn('calculation',ready)
                self.assertEqual(delivery.runner._probe_with_resume.call_count,2)
                self.assertEqual(delivery.run_entry(entry,prepare_only=True),ready)
                self.assertEqual(delivery.runner._probe_with_resume.call_count,2)
                # 模拟等待一天，累计耗时只增加活跃执行时间。
                status=Path(temp)/'week/user1/20261123/delivery-state.json'
                ready['started_at']-=86400;save(status,ready)
                report=delivery.run_entry(entry)
                self.assertEqual(report['status'],'report_ready')
                self.assertLess(report['elapsed_seconds'],10)
                self.assertEqual(delivery.runner._probe_with_resume.call_count,3)
                self.assertEqual(selection.call_count,1)
                self.assertEqual(prepare.call_count,2)
                self.assertEqual(prepare.call_args_list[0],prepare.call_args_list[1])

    def test_changed_prepared_source_is_rejected_before_model_call(self):
        with TemporaryDirectory() as temp:
            delivery=Delivery.__new__(Delivery);delivery.root=Path(temp)
            delivery.runner=SimpleNamespace(_probe_with_resume=Mock())
            delivery.failure_page=Mock()
            entry=dict(kind='week',user_id='1',key='20261123')
            directory=Path(temp)/'week/user1/20261123';directory.mkdir(parents=True)
            save(directory/'delivery-state.json',dict(status='facts_ready',entry=entry,phase='fact_review',
                elapsed_seconds=5,phases=[dict(phase='facts',directory=str(directory/'facts')),
                    dict(phase='fact_review',directory=str(directory/'fact-review'))]))
            with patch('tools.zhiyongli.rebuild.delivery.prepare_period',side_effect=ValueError('冻结范围已发生修订')):
                result=delivery.run_entry(entry)
            self.assertEqual(result['status'],'needs_attention')
            self.assertIn('修订',result['reason'])
            self.assertNotIn('calculation',result)
            delivery.runner._probe_with_resume.assert_not_called()

    def test_monthly_cycle_uses_requested_month_and_crosses_year_boundary(self):
        runner=Delivery.__new__(Delivery);runner.queue=[dict(user_id='2'),dict(user_id='1')]
        runner.month_start=date(2026,12,1)
        rows=runner.entries('month')
        self.assertEqual([row['user_id'] for row in rows],['1','2'])
        self.assertEqual({(row['key'],row['start'],row['end']) for row in rows},{('202612','2026-12-01','2027-01-01')})
        runner.month_start=date(2028,2,1)
        self.assertEqual(runner.entries('month')[0]['end'],'2028-03-01')

    def ref(self,*args,**kwargs):return fixtures.PeriodTests.ref(self,*args,**kwargs)

    def test_narrative_issue_does_not_block_uncontested_sample_scores(self):
        codes=['P1','P2','M1','M2','J1','J2','E1','E2']
        items=[dict(item_code=code,state='scored',score=80,necessary_gap=False,blocking=False) for code in codes]
        value=dict(coverage=dict(source_complete=True,all_facts_ready=True,sampling=dict(version='sampling')),
                   quality_issues=[dict(section='outcome',issues=['wording'])],rubric=dict(items=[dict(item_code=code) for code in codes]))
        self.assertEqual(result_for(None,value,items)['score'],'80.0')
        items[0].update(state='needs_review',score=None,blocking=True)
        self.assertEqual(result_for(None,value,items)['status'],'data_pending')

    def test_explicit_interface_recovery_preserves_staged_item_and_rejects_unknown(self):
        fixtures.PeriodTests.setUp(self)
        try:
            item=dict(item_code='P1',state='unobservable',score=None,necessary_gap=False,blocking=False,
                      summary='本项依据不足',band_reason='未观察到决定性行为',adjacent_band_reason=None,
                      behavior_ids=[],linked_items=[],limitations=[])
            dispatch(self.period,'item',dict(item=item))
            packet=json.loads((self.period/'period-packet.json').read_text());packet['coverage']['sampling']=dict(version='sampling')
            save(self.period/'period-packet.json',packet);save(self.period/'period-packet-sha.json',dict(sha256=digest(packet)))
            save(self.period/'run-state.json',dict(runtime='pi',model='deepseek-v4.1-flash-local',phase='period_judgment',state='needs_review',requests=1,request_limit=28))
            save(self.period/'request-1.json',dict(payload=dict(model='deepseek-v4.1-flash-local',reasoning_effort='high')))
            save(self.period/'response-1.json',dict(stopReason='toolUse'))
            save(self.period/'implementation-manifest.json',dict(files={}))
            save(self.period/'review-required.json',dict(reason='所引用事实仍有事实、主体或范围争议，只能保留未决'))
            with self.assertRaisesRegex(ValueError,'业务待复核'):prepare(self.period,self.root/'ordinary','不能自动恢复')
            note=prepare(self.period,self.root/'repair','修复选项接口',contract_repair=True)
            self.assertEqual(note['cumulative_requests'],1)
            self.assertEqual((self.period/'period-staged.json').read_bytes(),(self.root/'repair/period-staged.json').read_bytes())
            (self.period/'response-1.json').unlink()
            with self.assertRaisesRegex(ValueError,'未核清'):prepare(self.period,self.root/'unknown','不能重发未知请求',contract_repair=True)
        finally:fixtures.PeriodTests.tearDown(self)


if __name__=='__main__':unittest.main()
