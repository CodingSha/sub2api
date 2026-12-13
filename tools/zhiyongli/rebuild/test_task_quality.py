"""验证逐任务计分、真实来源归属、补读与跨语言报告合同。"""
import copy
import json
import unittest
from pathlib import Path
from unittest.mock import patch

from . import test_task_agent as fixtures
from .quality_agent import dispatch
from .quality_rule import ITEM_CODES, VERSION, active
from .task_quality_scores import aggregate
from .timeline import digest
from .inventory import save


def items():
    return [dict(item_code=c,quality_score=dict(observations=[dict(task_id='t1',facet_code=c+str(i),state='scored',level=3)
            for i in (1,2,3)])) for c in ITEM_CODES]


class QualityCalculationTests(unittest.TestCase):
    def test_exact_hierarchy_weights_and_month_rating(self):
        rows=items();rows[0]['quality_score']['observations'][0]['level']=2
        value=aggregate(rows,is_month=True)
        self.assertEqual(value['items'][0]['exact'],'80')
        self.assertEqual(value['calculation']['exact'],'675/8')
        self.assertEqual(value['calculation']['score'],'84.4')
        self.assertEqual(value['calculation']['rating'],'L4')

    def test_partial_evidence_is_separate_from_performance(self):
        rows=items();rows[0]['quality_score']['observations'][0].update(state='unobservable',level=None)
        value=aggregate(rows)
        self.assertEqual(value['items'][0]['exact'],'85')
        self.assertEqual(value['items'][0]['facets'][0]['unobservable_tasks'],1)
        for row in rows[-2:]:
            for ob in row['quality_score']['observations']:ob.update(state='unobservable',level=None)
        self.assertEqual(aggregate(rows)['calculation']['status'],'observation_only')
        self.assertIsNone(aggregate(rows)['calculation']['score'])
        self.assertEqual(aggregate(rows,source_complete=False)['calculation']['status'],'data_pending')

    def test_duplicate_and_missing_evidence_cannot_add_score(self):
        rows=items();rows[0]['quality_score']['observations'].append(copy.deepcopy(rows[0]['quality_score']['observations'][0]))
        with self.assertRaisesRegex(ValueError,'重复'):aggregate(rows)
        rows=items();rows[0]['quality_score']['observations'][0].update(state='unobservable')
        with self.assertRaisesRegex(ValueError,'补等级'):aggregate(rows)

    def test_necessary_gap_is_not_hidden_by_average(self):
        rows=items();rows[0]['quality_score']['observations'][0]['level']=1
        value=aggregate(rows)
        self.assertEqual(value['items'][0]['exact'],'40')
        self.assertEqual(value['calculation']['dimensions'][0]['exact'],'40')
        self.assertEqual(value['calculation']['exact'],'295/4')


class QualityAgentTests(unittest.TestCase):
    setUpBase=fixtures.TaskAgentTests.setUp
    tearDown=fixtures.TaskAgentTests.tearDown
    task=fixtures.TaskAgentTests.task
    def ref(self,event=0,quote='只检查',start=0):
        value=self.evidence.dispatch('read',dict(event_id=self.ids[event],start=0,max_chars=1000),'ref-'+str(event)+'.json')
        return dict(event_id=self.ids[event],span_id=value['spans'][0]['span_id'])

    def setUp(self):
        self.setUpBase()
        from .evidence import Evidence, freeze_period
        self.evidence.close();self.directory=self.root/'period'
        freeze_period(self.root/'timeline.sqlite',self.root/'source.sqlite',self.directory,'fixture',
                      '2026-11-02T00:00:00+08:00','2026-11-09T00:00:00+08:00',[179,230])
        self.evidence=Evidence(self.directory);self.ids=list(self.evidence.aliases)
        from .task_index import build
        build(self.directory);self.evidence.dispatch('window',{},'source.json')
        save(self.directory/'quality-rule.json',dict(rule_id=VERSION))
        save(self.directory/'implementation-manifest.json',dict(files={'synthetic_fixture':'test'}))
        dispatch(self.directory,'task',self.task())

    def observation(self,code,i=1):
        return dict(task_id='t1',facet_code=code+str(i),state='scored',level=3,reason='合成测试：检查范围明确',
            fact_ids=['t1:p1'],context_fact_ids=[],evidence_state='sufficient',evidence_note='仅验证合同，不作为员工评审',
            limitations=[],responsibility=None,excellence=None)

    def save(self,code):
        return dispatch(self.directory,'quality_item',dict(item_code=code,observations=[self.observation(code,i) for i in (1,2,3)],capability_cases=[]))

    def test_criterion_requires_real_primary_actor_and_complete_task_facets(self):
        args=dict(item_code='P1',observations=[self.observation('P1')],capability_cases=[])
        with self.assertRaisesRegex(ValueError,'三个判据'):dispatch(self.directory,'quality_item',args)
        args['observations']=[self.observation('P1',i) for i in (1,2,3)]
        args['observations'][0]['fact_ids']=['invented']
        with self.assertRaisesRegex(ValueError,'已保存事实'):dispatch(self.directory,'quality_item',args)

    def test_primary_diagnostic_only_rejects_material_not_eligible_feedback(self):
        from .quality_agent import observation
        saved=json.loads((self.directory/'task-agent-staged.json').read_text())
        fact=saved['analysis']['tasks'][0]['process'][0]
        fact.update(evidence_stage='feedback_response')
        material=dict(copy.deepcopy(fact),id='t1:material',subject='submitted_material',evidence_stage='provided_material')
        saved['analysis']['tasks'][0]['process'].append(material)
        row=self.observation('E2',2);row['fact_ids']=[fact['id'],material['id']]
        before=copy.deepcopy(saved)
        with self.assertRaises(ValueError) as error:observation(self.evidence,saved,'E2',row,{})
        self.assertIn('t1:material=submitted_material/provided_material',str(error.exception))
        self.assertNotIn(fact['id']+'=',str(error.exception))
        row['fact_ids']=[fact['id']];row['context_fact_ids']=[material['id']]
        self.assertEqual(observation(self.evidence,saved,'E2',row,{})['level'],3)
        self.assertEqual(saved,before)

    def test_non_scored_evidence_is_not_narrowed_by_primary_score_eligibility(self):
        from .quality_agent import observation
        saved=json.loads((self.directory/'task-agent-staged.json').read_text())
        fact=saved['analysis']['tasks'][0]['process'][0]
        fact.update(subject='submitted_material',evidence_stage='provided_material')
        for state in ('unobservable','not_applicable'):
            row=dict(self.observation('E1',2),state=state,level=None)
            result=observation(self.evidence,saved,'E1',row,{})
            self.assertEqual(result['fact_ids'],[fact['id']])
            self.assertEqual(result['state'],state)
            self.assertIsNone(result['level'])

    def test_append_after_scoring_keeps_prior_evidence_and_header(self):
        self.save('P1');task=self.task();new=copy.deepcopy(task['task']['process'][0]);new['id']='p2'
        task['task']['process'].append(new)
        dispatch(self.directory,'task',task)
        self.assertEqual(len(json.loads((self.directory/'task-agent-staged.json').read_text())['analysis']['tasks'][0]['process']),2)
        task['task']['title']='改写已评分任务'
        with self.assertRaisesRegex(ValueError,'不能改写'):dispatch(self.directory,'task',task)

    def test_highest_level_requires_actual_gain_and_cannot_reuse_it(self):
        args=dict(item_code='P1',observations=[self.observation('P1',i) for i in (1,2,3)],capability_cases=[])
        args['observations'][0]['level']=4
        with self.assertRaises((ValueError,TypeError)):dispatch(self.directory,'quality_item',args)
        args['observations'][0]['level']=1
        with self.assertRaises((ValueError,TypeError)):dispatch(self.directory,'quality_item',args)

    def test_unknown_rule_never_falls_back_to_history(self):
        save(self.directory/'quality-rule.json',dict(rule_id='unknown'))
        with self.assertRaisesRegex(ValueError,'未登记'):active(self.directory)

    def test_existing_task_cannot_be_hidden_behind_empty_observations(self):
        with self.assertRaisesRegex(ValueError,'空判据'):
            dispatch(self.directory,'quality_item',dict(item_code='E1',observations=[],capability_cases=[]))
        self.assertEqual(json.loads((self.directory/'task-agent-staged.json').read_text())['items'],[])

    def test_overview_delivers_all_criteria_within_one_page(self):
        result=dispatch(self.directory,'overview',{})
        self.assertEqual(len(result['rubric']['quality_facets']),24)
        self.assertLess(len(json.dumps(result,ensure_ascii=False).encode()),24000)

    def test_all_invalid_observations_are_returned_without_partial_scoring(self):
        rows=[self.observation('P1',i) for i in (1,2,3)]
        rows[0]['fact_ids']=['missing_a'];rows[1]['fact_ids']=['missing_b']
        with self.assertRaises(ValueError) as error:
            dispatch(self.directory,'quality_item',dict(item_code='P1',observations=rows,capability_cases=[]))
        self.assertIn('T1',str(error.exception).upper())
        self.assertIn('P11',str(error.exception));self.assertIn('P12',str(error.exception))
        saved=json.loads((self.directory/'task-agent-staged.json').read_text())
        self.assertEqual(saved['items'],[])

    def report(self,workflow=False):
        for code in ITEM_CODES[:6]:self.save(code)
        task=self.task()['task'];fact=copy.deepcopy(task['process'][0])
        fact.update(id='p2',subject='assistant_claim',evidence_stage='agent_execution',refs=[self.ref(event=1,quote='已经部署')])
        task['process'].append(fact);dispatch(self.directory,'task',dict(task=task,input_attributions=[]))
        case=dict(id='c1',task_id='t1',capability_kind='direct_model',capability_name='模型直接分析',
            workflow_origin='none',trigger_mode='direct_request',trigger='只检查',trigger_fact_ids=['t1:p1'],
            definition='普通分析',definition_fact_ids=[],execution_state='partial',steps=[],execution_fact_ids=['t1:p2'],
            effect='收到分析回复，不认定已部署',limitations=[])
        if workflow:
            case.update(workflow_origin='agent_planned',steps=[dict(name='接收检查范围',state='invoked',fact_ids=['t1:p1']),
                dict(name='回复分析结果',state='partial',fact_ids=['t1:p2'])])
        obs=[self.observation('E1',i) for i in (1,2,3)]
        for ob in obs:ob['context_fact_ids']=['t1:p2']
        dispatch(self.directory,'quality_item',dict(item_code='E1',observations=obs,capability_cases=[case]))
        for term in ['检查','修改']:dispatch(self.directory,'search',dict(item_code='E2',terms=[term],cursor=0))
        obs=[self.observation('E2',i) if workflow else dict(self.observation('E2',i),state='not_applicable',level=None) for i in (1,2,3)]
        dispatch(self.directory,'quality_item',dict(item_code='E2',observations=obs,capability_cases=[]))
        dispatch(self.directory,'quality_finish',dict(summary='合成测试报告，不属于真实员工成绩',limitations=[]))
        return json.loads((self.directory/'report.json').read_text())

    def test_report_keeps_calculation_and_source_links(self):
        value=self.report();self.assertEqual(value['calculation']['score'],'85.0')
        self.assertEqual(len(value['rule']['quality_facets']),24)
        self.assertTrue(value['items'][0]['quality_score']['observations'][0]['refs'][0] in value['citations'])

    def test_report_rejects_receipt_changed_during_assembly_before_saving(self):
        from . import report
        directory=self.directory
        class ChangedReceipt(report.Evidence):
            def cite(self,ref):
                result=super().cite(ref)
                if not getattr(self,'changed',False):
                    path=next((directory/'reads').glob('*.json'))
                    # 正文仍可解析且语义不变，原证明在校验中被写过也必须拒绝。
                    path.write_bytes(path.read_bytes()+b' ')
                    self.changed=True
                return result
        with patch.object(report,'Evidence',ChangedReceipt):
            with self.assertRaisesRegex(ValueError,'校验期间读取或暴露回执发生变化'):
                self.report()
        self.assertFalse((directory/'submitted.json').exists())
        self.assertFalse((directory/'report.json').exists())
        self.assertEqual(len(json.loads((directory/'task-agent-staged.json').read_text())['items']),8)

    def test_workflow_reuses_checked_capability_without_resubmitting_case(self):
        value=self.report(workflow=True)
        e1,e2=value['items'][-2:]
        self.assertEqual(e2['efficiency_cases'],e1['efficiency_cases'])
        self.assertTrue(all(row['case_ids']==['c1'] for row in e2['quality_score']['observations']))


def export_fixture(path):
    from .backend_bundle import convert
    case=QualityAgentTests();case.setUp()
    try:
        report=case.report()
        report.update(version='zhiyongli-process-report-20261129.3',status='validated',model_settings=dict(reasoning_effort='high'),
            execution_proof=dict(runtime='pi',runtime_version='1.6.1',ledger_sha256='d'*64,requests=1))
        report['source']['user_id']='2';report.pop('sha256');report['sha256']=digest(report)
        save(Path(path),convert(report,user_email='synthetic@example.test'))
    finally:case.tearDown()


if __name__=='__main__':unittest.main()
