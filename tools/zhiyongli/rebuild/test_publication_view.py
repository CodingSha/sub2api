"""公开总览不能混入评审Agent操作，发布投影不得改动评分和证据。"""
import copy
import unittest

from . import test_task_quality as fixtures
from .publication_view import publication_report
from .timeline import digest


class PublicationViewTests(unittest.TestCase):
    def setUp(self):
        self.fixture=fixtures.QualityAgentTests();self.fixture.setUp();self.report=self.fixture.report()

    def tearDown(self):self.fixture.tearDown()

    def test_publication_uses_verified_counts_and_preserves_original(self):
        self.report['summary']='本轮续跑，remaining已清零，旧任务已采纳全部结果'
        self.report['sha256']=digest({k:v for k,v in self.report.items() if k!='sha256'})
        before=copy.deepcopy(self.report);result=publication_report(self.report)
        self.assertNotIn('remaining',result['summary']);self.assertNotIn('续跑',result['summary'])
        self.assertIn('21条具体质量判断',result['summary'])
        for key in ['calculation','items','tasks','citations','execution_proof']:
            self.assertEqual(result.get(key),before.get(key))
        self.assertEqual(self.report,before)
        self.assertEqual(result['publication_view']['parent_report_sha256'],before['sha256'])
        self.assertIs(publication_report(result),result)

    def test_rejects_modified_report_before_resealing(self):
        self.report['summary']='未经签署的改写'
        with self.assertRaisesRegex(ValueError,'摘要不符'):publication_report(self.report)


if __name__=='__main__':unittest.main()
