"""验证定向E规则的取证边界及P/M/J冻结，不以工具名称代替执行证据。"""
import copy
import unittest
from unittest.mock import patch

from . import test_evidence as fixtures
from .efficiency import prepare,dispatch,validate_case,compose
from .inventory import save
from .rules import ASPECT_CANDIDATE,EFFICIENCY_CANDIDATE,rubric
from .scores import weekly
from .task_index import build
from .timeline import digest


class EfficiencyTests(unittest.TestCase):
    def setUp(self):
        fixtures.EvidenceTests.setUp(self);build(self.root/'scope')
        rule=rubric(ASPECT_CANDIDATE)
        items=[dict(item_code=r['item_code'],name=r['name'],criterion=r['criterion'],state='scored',score=80,
                    necessary_gap=False,blocking=False,summary='原判断',band_reason='原依据',adjacent_band_reason=None,
                    assessments=[],linked_items=[],limitations=[]) for r in rule['items']]
        self.baseline=dict(version='zhiyongli-process-report-20261129.3',status='validated',model='deepseek-v4.1-flash-local',
            period=dict(start='2026-11-02T00:00:00+08:00',end='2026-11-09T00:00:00+08:00'),summary='原报告',
            source=dict(case_id=self.evidence.manifest['case_id'],user_id='fixture'),rule=rule,items=items,
            calculation=weekly(items,source_complete=True),tasks=[],citations={},sha256='a'*64)
        save(self.root/'baseline.json',self.baseline);self.directory=self.root/'target'
        prepare(self.root/'scope',self.root/'baseline.json',self.directory)
        self.evidence.close();from .evidence import Evidence
        self.evidence=Evidence(self.directory)
        records=[self.evidence.dispatch('read',dict(event_id=event,start=0,max_chars=1000),event+'.json') for event in ['r1','r2']]
        self.references=[dict(event_id=r['event_id'],span_id=r['spans'][0]['span_id']) for r in records]

    def tearDown(self):fixtures.EvidenceTests.tearDown(self)

    def case(self):
        return dict(id='case1',task='检查问题',goal='检查边界',capability_kind='direct_model',capability_name='模型直接分析',
            workflow_origin='none',trigger_mode='direct_request',trigger='只检查，不修改',trigger_refs=[self.references[0]],
            definition='普通对话分析',definition_refs=[],execution_state='partial',steps=[],
            execution_refs=[self.references[1]],effect='直接响应检查要求；AI自报部署不追认为事实',limitations=['未见工具执行结果'])

    def item(self,code,scored):
        return dict(item_code=code,state='scored' if scored else 'unobservable',score=80 if scored else None,
            summary='实际相称的能力应用' if scored else '没有工作流过程依据',band_reason='只按已核作用评价',
            case_ids=['case1'] if scored else [],limitations=[],responsibility=None)

    def test_new_rule_preserves_pmj_and_legacy_definition(self):
        old=rubric(ASPECT_CANDIDATE);new=rubric(EFFICIENCY_CANDIDATE)
        self.assertEqual(old['items'][:6],new['items'][:6])
        self.assertEqual(old['items'][7]['name'],'资产与流程复用')
        self.assertEqual(new['items'][7]['name'],'工作流应用')

    def test_automatic_selection_does_not_require_a_named_user_command(self):
        value=self.case();value['trigger_mode']='agent_selected'
        self.assertEqual(validate_case(self.evidence,value)['trigger_mode'],'agent_selected')

    def test_ai_claim_is_not_a_skill_execution_receipt(self):
        value=self.case();value.update(capability_kind='skill',capability_name='检查技能',execution_state='completed')
        with self.assertRaisesRegex(ValueError,'AI自报'):validate_case(self.evidence,value)

    def test_tool_result_cannot_be_used_as_personal_trigger(self):
        original = self.evidence._header
        def tool_header(row):
            return dict(original(row), kind='tool_result', protocol_role='tool')
        with patch.object(self.evidence, '_header', side_effect=tool_header):
            with self.assertRaisesRegex(ValueError, '不能替代本人'):
                validate_case(self.evidence, self.case())

    def test_saved_short_quotes_keep_source_validation_and_actor_boundary(self):
        value=self.case()
        for key in ['trigger_refs','execution_refs']:
            value[key]=[dict(event_id=ref['event_id'],quote=self.evidence.cite(ref)['quote']) for ref in value[key]]
        self.assertEqual(validate_case(self.evidence,value,saved_facts=True)['execution_state'],'partial')
        with self.assertRaises(ValueError):validate_case(self.evidence,value)
        forged=copy.deepcopy(value);forged['execution_refs'][0]['quote']+='捏造内容'
        with self.assertRaises(ValueError):validate_case(self.evidence,forged,saved_facts=True)
        claimed=copy.deepcopy(value);claimed.update(capability_kind='skill',execution_state='completed')
        with self.assertRaisesRegex(ValueError,'AI自报'):validate_case(self.evidence,claimed,saved_facts=True)

    def test_background_delegation_requires_configuration_evidence(self):
        value=self.case();value['trigger_mode']='standing_delegation'
        with self.assertRaisesRegex(ValueError,'有效配置'):validate_case(self.evidence,value)

    def test_atomic_material_use_cannot_become_workflow_score(self):
        dispatch(self.directory,'case',dict(case=self.case()))
        with self.assertRaisesRegex(ValueError,'流程步骤'):dispatch(self.directory,'item',self.item('E2',True))

    def test_unchanged_pmj_and_missing_e2_do_not_become_zero(self):
        before=copy.deepcopy(self.baseline);dispatch(self.directory,'case',dict(case=self.case()))
        dispatch(self.directory,'item',self.item('E1',True));dispatch(self.directory,'item',self.item('E2',False))
        result=compose(self.directory,self.evidence,'本次只重评E，其余维度沿用')
        self.assertEqual(result['items'][:6],before['items'][:6])
        self.assertEqual(result['calculation']['dimensions'][:3],before['calculation']['dimensions'][:3])
        self.assertEqual(result['calculation']['dimensions'][3]['score'],'80.0')
        self.assertIsNone(result['items'][-1]['score'])
        self.assertEqual(self.baseline,before)
        self.assertEqual(result['sha256'],digest({k:v for k,v in result.items() if k!='sha256'}))

    def test_search_is_parameter_bound_and_reading_still_required(self):
        result=dispatch(self.directory,'search',dict(terms=["' OR 1=1 --"],cursor=0))
        self.assertEqual(result['inputs'],[]);self.assertEqual(result['capabilities'],[])
        value=self.case();value['trigger_refs'][0]['span_id']='不存在的片段'
        with self.assertRaises(ValueError):validate_case(self.evidence,value)

    def test_reading_closes_before_budget_exhaustion_without_losing_cases(self):
        dispatch(self.directory,'case',dict(case=self.case()))
        save(self.directory/'run-state.json',dict(requests=28,resume_requests=0,request_limit=36))
        result=dispatch(self.directory,'read',dict(event_id='r1',start=0,max_chars=6000))
        self.assertEqual(result['phase'],'assessment')
        self.assertEqual(result['saved_cases'],['case1'])
        progress=dispatch(self.directory,'progress',{})
        self.assertEqual(progress['cases'][0],self.case())
        self.assertEqual(progress['remaining_requests'],8)
