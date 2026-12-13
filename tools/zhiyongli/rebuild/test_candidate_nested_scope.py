"""合并范围字段保留未知、原始提交及旧版本边界。"""
from copy import deepcopy
import unittest
from unittest.mock import patch

from . import candidate_protocol as protocol,candidate_task_claims as claims
from . import test_candidate_task_claims as fixtures
from .inventory import save
from .timeline import digest


class NestedScopeTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.TaskClaimTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.case=self.f.case
        marker=protocol.load(self.case/protocol.MARKER)
        save(self.case/protocol.MARKER,dict(marker,version='zhiyongli-evidence-candidate-20261210.112'))
        self.enterContext(patch.object(protocol,'VERSION','zhiyongli-evidence-candidate-20261210.112'))

    def submitted(self,unknown=False):
        part=self.f.part(kind='external',relation='unresolved',scope='unresolved') if unknown else self.f.part()
        part['scope']=dict(status=part.pop('scope_status'),refs=part.pop('scope_refs'))
        part['assertion']='@artifact:0'
        value=self.f.claim([part]);value.pop('artifact_refs')
        return value

    def test_unknown_remains_unknown_and_original_submission_is_recoverable(self):
        value=self.submitted(True);before=deepcopy(value);self.f.store(value)
        stored=protocol.load(self.case/claims.FILE)['t1']['claims']['g1']
        self.assertTrue(stored['scope_fields_nested'])
        self.assertEqual(claims.input_claim(self.case,stored),before)
        self.assertEqual(stored['input_sha256'],digest(before))
        self.assertEqual(value,before)
        result=self.f.finish('external')
        self.assertFalse(result['summary']['fully_supported'])
        self.assertIn('goal:1',result['summary']['necessary_unresolved'])

    def test_matched_requires_real_scope_evidence_and_does_not_mutate_input(self):
        value=self.submitted();value['parts'][0]['scope']['refs']=[];before=deepcopy(value)
        with self.assertRaisesRegex(ValueError,'已确定范围关系须有实际来源'):self.f.store(value)
        self.assertEqual(value,before);self.assertFalse((self.case/claims.FILE).exists())
        value=self.submitted();self.f.store(value)
        stored=protocol.load(self.case/claims.FILE)['t1']['claims']['g1']
        self.assertEqual(stored['parts'][0]['scope_status'],'matched')
        self.assertEqual(claims.input_claim(self.case,stored),value)

    def test_mixed_fields_and_legacy_nested_submission_are_rejected(self):
        value=self.submitted();value['parts'][0]['scope_status']='matched'
        with self.assertRaisesRegex(ValueError,'混合或重复'):self.f.store(value)
        marker=protocol.load(self.case/protocol.MARKER);marker['version']='zhiyongli-evidence-candidate-20261210.111'
        save(self.case/protocol.MARKER,marker)
        with patch.object(protocol,'VERSION',marker['version']):
            with self.assertRaisesRegex(ValueError,'旧冻结合同'):self.f.store(self.submitted())

    def test_normalized_flag_cannot_be_forged_or_reinterpreted_as_old_input(self):
        value=self.submitted();self.f.store(value)
        stored=protocol.load(self.case/claims.FILE)['t1']['claims']['g1'];before=deepcopy(stored)
        changed=deepcopy(stored);changed['scope_fields_nested']=False
        with self.assertRaises(ValueError):claims.input_claim(self.case,changed)
        marker=protocol.load(self.case/protocol.MARKER);marker['version']='zhiyongli-evidence-candidate-20261210.111'
        save(self.case/protocol.MARKER,marker)
        with self.assertRaises(ValueError):claims.input_claim(self.case,stored)
        self.assertEqual(stored,before)
