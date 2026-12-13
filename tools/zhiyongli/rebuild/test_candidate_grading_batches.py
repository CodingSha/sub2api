"""同任务合交保持全部原判断，坏末项不能留下前面已评分结果。"""
from copy import deepcopy
import unittest
from unittest.mock import patch

from . import candidate_agent,candidate_grading,candidate_protocol as protocol,test_candidate as fixtures
from .inventory import save


class TaskGradingBatchTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.CandidateTests('runTest');self.f.setUp();self.addCleanup(self.f.tearDown);self.f.freeze()

    def args(self):
        items=[]
        for code in ('P1','P2','M1','M2','J1','J2'):
            item=dict(item_code=code)
            for n in (1,2,3):
                row=self.f.observation(code,n)
                for key in ('task_id','facet_code','state','level'):row.pop(key)
                row.update(self.f.decision(code+str(n),self.f.reference,state='unobservable'))
                row.pop('gap_level',None)
                item['criterion_'+str(n)]=row
            items.append(item)
        return dict(task_id='t1',items=items)

    def dispatch(self,args):
        return candidate_agent.dispatch(self.f.directory,'named_quality_item',dict(tool_name='save_task_criteria_batch',arguments=args))

    def test_all_eighteen_explicit_judgments_expand_and_save_without_imputation(self):
        args=self.args();before=deepcopy(args)
        actual=candidate_grading.batch('save_task_criteria_batch',args)
        expected=[candidate_grading.batch('save_task_criteria',dict(item,task_id='t1'))['items'][0]for item in args['items']]
        self.assertEqual(actual,dict(task_id='t1',items=expected));self.assertEqual(args,before)
        self.dispatch(args)
        saved=protocol.load(self.f.directory/'task-agent-staged.json')
        rows=[row for item in saved['items']for row in item['quality_score']['observations']]
        self.assertEqual(len(rows),18);self.assertTrue(all(row['state']=='unobservable'and row['level']is None for row in rows))
        for item in saved['items']:
            original=next(row for row in actual['items']if row['item_code']==item['item_code'])
            for n,row in enumerate(item['quality_score']['observations']):
                self.assertEqual(row['decision']['behavior_status'],original['observations'][n]['decision']['behavior_status'])

    def test_bad_last_item_is_atomic_and_raw_arguments_remain_unchanged(self):
        args=self.args();args['items'][-1]['criterion_3']['behavior_refs']=[dict(event_id='not-a-source',span_id='L1')]
        before=deepcopy(args);state=(self.f.directory/'task-agent-staged.json').read_bytes()
        with self.assertRaises(ValueError):self.dispatch(args)
        self.assertEqual(args,before);self.assertEqual((self.f.directory/'task-agent-staged.json').read_bytes(),state)

    def test_duplicate_mixed_stage_cross_task_and_legacy_inputs_are_rejected(self):
        for kind in ('duplicate','mixed','cross_task','unknown'):
            args=self.args()
            if kind=='duplicate':args['items'][-1]=deepcopy(args['items'][0])
            if kind=='mixed':args['items'][-1]['item_code']='E1'
            if kind=='cross_task':args['items'][-1]['task_id']='t2'
            if kind=='unknown':args['items'][-1]['item_code']=[]
            with self.subTest(kind=kind),self.assertRaises(ValueError):candidate_grading.batch('save_task_criteria_batch',args)
        marker=protocol.load(self.f.directory/protocol.MARKER);marker['version']='zhiyongli-evidence-candidate-20261209.100';save(self.f.directory/protocol.MARKER,marker)
        with patch.object(protocol,'VERSION',marker['version']):
            with self.assertRaisesRegex(ValueError,'旧冻结合同'):self.dispatch(self.args())

    def test_stale_item_code_is_rejected_against_current_task_batch(self):
        chosen=dict(tasks=[dict(task_id='t1',selected=True)], counter_checks=[
            dict(item_code=code,task_ids=['t1'],reason='测试') for code in ('P1','P2','M1','M2','J1','J2','E1','E2')
        ])
        saved=dict(items=[dict(item_code='P3',quality_score=dict(observations=[
            dict(task_id='t1',facet_code='P31'),dict(task_id='t1',facet_code='P32'),dict(task_id='t1',facet_code='P33')
        ]))])
        task_id,codes=candidate_agent.pending_grading_batch(chosen,saved)
        self.assertEqual(task_id,'t1')
        self.assertNotIn('P3',codes)
        with self.assertRaisesRegex(ValueError,'当前批次'):
            candidate_agent.validate_pending_grading_batch(chosen,saved,'t1',['P3'])
