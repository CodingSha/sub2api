"""凭证只在发布副本隐藏；拒绝覆盖原证据和已接入报告。"""
import copy
import tempfile
from pathlib import Path
import unittest

from .backend_bundle import convert
from .inventory import save
from .privacy import publication_report,CREDENTIAL
from .production_worker import publication_target
from .test_backend_bundle import report
from .timeline import digest


class PublicationPrivacyTests(unittest.TestCase):
    def fixture(self):
        value=report()
        value['citations']={'c1':dict(context=dict(text='原文 token='+'testCredential_1234567890'+' 后文'),
                                    proof=dict(body_sha256='c'*64,start=0,end=100))}
        value['sha256']=digest({k:v for k,v in value.items() if k!='sha256'})
        return value

    def test_redaction_preserves_source_scores_positions_and_audit(self):
        value=self.fixture();before=copy.deepcopy(value);result=publication_report(value)
        self.assertEqual(value,before)
        self.assertEqual(result['calculation'],value['calculation'])
        self.assertEqual(result['citations']['c1']['proof'],value['citations']['c1']['proof'])
        self.assertIn('[凭证已隐藏]',result['citations']['c1']['context']['text'])
        self.assertEqual(result['publication_redactions']['source_report_sha256'],value['sha256'])
        self.assertEqual(result['sha256'],digest({k:v for k,v in result.items() if k!='sha256'}))
        self.assertIs(publication_report(result),result)

    def test_all_backend_credential_forms_are_hidden_in_nested_text(self):
        value=self.fixture()
        value['summary']='sk-'+'a'*24
        value['limitations']=['API_KEY: '+'b'*24, 'Authorization="'+'c'*24, 'password = '+'d'*24]
        result=publication_report(value)
        self.assertFalse(CREDENTIAL.search(str(result)))
        self.assertEqual(len(result['publication_redactions']['fields']),5)

    def test_clean_report_is_unchanged(self):
        value=report();self.assertIs(publication_report(value),value)

    def test_rejected_frozen_bundle_uses_separate_idempotent_export(self):
        raw=self.fixture();bundle=dict(schema_version=1,source_name='test',reports=[convert(report(),user_email='p@example.test')])
        # 模拟旧版本已冻结但被后端拒绝的原包。
        bundle['reports'][0]['process_report']=raw
        with tempfile.TemporaryDirectory() as name:
            root=Path(name);save(root/'import-bundle.json',bundle);before=(root/'import-bundle.json').read_bytes()
            target,exported=publication_target(root,bundle)
            self.assertEqual(target,root/'redacted-publication-v1')
            self.assertEqual((root/'import-bundle.json').read_bytes(),before)
            self.assertEqual(publication_target(root,bundle),(target,exported))
            self.assertEqual(exported['reports'][0]['score'],bundle['reports'][0]['score'])
            save(root/'import.json',{'id':1})
            with self.assertRaisesRegex(ValueError,'正式复评'):publication_target(root,bundle)
