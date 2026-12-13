"""收敛后的真实业务边界：证据不补造、其他维度不阻断、风险复核不冒称全覆盖。"""
from copy import deepcopy
import unittest

from . import candidate_grading, candidate_stages, candidate_protocol as protocol, candidate_agent
from . import test_candidate_grading as grading_fixtures
from .candidate_review_scope import select
from .inventory import save
from .quality_rule import ITEM_CODES


class FocusedWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.f=grading_fixtures.NamedGradingTests();self.f.setUp();self.addCleanup(self.f.doCleanups)

    def flat(self):
        args=self.f.stable_args()
        for n in (1,2,3):
            row=args['criterion_'+str(n)];row.update(row.pop('decision'))
        return args

    def test_explicit_flat_tool_preserves_full_canonical_judgments_and_saves_atomically(self):
        flat=self.flat();before=deepcopy(flat)
        self.assertEqual(candidate_grading.batch('save_task_criteria',flat),
                         candidate_grading.batch('save_task_quality',self.f.stable_args()))
        self.assertEqual(flat,before)
        directory=self.f.f.directory
        candidate_agent.dispatch(directory,'named_quality_item',dict(tool_name='save_task_criteria',arguments=flat))
        rows=protocol.load(directory/'task-agent-staged.json')['items'][0]['quality_score']['observations']
        self.assertEqual([r['facet_code'] for r in rows],['P11','P12','P13'])
        self.assertEqual([r['state'] for r in rows],['scored']*3)

    def test_old_naked_decisions_or_missing_independent_evidence_are_not_accepted(self):
        directory=self.f.f.directory;before=(directory/'task-agent-staged.json').read_bytes()
        for field in candidate_grading.EVIDENCE_FIELDS:
            args=self.flat();args['criterion_2'].pop(field)
            with self.assertRaises(ValueError):
                candidate_agent.dispatch(directory,'named_quality_item',dict(tool_name='save_task_criteria',arguments=args))
            self.assertEqual((directory/'task-agent-staged.json').read_bytes(),before)
        with self.assertRaises(ValueError):candidate_grading.batch('save_task_criteria',self.f.stable_args())

    def test_only_e1_waits_for_key_delivery_checks_and_legacy_stage_remains(self):
        directory=self.f.f.directory
        marker=protocol.load(directory/protocol.MARKER)
        save(directory/protocol.MARKER,dict(marker,version='zhiyongli-evidence-candidate-20261209.97'))
        self.assertEqual(candidate_stages.current(directory),dict(name='grades',task_id='t1'))
        saved=protocol.load(directory/'task-agent-staged.json')
        saved['items']=[dict(item_code=code,quality_score=dict(observations=[dict(task_id='t1',facet_code=code+str(n)) for n in (1,2,3)])) for code in ITEM_CODES[:6]]
        save(directory/'task-agent-staged.json',saved)
        self.assertEqual(candidate_stages.current(directory),dict(name='claims',task_id='t1'))
        save(directory/'candidate-task-claims.json',{'t1':dict(completion=dict(review_scope='scoring_relevant_goals'))})
        self.assertEqual(candidate_stages.current(directory),dict(name='grades',task_id='t1'))

    def test_risk_selection_keeps_critical_and_extreme_plus_each_state_representative(self):
        items=[dict(quality_score=dict(observations=[dict(task_id='t1',facet_code=code+str(n),state='scored',level=3) for n in (1,2,3)])) for code in ITEM_CODES]
        before=deepcopy(items);scope=select(items)
        self.assertEqual(scope['total_observations'],24);self.assertEqual(scope['reviewed_observations'],10)
        self.assertEqual(items,before)
        items[0]['quality_score']['observations'][1].update(state='not_applicable',level=None)
        items[0]['quality_score']['observations'][2]['level']=4
        ids=set(select(items)['selected_target_ids'])
        self.assertIn('observation:P1:t1:P12',ids);self.assertIn('observation:P1:t1:P13',ids)
        for code in ['P22','E12','E13','E21','E22','E23']:
            self.assertIn('observation:'+code[:2]+':t1:'+code,ids)
        self.assertEqual(select(list(reversed(items))),select(items))
