"""候选的独立复算投影不改原报告、不冒充正式类型。"""
from copy import deepcopy
import json
from pathlib import Path
import unittest

from .candidate_verify_bundle import bundle
from .rebuild.backend_bundle import convert
from .rebuild.timeline import digest


class CandidateVerifyBundleTests(unittest.TestCase):
    def fixture(self):
        source=Path(__file__).resolve().parents[2]/'backend/internal/zhiyongli/testdata/quality-process.json'
        report=json.loads(source.read_text())['process_report']
        version='zhiyongli-evidence-candidate-20261207.27'
        report.update(version=version,status='research_candidate',candidate_protocol=dict(version=version,production_import_allowed=False))
        report['rule']['rule_id']=version
        report.pop('sha256');report['sha256']=digest(report)
        return report

    def test_projection_keeps_original_judgments_and_candidate_identity(self):
        report=self.fixture();original=deepcopy(report)
        result=bundle(report,user_email='fixture@example.invalid')['reports'][0]
        self.assertEqual(report,original)
        self.assertEqual(result['process_report'],original)
        self.assertEqual(result['policy_versions']['scale'],report['version'])
        self.assertEqual(result['policy_versions']['rules'],report['version'])
        self.assertEqual(result['policy_versions']['rating'],'research_candidate')
        self.assertEqual(result['process_report']['items'],original['items'])

    def test_default_formal_export_still_rejects_candidate(self):
        with self.assertRaisesRegex(ValueError,'报告版本'):
            convert(self.fixture(),user_email='fixture@example.invalid')

    def test_altered_report_cannot_be_projected(self):
        report=self.fixture();report['calculation']['score']='99.9'
        with self.assertRaisesRegex(ValueError,'摘要完整'):
            bundle(report,user_email='fixture@example.invalid')

    def test_allowed_production_marker_cannot_enter_verification_projection(self):
        report=self.fixture();report['candidate_protocol']['production_import_allowed']=True
        report.pop('sha256');report['sha256']=digest(report)
        with self.assertRaisesRegex(ValueError,'禁止生产导入'):
            bundle(report,user_email='fixture@example.invalid')


if __name__=='__main__':unittest.main()
