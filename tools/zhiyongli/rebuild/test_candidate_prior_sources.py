"""既有取证位置只导航真实原文，不携带旧分数或阅读资格。"""
from copy import deepcopy
import json
from pathlib import Path
import shutil
import unittest

from . import candidate_agent, candidate_prior_sources as hints, candidate_protocol as protocol, candidate_wire
from . import test_candidate as fixtures
from .evidence import Evidence
from .inventory import save
from .timeline import digest


class PriorSourceTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.CandidateTests('runTest');self.f.setUp();self.addCleanup(self.f.tearDown)
        self.f.group();protocol.dispatch(self.f.directory,'dispositions',dict(items=[self.f.disposition()]))
        self.original=self.f.root/'prior-manifest.json';shutil.copyfile(self.f.directory/'manifest.json',self.original)
        manifest=protocol.load(self.original)
        self.report=self.f.root/'prior-report.json'
        self.body=dict(source=dict(case_id=manifest['case_id'],user_id=manifest['user_id']),period=manifest['period'],
            tasks=[dict(title='OLD_TITLE_NOT_EVIDENCE',goal_refs=['c1'],outcome_refs=[],
                        process=[dict(text='OLD_CLAIM_NOT_EVIDENCE',refs=['c1'])])],
            citations=dict(c1=dict(proof=self.f.evidence.cite(self.f.reference))),calculation=dict(score=123456))
        self.persist()
        self.case=self.f.root/'hint-recipient';self.case.mkdir()
        shutil.copyfile(self.original,self.case/'manifest.json');protocol.initialize(self.case)
        save(self.case/'execution-policy.json',dict(require_model_exposure=True))

    def persist(self):
        self.body.pop('sha256',None);self.body['sha256']=digest(self.body);save(self.report,self.body)

    def test_hint_delivers_only_current_source_and_requires_model_exposure(self):
        hints.prepare(self.case,self.report,self.original)
        value=candidate_agent.dispatch(self.case,'prior_sources',dict(cursor=0))
        self.assertNotIn('OLD_TITLE_NOT_EVIDENCE',json.dumps(value))
        self.assertNotIn('OLD_CLAIM_NOT_EVIDENCE',json.dumps(value))
        self.assertNotIn('123456',json.dumps(value))
        source=candidate_wire.decode(value)['records'][0]
        ref=dict(event_id=source['event_id'],span_id=source['spans'][0]['span_id'])
        evidence=Evidence(self.case)
        try:
            with self.assertRaises(ValueError):evidence.cite(ref)
            self.f.expose(self.case,value)
            self.assertTrue(evidence.cite(ref)['quote'])
        finally:evidence.close()

    def test_changed_origin_or_index_cannot_reuse_old_positions(self):
        hints.prepare(self.case,self.report,self.original)
        with self.report.open('a') as stream:stream.write('\n')
        with self.assertRaisesRegex(ValueError,'已改变'):
            candidate_agent.dispatch(self.case,'prior_sources',dict(cursor=0))
        self.persist()
        index=protocol.load(self.case/hints.NOTE);index['windows'][0]['start']+=1
        save(self.case/hints.NOTE,index)
        with self.assertRaisesRegex(ValueError,'已改变'):
            candidate_agent.dispatch(self.case,'prior_sources',dict(cursor=0))

    def test_other_identity_or_changed_body_is_rejected_before_any_hint(self):
        self.body['source']['user_id']='another-user';self.persist()
        with self.assertRaisesRegex(ValueError,'身份不符'):hints.prepare(self.case,self.report,self.original)
        self.assertFalse((self.case/hints.NOTE).exists())
        self.body['source']['user_id']=protocol.load(self.original)['user_id']
        self.body['citations']['c1']['proof']['body_sha256']='0'*64;self.persist()
        with self.assertRaisesRegex(ValueError,'正文已变动'):hints.prepare(self.case,self.report,self.original)

    def test_outside_source_or_false_quote_is_not_a_navigation_hint(self):
        saved=deepcopy(self.body)
        self.body['citations']['c1']['proof']['event_id']='outside';self.persist()
        with self.assertRaisesRegex(ValueError,'超出冻结'):hints.prepare(self.case,self.report,self.original)
        self.body=saved;self.body['citations']['c1']['proof']['quote']='invented';self.persist()
        with self.assertRaisesRegex(ValueError,'坐标不符'):hints.prepare(self.case,self.report,self.original)

    def test_no_hint_is_not_empty_source_and_cursor_is_strict(self):
        result=candidate_agent.dispatch(self.case,'prior_sources',dict(cursor=0))
        self.assertFalse(result['available']);self.assertIn('不代表来源为零',result['limitation'])
        for cursor in [-1,True]:
            with self.assertRaises(ValueError):candidate_agent.dispatch(self.case,'prior_sources',dict(cursor=cursor))

    def test_resume_binds_hint_index_without_resetting_budget(self):
        from .production_runner import recover
        from .resume import verify
        hints.prepare(self.case,self.report,self.original)
        save(self.case/'run-state.json',dict(state='context_budget_exhausted',requests=2,request_limit=100))
        for number in [1,2]:
            save(self.case/f'request-{number}.json',dict(payload=dict(model='deepseek-v4.1-flash-local')))
            save(self.case/f'response-{number}.json',dict(stopReason='toolUse',responseId='synthetic-'+str(number)))
            save(self.case/f'http-{number}.json',dict(status=200))
        save(self.case/'execution-budget.json',dict(case_id=protocol.load(self.case/'manifest.json')['case_id'],max_requests=100))
        save(self.case/'task-agent-staged.json',dict(analysis=dict(tasks=[]),items=[]))
        child=self.f.root/'hint-child';note=recover(self.case,child,1)
        self.assertEqual(note['cumulative_requests'],2)
        self.assertIn(hints.NOTE,note['files']);verify(child)
        self.assertIn('request-2.json',note['files'])
        self.assertIn('response-2.json',note['files'])
        self.assertEqual((child/hints.NOTE).read_bytes(),(self.case/hints.NOTE).read_bytes())
        with (self.case/hints.NOTE).open('a') as stream:stream.write('\n')
        with self.assertRaisesRegex(ValueError,'父阶段已改变'):verify(child)
