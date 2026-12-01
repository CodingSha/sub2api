"""验证封口复用不重评、不跨周期、不漏查未入选来源。"""
from copy import deepcopy
import json
from pathlib import Path
import sqlite3
import unittest
from unittest.mock import patch

from .closure_reuse import prepare, same_source, build
from .inventory import save,file_fingerprint
from .production_runner import ProductionRunner
from .task_quality_scores import aggregate
from . import test_task_quality as fixtures
from .timeline import digest


class ClosureReuseTests(unittest.TestCase):
    def setUp(self):
        self.fixture=fixtures.QualityAgentTests();self.fixture.setUp()
        self.parent=self.fixture.directory
        save(self.parent/'implementation-manifest.json',dict(files={
            'quality_agent_contract.cjs':file_fingerprint(Path(__file__).with_name('quality_agent_contract.cjs'))['sha256']}))
        self.fixture.report()
        manifest=json.loads((self.parent/'manifest.json').read_text())
        manifest['source_complete']=False;manifest.pop('case_id');manifest['case_id']=digest(manifest)
        save(self.parent/'manifest.json',manifest)
        candidate=json.loads((self.parent/'submitted.json').read_text())
        candidate.update(case_id=manifest['case_id'],calculation=aggregate(candidate['items'],source_complete=False)['calculation'])
        save(self.parent/'submitted.json',candidate);save(self.parent/'validation.json',dict(candidate_sha256=digest(candidate)))
        report=json.loads((self.parent/'report.json').read_text())
        report['source'].update(case_id=manifest['case_id'],candidate_sha256=digest(candidate))
        report['coverage']['source_complete']=False;report['calculation']=candidate['calculation']
        report.pop('sha256');report['sha256']=digest(report);save(self.parent/'report.json',report)
        save(self.parent/'run-state.json',dict(state='completed',runtime='pi',runtime_version='1.6.1',
            model='deepseek-v4.1-flash-local',requests=1,request_limit=100))
        save(self.parent/'request-1.json',dict(payload=dict(model='deepseek-v4.1-flash-local',reasoning_effort='high')))
        save(self.parent/'response-1.json',dict(stopReason='stop'))
        self.target=self.fixture.root/'closed';self.target.mkdir()
        timeline=self.target/'timeline.sqlite'
        old=sqlite3.connect(manifest['timeline']);new=sqlite3.connect(timeline)
        try:old.backup(new)
        finally:old.close();new.close()
        manifest=deepcopy(manifest);manifest.pop('source_complete');manifest['timeline']=str(timeline)
        manifest.pop('case_id');manifest['case_id']=digest(manifest);save(self.target/'manifest.json',manifest)
        self.signature=digest(candidate)

    def tearDown(self):self.fixture.tearDown()

    def test_closure_promotes_coverage_with_original_levels_and_zero_new_requests(self):
        before={name:(self.parent/name).read_bytes() for name in ('submitted.json','report.json','run-state.json')}
        runner=ProductionRunner(self.fixture.root,runtime=self.fixture.root,model_config=self.fixture.root/'model.json',
            model_slot=self.fixture.root/'slot',request_limit=100)
        runner._launch=lambda *_:self.fail('相同完整来源不能重跑模型')
        result=runner.evaluate(self.target,reuse_from=[dict(directory=str(self.parent),candidate_sha256=self.signature)])
        old=json.loads(before['report.json'])
        self.assertEqual(result['items'],old['items']);self.assertEqual(result['citations'],old['citations'])
        self.assertTrue(result['coverage']['source_complete']);self.assertEqual(result['calculation']['score'],'85.0')
        self.assertEqual(result['execution_proof']['requests'],1)
        self.assertEqual(result['closure_reuse']['new_model_requests'],0)
        self.assertEqual(runner.evaluate(self.target),result)
        self.assertFalse((self.parent/'formal-report.json').exists())
        for name,raw in before.items():self.assertEqual((self.parent/name).read_bytes(),raw)

    def test_metadata_change_even_without_a_new_body_rejects_reuse(self):
        timeline=json.loads((self.target/'manifest.json').read_text())['timeline']
        with sqlite3.connect(timeline) as db:
            db.execute("UPDATE events SET tool_name='different-tool' WHERE id=(SELECT id FROM events LIMIT 1)")
        self.assertIsNone(prepare(self.parent,self.target,self.signature))

    def test_added_record_and_different_person_or_period_are_not_reused(self):
        original=json.loads((self.target/'manifest.json').read_text())
        for changed in [dict(original,user_id='other'),dict(original,period=dict(original['period'],end='2026-11-16T00:00:00+08:00')),
                        dict(original,records=original['records'][:-1])]:
            changed.pop('case_id');changed['case_id']=digest(changed);save(self.target/'manifest.json',changed)
            self.assertIsNone(prepare(self.parent,self.target,self.signature))

    def test_original_model_must_have_used_high(self):
        save(self.parent/'request-1.json',dict(payload=dict(model='deepseek-v4.1-flash-local',reasoning_effort='low')))
        with self.assertRaisesRegex(ValueError,'high'):prepare(self.parent,self.target,self.signature)

    def test_legacy_rule_is_returned_to_pi_instead_of_reusing_or_failing(self):
        from .task_agent import VERSION as LEGACY_VERSION
        candidate=json.loads((self.parent/'submitted.json').read_text());candidate['version']=LEGACY_VERSION
        save(self.parent/'submitted.json',candidate)
        self.assertIsNone(prepare(self.parent,self.target,digest(candidate)))
        self.assertFalse((self.target/'closure-reuse.json').exists())

    def test_changed_judgment_instructions_do_not_reuse_old_decisions(self):
        with patch('tools.zhiyongli.rebuild.closure_reuse.file_fingerprint',return_value={'sha256':'0'*64}):
            self.assertIsNone(prepare(self.parent,self.target,self.signature))
        self.assertFalse((self.target/'closure-reuse.json').exists())

    def test_source_and_parent_mutations_are_rechecked_after_completion(self):
        prepare(self.parent,self.target,self.signature)
        path=self.parent/'submitted.json';candidate=json.loads(path.read_text());candidate['summary']='被改写'
        save(path,candidate)
        with self.assertRaisesRegex(ValueError,'父记录已改变'):build(self.target)

    def test_unchanged_preparation_reuses_without_claiming_source_is_complete(self):
        result=prepare(self.parent,self.target,self.signature,provisional=True)
        self.assertFalse(result['coverage']['source_complete'])
        self.assertEqual(result['calculation']['status'],'data_pending')
        self.assertEqual(build(self.target),result)


if __name__=='__main__':unittest.main()
