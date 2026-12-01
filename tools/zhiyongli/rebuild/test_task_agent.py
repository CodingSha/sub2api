"""全量检索、跨维证据复用和原文/主体核验的必要验证。"""
import unittest

from . import test_evidence as fixtures
from .task_agent import dispatch
from .task_index import build
from .task_index import agent_envelope


class TaskAgentTests(unittest.TestCase):
    def setUp(self):
        fixtures.EvidenceTests.setUp(self);self.directory=self.root/'scope'
        build(self.directory)
        self.evidence.dispatch('window',{},'source.json')

    def tearDown(self):fixtures.EvidenceTests.tearDown(self)

    def ref(self,*args,**kwargs):return fixtures.EvidenceTests.ref(self,*args,**kwargs)

    def task(self):
        source=fixtures.EvidenceTests.value(self)
        return dict(input_attributions=source['input_attributions'],task=source['tasks'][0])

    def item(self,code):
        return dict(item_code=code,state='scored',score=80,summary='有可核的具体质量',band_reason='原句明确限制范围',
            linked_items=[],limitations=[],claims=[dict(task_id='t1',fact_ids=['t1:p1'],context_fact_ids=[],
                effect='support',reason='边界明确' if code=='P1' else '信息组织使检查范围可直接执行',responsibility=None)])

    def test_global_search_handles_chinese_two_character_words_and_bound_parameters(self):
        result=dispatch(self.directory,'search',dict(item_code='J1',terms=['检查'],cursor=0))
        self.assertEqual(result['total'],1)
        self.assertEqual(result['candidates'][0]['input_id'],'r1')
        result=dispatch(self.directory,'search',dict(item_code='J1',terms=["' OR 1=1 --"],cursor=0))
        self.assertEqual(result['total'],0)

    def test_same_source_supports_distinct_attributes_without_exclusive_assignment(self):
        result=dispatch(self.directory,'task',self.task());self.assertEqual(result['facts'],['t1:p1'])
        dispatch(self.directory,'item',self.item('P1'))
        dispatch(self.directory,'item',self.item('E1'))
        saved=dispatch(self.directory,'progress',{})
        self.assertEqual([item['score'] for item in saved['items']],[80,80])

    def test_ai_execution_cannot_be_scored_as_a_person(self):
        value=self.task();value['task']['process'][0].update(subject='assistant_claim',evidence_stage='agent_execution',
            refs=[self.ref(event=1,quote='已经部署')])
        dispatch(self.directory,'task',value)
        with self.assertRaisesRegex(ValueError,'本人行为或材料'):dispatch(self.directory,'item',self.item('P1'))

    def test_missing_evidence_requires_full_index_queries(self):
        item=dict(self.item('J1'),state='unobservable',score=None,claims=[])
        with self.assertRaisesRegex(ValueError,'全量检索'):dispatch(self.directory,'item',item)
        dispatch(self.directory,'search',dict(item_code='J1',terms=['检查'],cursor=0))
        with self.assertRaisesRegex(ValueError,'全量检索'):dispatch(self.directory,'item',item)
        dispatch(self.directory,'search',dict(item_code='J1',terms=['修改'],cursor=0))
        dispatch(self.directory,'item',item)

    def test_unread_or_fabricated_quote_is_rejected(self):
        value=self.task();value['task']['process'][0]['refs']=[dict(event_id='r1',quote='不存在的本人判断')]
        with self.assertRaises(ValueError):dispatch(self.directory,'task',value)

    def test_discard_navigation_does_not_corrupt_source_reading_receipts(self):
        dispatch(self.directory,'context',dict(event_id='r1',cursor=0))
        dispatch(self.directory,'discard',dict(reason='该线索暂不纳入当前已核任务'))
        dispatch(self.directory,'task',self.task())
        dispatch(self.directory,'item',self.item('P1'))

    def test_reusing_same_origin_keeps_original_proof_but_cannot_change_actor_kind(self):
        value=self.task();dispatch(self.directory,'task',value)
        value['input_attributions'][0]['reason']='同一归属的另一种说明'
        dispatch(self.directory,'task',value)
        import json
        saved=json.loads((self.directory/'task-agent-staged.json').read_text())
        self.assertNotEqual(saved['analysis']['input_attributions'][0]['reason'],'同一归属的另一种说明')
        value['input_attributions'][0]['kind']='provided_material'
        with self.assertRaisesRegex(ValueError,'归属不能覆盖'):dispatch(self.directory,'task',value)

    def test_agent_message_envelope_is_not_a_human_instruction(self):
        self.assertTrue(agent_envelope('Agent session-dc675606-124b-41ea-9a7d-4541b65b070e sent a message: 请核验来源'))
        self.assertFalse(agent_envelope('请分析这条Agent session消息的来源'))

    def test_source_derived_facts_preserve_valid_parts_and_track_each_rejection(self):
        value=self.task()
        dispatch(self.directory,'attributions',dict(items=value['input_attributions']))
        raw=value['task']['process'][0]
        valid=dict(id='p1',person_stage='current_instruction',text=raw['text'],refs=raw['refs'])
        import copy,json
        bad=dict(id='p2',person_stage='feedback_response',text='不存在的事实',refs=[dict(event_id='r1',quote='不存在的原句')])
        bad2=dict(bad,id='p3')
        task=copy.deepcopy(value['task']);task['process']=[valid,bad,bad2]
        result=dispatch(self.directory,'observed_task',dict(task=task))
        self.assertEqual(result['accepted'],['t1:p1']);self.assertEqual(len(result['rejected']),2)
        task['process']=[dict(valid,id='p2')]
        dispatch(self.directory,'observed_task',dict(task=task))
        pending=json.loads((self.directory/'pending-task-facts.json').read_text())
        self.assertEqual([row['id'] for row in pending['t1']],['p3'])
        progress=dispatch(self.directory,'progress',{})
        self.assertEqual(progress['pending_facts'],pending)
        dispatch(self.directory,'withdraw_facts',dict(task_id='t1',reason='第三条主张没有原文，不纳入事实'))
        self.assertEqual(json.loads((self.directory/'pending-task-facts.json').read_text()),{})

    def test_material_cannot_be_turned_into_a_person_action(self):
        value=self.task();value['input_attributions'][0]['kind']='provided_material'
        dispatch(self.directory,'attributions',dict(items=value['input_attributions']))
        fact=value['task']['process'][0]
        value['task']['process']=[dict(id='p1',person_stage='feedback_response',text='提交的检查材料',refs=fact['refs'])]
        result=dispatch(self.directory,'observed_task',dict(task=value['task']))
        self.assertEqual(len(result['rejected']),1)
        value['task']['process'][0]['person_stage']='provided_material'
        result=dispatch(self.directory,'observed_task',dict(task=value['task']))
        self.assertEqual(result['accepted'],['t1:p1'])
        import json
        saved=json.loads((self.directory/'task-agent-staged.json').read_text())
        self.assertEqual(saved['analysis']['tasks'][0]['process'][0]['subject'],'submitted_material')
        self.assertEqual(saved['analysis']['tasks'][0]['process'][0]['evidence_stage'],'provided_material')

    def test_only_pending_technical_items_can_be_completed_again(self):
        dispatch(self.directory,'task',self.task())
        dispatch(self.directory,'item',dict(self.item('P1'),state='data_pending',score=None,claims=[]))
        self.assertIn('P1',dispatch(self.directory,'progress',{})['remaining'])
        dispatch(self.directory,'item',self.item('P1'))
        with self.assertRaisesRegex(ValueError,'分项已保存'):dispatch(self.directory,'item',self.item('P1'))
        self.assertEqual(len(list((self.directory/'pending-item-dispositions').glob('*.json'))),1)

    def test_successfully_collected_empty_period_is_not_a_technical_failure(self):
        from .evidence import freeze_period
        empty=self.root/'empty'
        freeze_period(self.root/'timeline.sqlite',self.root/'source.sqlite',empty,'fixture',
            '2026-11-23T00:00:00+08:00','2026-11-30T00:00:00+08:00',[999])
        build(empty)
        overview=dispatch(empty,'overview',{})
        self.assertTrue(overview['collection']['complete'])
        self.assertEqual(overview['collection']['records'],0)
        pending=dict(self.item('P1'),state='data_pending',score=None,claims=[])
        with self.assertRaisesRegex(ValueError,'不是采集故障'):dispatch(empty,'item',pending)
        dispatch(empty,'item',dict(pending,state='unobservable'))


if __name__=='__main__':unittest.main()
