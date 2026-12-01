"""新流程报告到现有导入包的边界测试。"""
import copy
import unittest

from .backend_bundle import convert


def report(period_end='2026-11-23'):
    return {
        'version': 'zhiyongli-process-report-20261128.2',
        'status': 'research_candidate',
        'model': 'deepseek-v4.1-flash-local',
        'period': {'start': '2026-11-16T00:00:00+08:00', 'end': period_end + 'T00:00:00+08:00', 'scope_kind': 'study_batch', 'timestamp_basis': 'audit_capture'},
        'summary': '研究候选',
        'calculation': {'status': 'scored', 'exact': '70', 'score': '70.0', 'rating': None, 'dimensions': [{'code': code, 'exact': '70', 'score': '70.0', 'scored_items': 1, 'necessary_gap': False} for code in 'PMJE']},
        'rule': {'rule_id': 'pmje8-observed-scope-20261128.5'},
        'items': [{'item_code': 'P1', 'name': '目标与边界', 'state': 'scored', 'score': 70, 'summary': '有据', 'criterion': '目标可核', 'necessary_gap': False, 'limitations': []}],
        'tasks': [{'id': 't1'}], 'citations': {}, 'coverage': {}, 'limitations': [], 'source': {'case_id': 'a' * 64}, 'sha256': 'b' * 64,
    }


class BackendBundleTest(unittest.TestCase):
    def test_preserves_report_and_builds_week_envelope(self):
        original = report()
        before = copy.deepcopy(original)
        value = convert(original, user_email='person@example.test')
        self.assertEqual(value['period_type'], 'week')
        self.assertEqual(value['period_start'], '2026-11-16')
        self.assertEqual(value['process_report']['source']['case_id'], 'a' * 64)
        self.assertEqual(value['items'][0]['item_code'], 'P1')
        self.assertEqual(original, before)
        self.assertEqual(value['process_report'], before)

    def test_projects_only_backend_dimension_fields_and_preserves_missing_scores(self):
        original = report()
        original['calculation']['dimensions'][2].update(exact=None, score=None, scored_items=0)
        value = convert(original, user_email='person@example.test')
        for row in value['dimensions']:
            self.assertEqual(set(row), {'code', 'name', 'exact', 'score'})
        self.assertEqual(value['dimensions'][2], dict(code='J', name='判断核验', exact=None, score=None))
        self.assertEqual(value['process_report']['calculation']['dimensions'][2]['scored_items'], 0)

    def test_rejects_repeated_or_unknown_dimension_codes(self):
        original = report()
        original['calculation']['dimensions'][3]['code'] = 'J'
        with self.assertRaisesRegex(ValueError, 'PMJE'):
            convert(original, user_email='person@example.test')

    def test_rejects_non_complete_period(self):
        with self.assertRaisesRegex(ValueError, '完整周或自然月'):
            convert(report('2026-11-22'), user_email='person@example.test')

    def test_aggregation_version_comes_from_calculation_and_legacy_gap_is_explicit(self):
        original=report();original['calculation']['version']='pmje-month-whole-evidence-20261129.1'
        value=convert(original,user_email='person@example.test')
        self.assertEqual(value['policy_versions']['aggregation'],'pmje-month-whole-evidence-20261129.1')
        self.assertNotEqual(value['policy_versions']['aggregation'],value['policy_versions']['rules'])
        del original['calculation']['version']
        self.assertEqual(convert(original,user_email='person@example.test')['policy_versions']['aggregation'],'unversioned_research_calculation')


if __name__ == '__main__':
    unittest.main()
