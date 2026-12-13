"""新阶段字段与旧源派生逐值一致，不改变归属或接受未交付引用。"""
from copy import deepcopy
import gc
import json
import unittest
from unittest.mock import patch

from . import candidate_agent,candidate_protocol as protocol,task_agent
from .analysis import source_fact
from .inventory import save
from . import test_candidate as fixtures


class SubmissionTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.CandidateTests();self.f.setUp();self.addCleanup(self.f.tearDown)
        # 先回收已退出读取中的SQLite连接，再清理virtiofs上的私有夹具。
        self.addCleanup(gc.collect)
        self.case=self.f.directory
        marker=protocol.load(self.case/protocol.MARKER);marker['version']='zhiyongli-evidence-candidate-20261210.109'
        save(self.case/protocol.MARKER,marker)
        self.enterContext(patch.object(protocol,'VERSION',marker['version']))
        self.f.group()
        value=candidate_agent.dispatch(self.case,'record',dict(event_id='r2',start=0,max_chars=1000))
        self.f.expose(self.case,value)
        candidate_agent.dispatch(self.case,'attributions',dict(items=self.f.task()['input_attributions']))

    def fact(self,stage='current_instruction',alias='r1'):
        return dict(id='f1',text='合成事实，只验证来源派生',refs=[dict(event_id=alias,span_id='L1')],evidence_stage=stage)

    def current(self):return task_agent.state(self.case,self.f.evidence)['analysis']

    def test_person_and_assistant_stages_produce_exact_legacy_canonical_values(self):
        for stage,alias,hint in [('current_instruction','r1','current_instruction'),('provided_material','r1','provided_material'),
                                 ('feedback_response','r1','feedback_response'),('unresolved','r1',None),('agent_execution','r2',None)]:
            with self.subTest(stage=stage):
                fact=self.fact(stage,alias);before=deepcopy(fact)
                old=dict(fact);old.pop('evidence_stage');old['person_stage']=hint
                self.assertEqual(source_fact(self.current(),fact,self.f.evidence),source_fact(self.current(),old,self.f.evidence))
                self.assertEqual(fact,before)

    def test_stage_cannot_relabel_assistant_or_unknown_as_person(self):
        for stage in ['current_instruction','feedback_response','background']:
            with self.subTest(stage=stage),self.assertRaises(ValueError):
                source_fact(self.current(),self.fact(stage,'r2'),self.f.evidence)
        with self.assertRaisesRegex(ValueError,'声明阶段'):
            source_fact(self.current(),self.fact('agent_execution','r1'),self.f.evidence)

    def test_control_and_unknown_sources_keep_canonical_background_and_unknown(self):
        for kind,stage,subject in [('agent_control','background','background'),('uncertain','unresolved','unknown')]:
            value=deepcopy(self.current());value['input_attributions'][0]['kind']=kind
            derived=source_fact(value,self.fact(stage),self.f.evidence)
            self.assertEqual((derived['subject'],derived['evidence_stage']),(subject,stage))
            with self.assertRaises(ValueError):source_fact(value,self.fact('current_instruction'),self.f.evidence)

    def test_outside_or_unexposed_span_and_extra_subject_are_rejected(self):
        for mutate in [lambda f:f['refs'][0].update(span_id='not-delivered'),lambda f:f['refs'][0].update(event_id='outside'),
                       lambda f:f.update(subject='person_instruction')]:
            fact=self.fact();mutate(fact)
            with self.assertRaises(ValueError):source_fact(self.current(),fact,self.f.evidence)

    def test_old_marker_keeps_old_stage_interface(self):
        marker=protocol.load(self.case/protocol.MARKER);save(self.case/protocol.MARKER,dict(marker,version='zhiyongli-evidence-candidate-20261210.108'))
        with self.assertRaisesRegex(ValueError,'旧冻结'):source_fact(self.current(),self.fact(),self.f.evidence)
        old=self.fact();old.pop('evidence_stage');old['person_stage']='current_instruction'
        self.assertEqual(source_fact(self.current(),old,self.f.evidence)['subject'],'person_instruction')

    def test_observed_task_saves_only_canonical_stage_and_derived_subject(self):
        previous=deepcopy(self.current()['tasks'][0]['process'])
        task=self.f.task()['task'];task['process']=[self.fact(),dict(self.fact('agent_execution','r2'),id='f2')]
        result=candidate_agent.dispatch(self.case,'observed_task',dict(task=task))
        self.assertEqual(result['rejected'],[])
        facts=self.current()['tasks'][0]['process']
        self.assertEqual(facts[:len(previous)],previous)
        self.assertEqual([(f['subject'],f['evidence_stage'])for f in facts[len(previous):]],
                         [('person_instruction','current_instruction'),('assistant_claim','agent_execution')])
        self.assertTrue(all('person_stage'not in f for f in facts))

    def test_all_attribution_conflicts_return_together_without_writing(self):
        saved=task_agent.state(self.case,self.f.evidence)
        # 第二个编号只用于原有检查点冲突的程序夹具，不授予正文或语义资格。
        second=deepcopy(saved['analysis']['input_attributions'][0]);second['event_id']='synthetic-second'
        saved['analysis']['input_attributions'].append(second)
        rows=deepcopy(saved['analysis']['input_attributions'])
        for row in rows:row['kind']='mixed'
        before=(self.case/'task-agent-staged.json').read_bytes()
        with self.assertRaisesRegex(ValueError,'全部冲突')as error:
            task_agent.save_attributions(self.case,self.f.evidence,saved,rows)
        conflicts=json.loads(str(error.exception).split('：',1)[1])
        self.assertEqual(len(conflicts),2);self.assertEqual({r['saved_kind']for r in conflicts},{'person_instruction'})
        self.assertEqual((self.case/'task-agent-staged.json').read_bytes(),before)
