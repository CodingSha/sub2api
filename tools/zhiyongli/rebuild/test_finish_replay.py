"""重放只接受真实收尾参数与完整回执，不变更原请求预算和判断。"""
import json
import unittest

from . import test_task_quality as fixtures
from .inventory import save
from .finish_replay import prepare, verify
from .execution import audit
from .formal import build


class FinishReplayTests(unittest.TestCase):
    setUpBase=fixtures.QualityAgentTests.setUp
    ref=fixtures.QualityAgentTests.ref
    task=fixtures.QualityAgentTests.task
    setUpFixture=fixtures.QualityAgentTests.setUpBase
    observation=fixtures.QualityAgentTests.observation
    save=fixtures.QualityAgentTests.save
    report=fixtures.QualityAgentTests.report
    tearDown=fixtures.QualityAgentTests.tearDown

    def setUp(self):
        # 保留原测试夹具的绑定，先生成真实八项与原文引用。
        fixture=fixtures.QualityAgentTests();fixture.setUp()
        self.__dict__.update(fixture.__dict__)
        fixture.report()
        self.args=dict(summary='合成测试报告，不属于真实员工成绩',limitations=[])
        self.before=(self.directory/'task-agent-staged.json').read_bytes()
        for name in ['submitted.json','report.json','validation.json']:(self.directory/name).unlink()
        save(self.directory/'run-state.json',dict(runtime='pi',runtime_version='1.6.1',model='deepseek-v4.1-flash-local',
            requests=1,request_limit=100,state='budget_exhausted',resume_requests=99,cumulative_requests=100))
        save(self.directory/'request-1.json',dict(payload=dict(model='deepseek-v4.1-flash-local',reasoning_effort='high')))
        save(self.directory/'response-1.json',dict(stopReason='toolUse',content=[dict(type='toolCall',name='finish_analysis',arguments=self.args)]))

    def test_replay_completes_without_new_model_or_original_mutation(self):
        target=self.root/'replayed';report=prepare(self.directory,target)
        self.assertEqual(report['summary'],self.args['summary'])
        self.assertEqual(self.before,(self.directory/'task-agent-staged.json').read_bytes())
        self.assertFalse((target/'run-state.json').exists())
        ledger=audit(target)
        self.assertEqual(ledger['native_state'],'budget_exhausted')
        self.assertEqual(ledger['cumulative_requests'],100)
        self.assertTrue(ledger['ready_for_semantic_review'])
        self.assertEqual(build(target)['execution_proof']['requests'],100)
        self.assertEqual(verify(target),report)
        save(self.directory/'response-1.json',dict(stopReason='toolUse',content=[]))
        with self.assertRaisesRegex(ValueError,'改变'):verify(target)

    def test_missing_call_or_unknown_response_cannot_be_replayed(self):
        save(self.directory/'response-1.json',dict(stopReason='toolUse',content=[]))
        with self.assertRaisesRegex(ValueError,'没有已记录'):prepare(self.directory,self.root/'missing')
        (self.directory/'response-1.json').unlink()
        with self.assertRaisesRegex(ValueError,'未知'):prepare(self.directory,self.root/'unknown')

    def test_explicitly_abandoned_ancestor_stays_unknown_and_is_not_adopted(self):
        from .production_runner import _prepare_recovery
        parent=self.directory;native=json.loads((parent/'run-state.json').read_text())
        native.update(requests=2,resume_requests=0,cumulative_requests=2,
                      request_receipts={'2':dict(state='sent_result_unknown')})
        save(parent/'run-state.json',native)
        save(parent/'request-2.json',json.loads((parent/'request-1.json').read_text()))
        child=self.root/'resumed';child.mkdir()
        _prepare_recovery(parent,child,1,2,native,False,False)
        save(child/'implementation-manifest.json',dict(files={}))
        save(child/'run-state.json',dict(native,requests=0,resume_requests=2,cumulative_requests=2,request_receipts={}))
        report=prepare(child,self.root/'replayed-ancestor')
        self.assertEqual(report['summary'],self.args['summary'])
        self.assertEqual(audit(parent,persist=False)['unknown_requests'],1)
        self.assertFalse((parent/'response-2.json').exists())
