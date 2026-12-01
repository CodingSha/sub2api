"""关联保留原事实编号与主体，不能因重复采集增加独立目标或覆盖旧事实。"""
import copy
import json
import unittest

from . import test_evidence as fixtures
from .analysis import submit
from .task_groups import prepare,dispatch,apply_groups


class TaskGroupTests(unittest.TestCase):
    def ref(self,*args,**kwargs):return fixtures.EvidenceTests.ref(self,*args,**kwargs)

    def setUp(self):
        fixtures.EvidenceTests.setUp(self);self.parent=self.root/'scope'
        self.evidence.dispatch('window',{},'all.json');value=fixtures.EvidenceTests.value(self)
        other=copy.deepcopy(value['tasks'][0]);other['id']='t2';value['tasks'].append(other);submit(value,self.evidence)
        self.runtime(self.parent);self.plan=self.root/'groups';prepare(self.parent,[self.parent],self.plan)
        dispatch(self.plan,'read',{})

    def runtime(self,directory):
        (directory/'run-state.json').write_text(json.dumps(dict(runtime='pi',model='deepseek-v4.1-flash-local',requests=1,state='completed')))
        (directory/'request-1.json').write_text('{"payload":{"model":"deepseek-v4.1-flash-local"}}')
        (directory/'response-1.json').write_text('{"stopReason":"stop"}')

    def tearDown(self):fixtures.EvidenceTests.tearDown(self)

    def group(self):return dict(task_ids=['f1:t1','f1:t2'],representative_task_id='f1:t2',status='supported',reason='相同请求被不同来源片段重复携带',source_ids=['c1','c2'])

    def test_merge_keeps_fact_ids_refs_and_blocked_goal_without_adding_task_count(self):
        original=json.loads((self.parent/'submitted.json').read_text());tasks=[];goals=[];constraints={}
        for task in original['tasks']:
            key='f1:'+task['id'];row=copy.deepcopy(task);row['id']=key
            for fact in row['process']:fact['id']=key+':'+fact['id']
            tasks.append(row);goals.append(dict(id=key,task_id=key,text=task['goal'],refs=task['goal_refs']))
            constraints[key]=dict(blocked=key=='f1:t1')
        before=copy.deepcopy(tasks);dispatch(self.plan,'save',self.group());dispatch(self.plan,'finish',dict(limitations=[]));self.runtime(self.plan)
        result,new_goals,batches,meta=apply_groups(self.plan,[self.parent],tasks,goals,constraints,
            [dict(input_attributions=original['input_attributions'],records=[],limitations=[])])
        self.assertEqual(len(result),1);self.assertEqual(result[0]['id'],'f1:t2')
        self.assertEqual([fact['id'] for fact in result[0]['process']],['f1:t1:p1','f1:t2:p1'])
        self.assertEqual(tasks,before);self.assertEqual(len(new_goals),1)
        self.assertTrue(constraints['f1:t2']['blocked']);self.assertEqual(batches[0]['batch_id'],'joined')
        self.assertEqual(meta['case_id'],self.evidence.manifest['case_id'])

    def test_merge_requires_each_original_source_and_uncertain_group_cannot_be_used(self):
        with self.assertRaisesRegex(ValueError,'分别引用'):
            dispatch(self.plan,'save',dict(self.group(),source_ids=['c1']))
        with self.assertRaisesRegex(ValueError,'尚未逐项'):
            dispatch(self.plan,'finish',dict(limitations=[]))
        dispatch(self.plan,'save',dict(self.group(),status='uncertain'));dispatch(self.plan,'finish',dict(limitations=[]));self.runtime(self.plan)
        with self.assertRaisesRegex(ValueError,'目标关联仍待核'):
            apply_groups(self.plan,[self.parent],[],[],{},[])
