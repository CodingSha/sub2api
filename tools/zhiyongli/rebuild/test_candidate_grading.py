"""固定字段消除编号猜测，但不能补全缺失判断、放宽原文或留下部分评分。"""
from copy import deepcopy
import unittest

from . import candidate_agent,candidate_grading,candidate_protocol as protocol,test_candidate as fixtures


class NamedGradingTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.CandidateTests('runTest');self.f.setUp();self.addCleanup(self.f.tearDown);self.f.freeze()

    def args(self):
        result=dict(task_id='t1')
        for n in (1,2,3):
            row=self.f.observation('P1',n)
            for key in ('task_id','facet_code','state','level'):row.pop(key)
            row['decision']=self.f.decision('P1'+str(n),self.f.reference)
            result['P1'+str(n)]=row
        return result

    def dispatch(self,args):
        return candidate_agent.dispatch(self.f.directory,'named_quality_item',dict(tool_name='save_quality_P1',arguments=args))

    def test_missing_wrong_or_redundant_identity_cannot_generate_a_judgment(self):
        before=(self.f.directory/'task-agent-staged.json').read_bytes()
        for mutate in [lambda x:x.pop('P12'),lambda x:x.update(P21=x.pop('P12')),
                       lambda x:x['P12'].update(facet_code='P21'),lambda x:x['P12'].update(level=3)]:
            args=self.args();mutate(args)
            with self.assertRaises(ValueError):self.dispatch(args)
            self.assertEqual((self.f.directory/'task-agent-staged.json').read_bytes(),before)
        with self.assertRaises(ValueError):candidate_grading.batch('save_quality_P2',self.args())

    def test_bad_last_criterion_never_partially_saves_first_two(self):
        args=self.args();args['P13']['decision']['behavior_refs']=['not-a-saved-fact']
        before=(self.f.directory/'task-agent-staged.json').read_bytes()
        with self.assertRaises(ValueError):self.dispatch(args)
        self.assertEqual((self.f.directory/'task-agent-staged.json').read_bytes(),before)
        self.dispatch(self.args())
        saved=protocol.load(self.f.directory/'task-agent-staged.json')
        self.assertEqual([row['facet_code'] for row in saved['items'][0]['quality_score']['observations']],['P11','P12','P13'])

    def test_expansion_preserves_all_explicit_decisions_and_unknown_without_imputation(self):
        args=self.args();args['P12']['decision']=self.f.decision('P12',self.f.reference,state='unobservable')
        before=deepcopy(args);value=candidate_grading.batch('save_quality_P1',args)
        self.assertEqual(args,before)
        for row in value['items'][0]['observations']:
            original=args[row['facet_code']]
            self.assertEqual({key:child for key,child in row.items() if key!='facet_code'},original)
        self.assertEqual(value['items'][0]['observations'][1]['decision']['behavior_status'],'unobserved')
        self.assertNotIn('level',value['items'][0]['observations'][1])

    def stable_args(self):
        old=self.args()
        return dict(task_id=old['task_id'],item_code='P1',
                    **{'criterion_'+str(n):old['P1'+str(n)] for n in (1,2,3)})

    def test_stable_tool_preserves_three_judgments_and_rejects_missing_or_redundant_fields(self):
        args=self.stable_args();before=deepcopy(args)
        self.assertEqual(candidate_grading.batch('save_task_quality',args),
                         candidate_grading.batch('save_quality_P1',self.args()))
        self.assertEqual(args,before)
        for mutate in [lambda x:x.pop('criterion_2'),lambda x:x.update(item_code='P11'),
                       lambda x:x.update(P11=x.pop('criterion_1')),
                       lambda x:x['criterion_3'].update(facet_code='J11'),
                       lambda x:x.update(capability_cases=[{'id':'not-an-E-item'}])]:
            bad=deepcopy(args);mutate(bad)
            with self.assertRaises(ValueError):candidate_grading.batch('save_task_quality',bad)

    def test_stable_tool_validates_whole_item_before_any_write(self):
        args=self.stable_args();args['criterion_3']['decision']['behavior_refs']=['not-a-saved-fact']
        before=(self.f.directory/'task-agent-staged.json').read_bytes()
        with self.assertRaises(ValueError):
            candidate_agent.dispatch(self.f.directory,'named_quality_item',dict(tool_name='save_task_quality',arguments=args))
        self.assertEqual((self.f.directory/'task-agent-staged.json').read_bytes(),before)
        candidate_agent.dispatch(self.f.directory,'named_quality_item',dict(tool_name='save_task_quality',arguments=self.stable_args()))
        saved=protocol.load(self.f.directory/'task-agent-staged.json')
        self.assertEqual([row['facet_code'] for row in saved['items'][0]['quality_score']['observations']],['P11','P12','P13'])

    def test_stable_tool_requires_atomic_refs_without_changing_legacy_expansion(self):
        args=self.stable_args();args['criterion_1']['decision']['scope_refs']=['t1:p1']
        before=(self.f.directory/'task-agent-staged.json').read_bytes()
        with self.assertRaisesRegex(ValueError,'逐条用'):
            candidate_agent.dispatch(self.f.directory,'named_quality_item',dict(tool_name='save_task_quality',arguments=args))
        self.assertEqual((self.f.directory/'task-agent-staged.json').read_bytes(),before)
        old=self.args();old['P11']['decision']['scope_refs']=['t1:p1']
        self.assertEqual(candidate_grading.batch('save_quality_P1',old)['items'][0]['observations'][0]['decision']['scope_refs'],['t1:p1'])
        args['criterion_1']['decision']['scope_refs']=[dict(fact_id='t1:p1',ref_index=0)]
        candidate_agent.dispatch(self.f.directory,'named_quality_item',dict(tool_name='save_task_quality',arguments=args))
