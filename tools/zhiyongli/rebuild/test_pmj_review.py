"""验证证据输入、最高等级证明及E不变等业务边界。"""
import json
from pathlib import Path
import tempfile
import unittest

from .inventory import save
from .pmj_review import finish, packet
from .timeline import digest


class PMJReviewTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.directory = self.root / 'candidate'
        self.directory.mkdir()
        quote = '本人核对关键要求后发现错误并推动修正，后续检查确认已经解决。'
        citation = dict(id='c1', record_id='r1', protocol_role='user', kind='text',
                        attribution='person_instruction', context=dict(text=quote, start=0),
                        proof=dict(body_sha256=digest(quote)))
        items = [dict(item_code=code, name=code, score=80, assessments=[
            dict(task_id='t1', support=['c1'], counter=[])]) for code in ('P1', 'P2', 'M1', 'M2', 'J1', 'J2')]
        self.parent = dict(items=items + [dict(item_code='E1', score=85), dict(item_code='E2', score=85)],
                           tasks=[dict(id='t1', title='核对关键要求', goal='处理已发现问题', outcome='检查结果已返回')],
                           citations={'c1': citation}, coverage=dict(source_complete=True),
                           calculation=dict(score='85.0', dimensions=[dict(code=code, exact='85', score='85.0', scored_items=2, necessary_gap=False) for code in 'PMJE']),
                           period=dict(start='2026-11-23', end='2026-11-30'), rule=dict(rule_id='original'))
        self.parent['sha256'] = digest(self.parent)
        source = self.root / 'source.json'
        save(source, self.parent)
        save(self.directory / 'quality-input.json', dict(report=str(source), sha256=digest(self.parent),
             comparison_report=str(source), comparison_sha256=digest(self.parent)))
        value = packet(self.directory)
        save(self.directory / 'request-1.json', dict(payload=dict(messages=[dict(role='user', content=[dict(type='text', text=json.dumps(value))])])))
        self.args = dict(observations=[dict(check, state='scored', level=3, reason='当前有据要求得到充分相称处理',
            refs=['c1'], evidence_state='sufficient', evidence_note='已保存本人原句', limitations=[],
            responsibility=None, excellence=None) for check in value['checks']])

    def tearDown(self):
        self.temp.cleanup()

    def test_real_json_input_normalization_and_e_preservation(self):
        finish(self.directory, self.args)
        report = json.loads((self.directory / 'report.json').read_text())
        self.assertEqual(report['items'][6:], self.parent['items'][6:])
        self.assertEqual(report['citations'], self.parent['citations'])
        self.assertEqual(report['items'][0]['score'], 85)
        self.assertNotIn('2个质量判据', report['items'][0]['summary'])

    def test_missing_request_receipt_cannot_be_claimed_as_read(self):
        (self.directory / 'request-1.json').unlink()
        with self.assertRaisesRegex(ValueError, '实际模型输入'):
            finish(self.directory, self.args)

    def test_highest_grade_requires_independent_improvement_proof(self):
        self.args['observations'][0]['level'] = 4
        with self.assertRaisesRegex(ValueError, '突出改善证明'):
            finish(self.directory, self.args)

    def test_same_gain_cannot_support_two_highest_grades(self):
        for row in self.args['observations'][:2]:
            row.update(level=4, excellence=dict(baseline='常规做法只检查表面要求', baseline_refs=['c1'],
                improvement='识别并消除了关键错误', why_exceptional='改变了实际处置和结果', source_id='c1',
                quote=self.parent['citations']['c1']['context']['text']))
        with self.assertRaisesRegex(ValueError, '重复支撑'):
            finish(self.directory, self.args)

    def test_unobservable_is_not_zero_or_two_scored_items(self):
        self.args['observations'][1].update(state='unobservable', level=None, evidence_state='insufficient')
        finish(self.directory, self.args)
        report = json.loads((self.directory / 'report.json').read_text())
        self.assertIsNone(report['items'][1]['score'])
        self.assertEqual(report['calculation']['dimensions'][0]['scored_items'], 1)
        self.assertEqual(report['calculation']['dimensions'][0]['score'], '85.0')
