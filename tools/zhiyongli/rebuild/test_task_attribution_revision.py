"""明确机器消息误归属只撤回受影响分项，保留其他判断和累计预算。"""
import json
import unittest
from unittest.mock import patch

from . import test_evidence as fixtures
from .inventory import save
from .task_agent import dispatch
from .task_attribution_revision import prepare
from .task_index import build


class TaskAttributionRevisionTests(unittest.TestCase):
    def setUp(self):
        fixtures.EvidenceTests.setUp(self)
        self.directory=self.root/'scope';build(self.directory)
        self.evidence.dispatch('window',{},'source.json')
        value=fixtures.EvidenceTests.value(self)
        dispatch(self.directory,'task',dict(input_attributions=value['input_attributions'],task=value['tasks'][0]))
        staged=json.loads((self.directory/'task-agent-staged.json').read_text())
        staged['items']=[dict(item_code='J2',assessments=[dict(fact_ids=['t1:p1'])]),
                         dict(item_code='P2',score=70,assessments=[])]
        save(self.directory/'task-agent-staged.json',staged)
        for name in ('implementation-manifest.json','submitted.json','validation.json'):save(self.directory/name,{})
        save(self.directory/'run-state.json',dict(cumulative_requests=39,request_limit=80))
        self.target=self.root/'revision'

    def tearDown(self):fixtures.EvidenceTests.tearDown(self)

    def ref(self,*args,**kwargs):return fixtures.EvidenceTests.ref(self,*args,**kwargs)

    def ledger(self):return dict(ready_for_semantic_review=True,unknown_requests=0,known_failures=0)

    def test_only_affected_items_removed_and_old_artifacts_unchanged(self):
        original=(self.directory/'task-agent-staged.json').read_bytes()
        with patch('tools.zhiyongli.rebuild.task_attribution_revision.audit',return_value=self.ledger()), \
             patch('tools.zhiyongli.rebuild.task_attribution_revision.agent_envelope',return_value=True):
            result=prepare(self.directory,self.target)
        self.assertEqual(result,dict(affected_items=['J2'],cumulative_requests=39))
        saved=json.loads((self.target/'task-agent-staged.json').read_text())
        self.assertEqual(saved['items'],[dict(item_code='P2',score=70,assessments=[])])
        self.assertEqual(saved['analysis']['input_attributions'][0]['kind'],'agent_control')
        self.assertEqual(saved['analysis']['tasks'][0]['process'][0]['subject'],'background')
        self.assertEqual((self.directory/'task-agent-staged.json').read_bytes(),original)
        with self.assertRaisesRegex(ValueError,'已经建立'):prepare(self.directory,self.target)

    def test_no_revision_without_explicit_origin_problem(self):
        with patch('tools.zhiyongli.rebuild.task_attribution_revision.audit',return_value=self.ledger()):
            with self.assertRaisesRegex(ValueError,'没有需要修订'):prepare(self.directory,self.target)
        self.assertFalse(self.target.exists())

    def test_unknown_request_cannot_be_resent_as_revision(self):
        with patch('tools.zhiyongli.rebuild.task_attribution_revision.audit',return_value=dict(self.ledger(),unknown_requests=1)):
            with self.assertRaisesRegex(ValueError,'不重发未知请求'):prepare(self.directory,self.target)
        self.assertFalse(self.target.exists())


if __name__=='__main__':unittest.main()
