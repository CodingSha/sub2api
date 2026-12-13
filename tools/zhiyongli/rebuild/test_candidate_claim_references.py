"""派生重复引用只改变表达；不放宽来源角色、不补分、不改旧冻结结果。"""
from copy import deepcopy
import unittest
from unittest.mock import patch

from . import candidate_protocol as protocol,candidate_task_claims as claims
from . import test_candidate_task_claims as fixtures
from .evidence import Evidence
from .inventory import save
from .timeline import digest


class ClaimReferenceTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.TaskClaimTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.case=self.f.case
        marker=protocol.load(self.case/protocol.MARKER)
        save(self.case/protocol.MARKER,dict(marker,version='zhiyongli-evidence-candidate-20261210.111'))
        self.enterContext(patch.object(protocol,'VERSION','zhiyongli-evidence-candidate-20261210.111'))

    def submitted(self,part=None):
        value=self.f.claim([part or self.f.part()]);value.pop('artifact_refs')
        value['parts'][0]['assertion']='@artifact:0'
        return value

    def test_part_scope_is_derived_without_claiming_surrounding_words_are_verified(self):
        legacy=self.f.claim([self.f.part(quote='已经')]);before=deepcopy(legacy)
        with self.assertRaisesRegex(ValueError,'未核对部分'):self.f.store(legacy)
        value=self.submitted(self.f.part(quote='已经'));original=deepcopy(value)
        self.f.store(value)
        stored=protocol.load(self.case/claims.FILE)['t1']['claims']['g1']
        self.assertEqual(stored['artifact_refs'],value['parts'][0]['artifact_refs'])
        self.assertTrue(stored['artifact_refs_derived'])
        self.assertEqual(claims.input_claim(self.case,stored),original)
        self.assertEqual(stored['input_sha256'],digest(original))
        self.assertEqual(value,original);self.assertEqual(legacy,before)
        # 窄原句的文字属性不证明用户需要的外部结果。
        result=self.f.finish('external')
        self.assertFalse(result['summary']['fully_supported'])
        self.assertEqual(result['summary']['necessary_unresolved'],['goal:1'])

    def test_selector_does_not_change_support_status_or_accept_bad_indices(self):
        for selector in ['@artifact:01','@artifact:3','@artifact:-1','@artifact:x']:
            value=self.submitted();value['parts'][0]['assertion']=selector
            with self.subTest(selector=selector),self.assertRaisesRegex(ValueError,'选择器'):self.f.store(value)
        value=self.submitted(self.f.part(kind='external',relation='unresolved',scope='unresolved'))
        self.f.store(value);result=self.f.finish('external')
        self.assertFalse(result['summary']['fully_supported'])
        self.assertIn('goal:1',result['summary']['necessary_unresolved'])

    def test_derivation_does_not_accept_user_input_as_artifact_or_answer_as_independent_source(self):
        for kind in ['person','self_proof','not_delivered']:
            value=self.submitted()
            if kind=='person':value['parts'][0]['artifact_refs']=[self.f.f.reference]
            elif kind=='self_proof':value['parts'][0]['kind']='external'
            else:value['parts'][0]['artifact_refs']=[dict(event_id='r2',span_id='not-delivered')]
            with self.subTest(kind=kind),self.assertRaises(ValueError):self.f.store(value)
            self.assertFalse((self.case/claims.FILE).exists())

    def test_stored_derived_scope_cannot_be_rehashed_to_include_an_unselected_window(self):
        value=self.submitted(self.f.part(quote='已经'));self.f.store(value)
        saved=protocol.load(self.case/claims.FILE);stored=saved['t1']['claims']['g1']
        stored['artifact_refs']=self.f.claim()['artifact_refs']
        # 即使输入摘要仍是合法的原模型输入，派生范围也必须精确复算。
        save(self.case/claims.FILE,saved)
        with self.assertRaisesRegex(ValueError,'原始引用不一致'):
            claims.state(self.case,protocol.load(self.case/'task-agent-staged.json'))

    def test_legacy_marker_keeps_literal_and_explicit_group_scope(self):
        marker=protocol.load(self.case/protocol.MARKER)
        save(self.case/protocol.MARKER,dict(marker,version='zhiyongli-evidence-candidate-20261210.110'))
        evidence=Evidence(self.case)
        task=protocol.load(self.case/'task-agent-staged.json')['analysis']['tasks'][0]
        try:
            with self.assertRaisesRegex(ValueError,'结构字段'):claims.normalize(evidence,task,self.submitted())
            value=self.f.claim();value['parts'][0]['assertion']='@artifact:0'
            with self.assertRaisesRegex(ValueError,'须逐字'):claims.normalize(evidence,task,value)
            self.assertEqual(claims.normalize(evidence,task,self.f.claim()),self.f.claim())
        finally:evidence.close()

    def test_multiple_parts_use_deduplicated_union_without_requiring_duplicate_top_field(self):
        parts=[self.f.part('p1',quote='已'),self.f.part('p2',quote='署')]
        parts[0]['artifact_refs']=[dict(event_id='r2',quote=word)for word in ['已','经','部']]
        value=self.f.claim(parts);value.pop('artifact_refs')
        for part in value['parts']:part['assertion']='@artifact:0'
        self.f.store(value)
        stored=protocol.load(self.case/claims.FILE)['t1']['claims']['g1']
        self.assertEqual(len(stored['artifact_refs']),4)
        self.assertEqual(claims.input_claim(self.case,stored),value)
