"""发布修订保留原件和分数，拒绝替无用户依据的案例补证。"""
import copy
import tempfile
import unittest
from pathlib import Path

from .publication_repair import publication_report
from .production_worker import publication_target
from .test_backend_bundle import report
from .timeline import digest
from .inventory import save
from .backend_bundle import convert


class PublicationRepairTests(unittest.TestCase):
    def fixture(self):
        value = report()
        value['citations'] = {
            'u': dict(protocol_role='user', kind='text', context=dict(text='本人要求')),
            't': dict(protocol_role='tool', kind='tool_result', context=dict(text='结果\x00正文'),
                      proof=dict(body_sha256='a' * 64, start=0, end=5)),
        }
        value['items'][0]['efficiency_cases'] = [dict(id='case', trigger_refs=['u', 't'], execution_refs=['t'])]
        value['sha256'] = digest({k: v for k, v in value.items() if k != 'sha256'})
        return value

    def test_mixed_fact_keeps_personal_trigger_and_tool_execution(self):
        value = self.fixture(); before = copy.deepcopy(value)
        fixed = publication_report(value)
        self.assertEqual(value, before)
        self.assertEqual(fixed['items'][0]['efficiency_cases'][0]['trigger_refs'], ['u'])
        self.assertEqual(fixed['items'][0]['efficiency_cases'][0]['execution_refs'], ['t'])
        self.assertEqual(fixed['calculation'], before['calculation'])
        self.assertEqual(fixed['citations']['t']['context']['text'], '结果␀正文')
        self.assertEqual(fixed['citations']['t']['proof'], before['citations']['t']['proof'])
        self.assertEqual(len(fixed['citations']['t']['context']['text']), len(before['citations']['t']['context']['text']))
        self.assertEqual(fixed['publication_repairs']['source_report_sha256'], before['sha256'])
        self.assertEqual(fixed['sha256'], digest({k: v for k, v in fixed.items() if k != 'sha256'}))
        self.assertIs(publication_report(fixed), fixed)

    def test_tool_only_trigger_and_corrupted_original_are_rejected(self):
        value = self.fixture(); value['items'][0]['efficiency_cases'][0]['trigger_refs'] = ['t']
        with self.assertRaisesRegex(ValueError, '本人依据'): publication_report(value)
        value = self.fixture(); value['sha256'] = '0' * 64
        with self.assertRaisesRegex(ValueError, '摘要不符'): publication_report(value)

    def test_recovery_exports_new_bound_bundle_without_rewriting_original(self):
        value = self.fixture()
        bundle = dict(schema_version=1, source_name='test', reports=[convert(report(), user_email='p@example.test')])
        bundle['reports'][0]['process_report'] = value
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder); save(root / 'import-bundle.json', bundle)
            before = (root / 'import-bundle.json').read_bytes()
            target, fixed = publication_target(root, bundle)
            self.assertEqual(target, root / 'publication-repair-v1')
            self.assertEqual((root / 'import-bundle.json').read_bytes(), before)
            self.assertEqual(fixed['reports'][0]['score'], bundle['reports'][0]['score'])
            self.assertEqual(publication_target(root, bundle), (target, fixed))
            save(root / 'import.json', dict(id=1))
            with self.assertRaisesRegex(ValueError, '正式复评'): publication_target(root, bundle)


if __name__ == '__main__': unittest.main()
