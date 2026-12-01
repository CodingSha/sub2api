"""同证据的月度复用不发送模型，材料变动和未核清父执行不能复用。"""
import json
import unittest

from . import test_period as fixtures
from .evidence import freeze_period
from .period import dispatch,prepare
from .period_reuse import prepare as reuse,verify
from .report import build
from .rules import REFERENCE,rubric
from .timeline import digest


class PeriodReuseTests(unittest.TestCase):
    def setUp(self):
        fixtures.PeriodTests.setUp(self)
        for definition in rubric(REFERENCE)['items']:
            dispatch(self.period,'item',dict(item=fixtures.PeriodTests.item(self,definition['item_code'],80 if definition['item_code']=='P1' else None)))
        dispatch(self.period,'finish',dict(summary='本期只观察到明确检查要求',limitations=[]))
        for name in ('run-state.json','request-1.json','response-1.json'):
            (self.period/name).write_bytes((self.root/'scope'/name).read_bytes())
        (self.period/'implementation-manifest.json').write_text('{"files":{"fixture":"fixture"}}')
        self.month=self.root/'month'
        freeze_period(self.root/'timeline.sqlite',self.root/'source.sqlite',self.month,'fixture',
            '2026-11-01T00:00:00+08:00','2026-12-01T00:00:00+08:00',[179,230])
        prepare(self.month,[self.root/'scope'],REFERENCE,source_complete=True,monthly_whole_evidence=True)

    def ref(self,*args,**kwargs):return fixtures.PeriodTests.ref(self,*args,**kwargs)
    def tearDown(self):fixtures.PeriodTests.tearDown(self)

    def test_reuse_preserves_judgments_and_real_citations_without_native_requests(self):
        ledger=reuse(self.period,self.month)
        self.assertEqual(ledger['native_state'],'reused');self.assertEqual(ledger['completed_requests'],0)
        self.assertFalse((self.month/'run-state.json').exists())
        old=json.loads((self.period/'submitted.json').read_text());new=json.loads((self.month/'submitted.json').read_text())
        self.assertEqual(old['items'],new['items'])
        self.assertIsNone(new['calculation']['rating'])
        report=build(self.month)
        self.assertEqual(report['period']['start'][:10],'2026-11-01')
        cited=report['citations'][report['items'][0]['assessments'][0]['support'][0]]
        self.assertEqual(cited['quote'],'只检查')
        self.assertEqual(report['reuse']['new_model_requests'],0)

    def test_changed_material_and_unknown_parent_request_are_rejected(self):
        packet=self.month/'period-packet.json';original=packet.read_text();value=json.loads(original)
        value['tasks'][0]['goal']='新的目标';packet.write_text(json.dumps(value))
        (self.month/'period-packet-sha.json').write_text(json.dumps(dict(sha256=digest(value))))
        with self.assertRaisesRegex(ValueError,'事实或复查已变化'):reuse(self.period,self.month)
        packet.write_text(original);(self.month/'period-packet-sha.json').write_text(json.dumps(dict(sha256=digest(json.loads(original)))))
        (self.period/'response-1.json').unlink()
        with self.assertRaisesRegex(ValueError,'回执核清'):reuse(self.period,self.month)

    def test_existing_execution_and_parent_edits_cannot_be_hidden(self):
        (self.month/'run-state.json').write_text('{"state":"needs_receipt_review"}')
        with self.assertRaisesRegex(ValueError,'已有执行'):reuse(self.period,self.month)
        (self.month/'run-state.json').unlink();reuse(self.period,self.month)
        with (self.period/'submitted.json').open('a') as stream:stream.write(' ')
        with self.assertRaisesRegex(ValueError,'复用依据'):verify(self.month)

    def test_native_state_added_after_reuse_cannot_hide_an_unknown_request(self):
        from .execution import audit
        reuse(self.period,self.month)
        (self.month/'run-state.json').write_text('{"state":"needs_receipt_review"}')
        with self.assertRaisesRegex(ValueError,'不能忽略其请求状态'):audit(self.month)

    def test_known_necessary_gap_requires_month_end_disposition(self):
        path=self.period/'submitted.json';value=json.loads(path.read_text())
        value['items'][0].update(score=40,necessary_gap=True)
        path.write_text(json.dumps(value))
        validation=json.loads((self.period/'validation.json').read_text());validation['candidate_sha256']=digest(value)
        (self.period/'validation.json').write_text(json.dumps(validation))
        with self.assertRaisesRegex(ValueError,'须先核对月末处置'):reuse(self.period,self.month)


if __name__=='__main__':unittest.main()
