"""任务输入的对应答复可核；跨请求、旧版本和背景仍不能借位置取得资格。"""
from copy import deepcopy
import unittest

from . import candidate_protocol as protocol, candidate_task_claims as claims, candidate_task_responses
from . import test_candidate_task_claims as fixtures
from .evidence import Evidence
from .inventory import save


class TaskResponseTests(unittest.TestCase):
    def setUp(self):
        self.f = fixtures.TaskClaimTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)
        self.case = self.f.case
        self.task = deepcopy(protocol.load(self.case/'task-agent-staged.json')['analysis']['tasks'][0])
        self.task['process'] = [row for row in self.task['process'] if row['subject'] == 'person_instruction']
        self.e = Evidence(self.case); self.addCleanup(self.e.close)

    def version(self, revision):
        marker = protocol.load(self.case/protocol.MARKER)
        save(self.case/protocol.MARKER, dict(marker, version='zhiyongli-evidence-candidate-20261210.'+str(revision)))

    def test_corresponding_reply_can_be_checked_without_inventing_a_new_fact(self):
        self.version(107); before = deepcopy(self.task)
        self.assertEqual(candidate_task_responses.candidates(self.e, self.task)[0]['event_id'], 'r2')
        claim = self.f.claim()
        self.assertEqual(claims.normalize(self.e, self.task, claim), claim)
        self.assertEqual(self.task, before)
        self.version(106)
        with self.assertRaisesRegex(ValueError, '不属于该部分允许的来源'):
            claims.normalize(self.e, self.task, claim)

    def test_background_and_ai_facts_do_not_authorize_corresponding_reply(self):
        self.version(107)
        for change in [dict(evidence_stage='background'), dict(evidence_stage='unresolved'),
                       dict(subject='assistant_claim')]:
            task = deepcopy(self.task)
            for row in task['process']: row.update(change)
            self.assertEqual(candidate_task_responses.candidates(self.e, task), [])

    def test_reply_remains_ineligible_as_an_independent_external_source(self):
        self.version(107)
        claim = self.f.claim([self.f.part(kind='external')])
        with self.assertRaises(ValueError): claims.normalize(self.e, self.task, claim)

    def test_explicit_source_selector_keeps_model_choice_and_rejects_invalid_indices(self):
        self.version(107)
        claim = self.f.claim(); claim['parts'][0]['support_check']['source_property_quote'] = '@source:0'
        self.assertEqual(claims.normalize(self.e, self.task, claim), claim)
        for value in ['@source:1', '@source:-1', '@source:01', '@source:０']:
            bad = deepcopy(claim); bad['parts'][0]['support_check']['source_property_quote'] = value
            with self.assertRaisesRegex(ValueError, '下标无效'): claims.normalize(self.e, self.task, bad)
        self.version(106)
        original = protocol.load(self.case/'task-agent-staged.json')['analysis']['tasks'][0]
        with self.assertRaises(ValueError): claims.normalize(self.e, original, claim)

    def test_artifact_property_selector_still_requires_literal_source_coverage(self):
        self.version(114)
        claim=self.f.claim();claim['parts'][0]['support_check']['source_property_quote']='@artifact:0'
        self.assertEqual(claims.normalize(self.e,self.task,claim),claim)
        for value in ['@artifact:1','@artifact:-1','@artifact:01','@artifact:０']:
            bad=deepcopy(claim);bad['parts'][0]['support_check']['source_property_quote']=value
            with self.assertRaisesRegex(ValueError,'下标无效'):claims.normalize(self.e,self.task,bad)
        bad=deepcopy(claim);bad['parts'][0]['source_refs']=[self.f.f.reference]
        with self.assertRaisesRegex(ValueError,'逐字来自'):claims.normalize(self.e,self.task,bad)
        bad=deepcopy(claim);bad['parts'][0]['kind']='external'
        with self.assertRaises(ValueError):claims.normalize(self.e,self.task,bad)
        self.version(113)
        with self.assertRaisesRegex(ValueError,'逐字来自'):claims.normalize(self.e,self.task,claim)
