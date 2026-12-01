"""未完成事实不能冒充完整周；输入归属齐备后可独立规划来源单元。"""
import json
import unittest

from . import test_evidence as fixtures
from .analysis import stage
from .work_units import prepare,dispatch,materialize


class WorkUnitTests(unittest.TestCase):
    def ref(self,*args,**kwargs):return fixtures.EvidenceTests.ref(self,*args,**kwargs)

    def setUp(self):
        fixtures.EvidenceTests.setUp(self)
        self.parent=self.root/'scope'
        self.evidence.dispatch('input_contexts',{},'inputs.json')
        stage('save_input',fixtures.EvidenceTests.value(self)['input_attributions'][0],self.evidence)
        self.runtime(self.parent,'context_budget_exhausted')

    def runtime(self,directory,state):
        (directory/'run-state.json').write_text(json.dumps(dict(runtime='pi',model='deepseek-v4.1-flash-local',requests=1,
            phase='source_units',state=state)))
        (directory/'request-1.json').write_text('{"payload":{"model":"deepseek-v4.1-flash-local"}}')
        (directory/'response-1.json').write_text('{"stopReason":"stop"}')

    def tearDown(self):fixtures.EvidenceTests.tearDown(self)

    def test_groups_cover_source_without_claiming_task_or_fact_completion(self):
        directory=self.root/'units';value=prepare(self.parent,directory)
        self.assertEqual(value['parent_native_state'],'context_budget_exhausted')
        public=dispatch(directory,'read',{})
        self.assertNotIn('event_ids',public['source_groups'][0]);self.assertNotIn('source_proofs',public)
        row=dict(id='u1',title='检查来源',source_group_ids=['g1'],reason='同一明确会话来源',input_refs=['r1'])
        dispatch(directory,'save',row)
        with self.assertRaisesRegex(ValueError,'唯一归属'):
            dispatch(directory,'save',dict(row,id='u2'))
        result=dispatch(directory,'finish',dict(limitations=['来源单元不是任务']))
        self.assertTrue(result['not_task_count'])
        self.runtime(directory,'completed')
        created=materialize(directory,self.root/'materialized')
        self.assertEqual(created,[dict(id='u1',records=2,inputs=1)])
        self.assertFalse((self.parent/'submitted.json').exists())

    def test_missing_input_or_changed_parent_cannot_be_planned_as_complete(self):
        staged=self.parent/'staged.json';raw=staged.read_text();value=json.loads(raw)
        value['value']['input_attributions']=[];staged.write_text(json.dumps(value))
        with self.assertRaisesRegex(ValueError,'全部候选输入归属'):
            prepare(self.parent,self.root/'missing')
        staged.write_text(raw);directory=self.root/'units';prepare(self.parent,directory)
        staged.write_text(raw+' ')
        with self.assertRaisesRegex(ValueError,'父阶段输入归属已变化'):
            dispatch(directory,'read',{})
