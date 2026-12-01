"""用途路由只证明输入文本用途，不能越过来源范围、跳过读取或变成绩。"""
import json
import unittest

from . import test_evidence as fixtures
from .evidence import freeze_records
from .routing import prepare,dispatch,allowed_purposes


class RoutingTests(unittest.TestCase):
    def test_declared_operation_constrains_payload_topic_without_claiming_person(self):
        self.assertEqual(set(allowed_purposes([dict(purpose='assessment_payload')])),
                         {'assessment_payload','mixed','unresolved'})
        self.assertEqual(allowed_purposes([dict(purpose='assessment_payload'),dict(purpose='automation_control')]),
                         ['mixed','unresolved'])
        self.assertIn('business_request',allowed_purposes([dict(purpose='unresolved')]))

    def setUp(self):
        fixtures.EvidenceTests.setUp(self)
        self.route=self.root/'route'
        freeze_records(self.root/'timeline.sqlite',self.route,'fixture',[self.evidence.aliases['r1']])
        prepare(self.route)

    def tearDown(self):fixtures.EvidenceTests.tearDown(self)

    def submission(self):
        return dict(items=[dict(input_id='r1',purpose='business_request',reason='对当前检查任务限定允许的动作',
                     refs=[dict(event_id='r1',span_id='L1')])],limitations=['协议角色不证明真人发起'])

    def test_unread_text_cannot_support_purpose_classification(self):
        with self.assertRaises(ValueError):dispatch(self.route,'finish',self.submission())

    def test_purpose_result_preserves_source_but_does_not_claim_person_or_grade(self):
        dispatch(self.route,'read',{})
        result=dispatch(self.route,'finish',self.submission())
        self.assertFalse(result['formal_assessment'])
        value=json.loads((self.route/'submitted.json').read_text())
        self.assertEqual(value['items'][0]['proofs'][0]['quote'],'只检查，不修改')
        self.assertNotIn('input_attributions',value);self.assertNotIn('score',value)
        self.assertIn('不证明本人归属',value['limitation'])

    def test_duplicate_targets_are_rejected(self):
        dispatch(self.route,'read',{});value=self.submission();value['items']*=2
        with self.assertRaisesRegex(ValueError,'重复'):
            dispatch(self.route,'finish',value)

    def test_saved_route_cannot_be_overwritten_and_finishes_without_resending(self):
        dispatch(self.route,'read',{});row=self.submission()['items'][0]
        result=dispatch(self.route,'save',row)
        self.assertEqual(result['remaining'],[])
        original=(self.route/'routing-staged.json').read_bytes()
        with self.assertRaisesRegex(ValueError,'不能覆盖'):
            dispatch(self.route,'save',dict(row,purpose='unresolved',reason='重新改写'))
        self.assertEqual((self.route/'routing-staged.json').read_bytes(),original)
        dispatch(self.route,'finish_saved',dict(limitations=['来源用途不是本人归属']))
        saved=json.loads((self.route/'submitted.json').read_text())
        self.assertEqual(saved['items'][0]['purpose'],'business_request')

    def test_reference_bound_matches_small_route_contract(self):
        dispatch(self.route,'read',{});row=self.submission()['items'][0];row['refs']*=3
        with self.assertRaisesRegex(ValueError,'数组超出范围'):dispatch(self.route,'save',row)
        self.assertFalse((self.route/'routing-staged.json').exists())

    def test_explicit_selection_cannot_cross_user(self):
        with self.assertRaisesRegex(ValueError,'跨人'):
            freeze_records(self.root/'timeline.sqlite',self.root/'other-person','another',[self.evidence.aliases['r1']])


if __name__=='__main__':unittest.main()
