"""行为前提、未知条件和等级映射的对抗验证；不代替真实语义校准。"""
import unittest
from copy import deepcopy
from pathlib import Path

from . import candidate_agent, candidate_decision as decision
from . import test_candidate as fixtures


def worksheet(code='P11'):
    ref=dict(event_id='r1',span_id='L1')
    value=dict(applicability='applicable',applicability_reason='当前任务确有该需要',scope_refs=[ref],
                behavior_status='observed',behavior_kind=decision.GATES[code][0][0],
                behavior_description='实际可观察行为',behavior_refs=[ref],
                requirements=[dict(condition=decision.policy()['required_core'][code],need_basis='criterion',assessment='met',
                                   support_refs=[ref],explanation='已有原文支持')],
                performance='ordinary',gap_level=None)
    if code=='P22':value['material_need']=dict(basis='task_specific_content',explanation='合成任务存在当前资料需要，仅验证合同',refs=[ref])
    return value


class DecisionTests(unittest.TestCase):
    def test_nonapplicable_blank_behavior_names_actual_field_without_inventing_behavior(self):
        row=worksheet('P22')
        row.update(applicability='not_applicable',behavior_status='unobserved',behavior_kind='none',
                   behavior_description='',behavior_refs=[],requirements=[])
        for empty in ['', '  ', '\n']:
            row['behavior_description']=empty
            with self.assertRaisesRegex(ValueError, 'decision.behavior_description须为1至500字'):
                decision.derive('P22',row)
            self.assertEqual(row['behavior_description'],empty)
        row['behavior_description']='当前没有材料准备行为，不把AI取得资料当成本人准备。'
        row['material_need']['basis']='no_existing_content_needed'
        self.assertEqual(decision.derive('P22',row),('not_applicable',None))

    def test_condition_error_names_index_and_unchanged_length_limit(self):
        row=worksheet();row['requirements'][0]['explanation']=''
        with self.assertRaisesRegex(ValueError,r'decision.requirements\[0\].explanation'):
            decision.derive('P11',row)
        row=worksheet();row['applicability_reason']='字'*501
        with self.assertRaisesRegex(ValueError,'decision.applicability_reason'):
            decision.derive('P11',row)

    def test_automatic_background_cannot_trigger_capability_even_with_user_protocol(self):
        analysis=dict(tasks=[dict(id='t',process=[
            dict(id='aux',subject='background',evidence_stage='background'),
            dict(id='business',subject='person_instruction',evidence_stage='current_instruction'),
            dict(id='unknown',subject='unknown',evidence_stage='unresolved')])])
        for key in ['aux','unknown']:
            with self.assertRaisesRegex(ValueError,'自动辅助'):
                candidate_agent.check_capability_triggers(analysis,[dict(task_id='t',trigger_fact_ids=[key])])
        candidate_agent.check_capability_triggers(analysis,[dict(task_id='t',trigger_fact_ids=['business'])])

    def test_wire_preserves_blank_lines_coordinates_and_special_spans(self):
        from .candidate_wire import encode, decode
        value=dict(records=[dict(event_id='r1',spans=[
            dict(span_id='L1',start=0,end=4,text='原文\n\n'),
            dict(span_id='L2',start=4,end=6,text='结束'),
            dict(span_id='X',start=6,end=6,text='',restricted=True)])])
        before=deepcopy(value);packed=encode(value)
        self.assertIn('span_columns',packed)
        self.assertEqual(decode(packed),before)
        self.assertEqual(encode(packed),packed)
        self.assertEqual(value,before)
        packed['records'][0]['spans'][0][1]=-1
        with self.assertRaisesRegex(ValueError,'编号、坐标或文字'):
            decode(packed)

    def test_fact_references_and_core_expand_without_inventing_judgments(self):
        from .candidate_payload import decision as expand
        row=worksheet();original=deepcopy(row)
        ref=row['scope_refs'][0];facts={'t1-f1':dict(refs=[ref])}
        row['scope_refs']=['t1-f1'];row['behavior_refs']=[dict(fact_id='t1-f1',ref_index=0)]
        row['requirements'][0].update(condition='@core',support_refs=['t1-f1'])
        self.assertEqual(expand('P11',row,facts),original)
        self.assertEqual(row['requirements'][0]['condition'],'@core')
        with self.assertRaisesRegex(ValueError,'不属于当前任务'):
            expand('P11',row,{'other-task':facts['t1-f1']})
        row['behavior_refs']=[dict(fact_id='t1-f1',ref_index=1)]
        with self.assertRaisesRegex(ValueError,'引用索引'):
            expand('P11',row,facts)

    def test_fact_expansion_reports_reference_limit_without_dropping_sources(self):
        from .candidate_payload import decision as expand
        row=worksheet();row['scope_refs']=['f1','f2']
        facts={key:dict(refs=[dict(event_id='r1',span_id='L'+str(n)) for n in values])
               for key,values in [('f1',[1,2]),('f2',[3,4])]}
        original=deepcopy(row)
        with self.assertRaisesRegex(ValueError,'scope_refs.*展开后超过三条'):
            expand('P11',row,facts)
        self.assertEqual(row,original)

    def test_material_path_cannot_replace_full_material_quality_condition(self):
        row=worksheet('P22');row['requirements'][0]['condition']='路径可定位'
        with self.assertRaisesRegex(ValueError,'不能缩减判据条件'):
            decision.derive('P22',row)

    def test_task_specific_conditions_cannot_omit_criterion_core(self):
        row=worksheet();row['requirements'][0]['need_basis']='user_requirement'
        with self.assertRaisesRegex(ValueError,'唯一required_core'):
            decision.derive('P11',row)

    def test_missing_evidence_is_not_basic_quality(self):
        row=worksheet();row['requirements'][0].update(assessment='unknown',support_refs=[])
        self.assertEqual(decision.derive('P11',row),('unobservable',None))

    def test_e23_scoring_requires_actual_task_need_but_does_not_force_applicability(self):
        row=worksheet('E23')
        with self.assertRaisesRegex(ValueError,'具体控制需要'):decision.derive('E23',row)
        row['requirements'].append(dict(condition='合成任务要求写入前确认待写入范围',need_basis='user_requirement',
            assessment='met',support_refs=row['scope_refs'],explanation='合成原文及实际确认均有依据'))
        self.assertEqual(decision.derive('E23',row),('scored',3))
        row['requirements'][1]['assessment']='observed_partial'
        self.assertEqual(decision.derive('E23',row),('scored',2))
        row['requirements'][1].update(assessment='unknown',support_refs=[])
        self.assertEqual(decision.derive('E23',row),('unobservable',None))
        row.update(applicability='not_applicable',behavior_status='unobserved',behavior_refs=[],requirements=[])
        self.assertEqual(decision.derive('E23',row),('not_applicable',None))

    def test_e13_requires_current_key_result_and_keeps_unsupported_claims_unknown(self):
        row=worksheet('E13')
        with self.assertRaisesRegex(ValueError,'具体关键要求及实际作用'):
            decision.derive('E13',row)

    def test_p22_separates_task_material_need_from_person_material_behavior(self):
        row=worksheet('P22');row['material_need']=dict(basis='task_specific_content',explanation='型号和数量依赖具体产品资料',refs=row['scope_refs'])
        self.assertEqual(decision.derive('P22',row),('scored',3))
        row['behavior_status']='unobserved';row['behavior_refs']=[];row['requirements']=[]
        self.assertEqual(decision.derive('P22',row),('unobservable',None))
        row['applicability']='not_applicable'
        with self.assertRaisesRegex(ValueError,'适用性须与任务资料需要一致'):
            decision.derive('P22',row)

    def test_e13_task_specific_requirement_remains_independent_from_p22_material_need(self):
        row=worksheet('E13')
        with self.assertRaisesRegex(ValueError,'具体关键要求及实际作用'):
            decision.derive('E13',row)
        row['requirements'].append(dict(condition='合成任务要求核实部件是否可替换，而非仅证明已给出答复',
            need_basis='user_requirement',assessment='unknown',support_refs=[],explanation='已有文本产物，但当前原文未核实关键机制，不能把答复自证为真实'))
        self.assertEqual(decision.derive('E13',row),('unobservable',None))

        row['requirements'][1].update(assessment='met',support_refs=row['scope_refs'])
        self.assertEqual(decision.derive('E13',row),('scored',3))
        row['requirements'][1]['assessment']='observed_partial'
        self.assertEqual(decision.derive('E13',row),('scored',2))

    def test_new_claim_policy_retains_all_core_anchors_and_p2_scope(self):
        import json
        old=json.loads((Path(__file__).resolve().parents[3]/'backend/internal/zhiyongli/process-decision-policy-20261208-v9.json').read_text())
        current=decision.policy()
        self.assertEqual(old['required_core'],current['required_core'])
        for code in current['gates']:
            if code not in {'E13','E23','M22'}:self.assertEqual(old['gates'][code],current['gates'][code])

    def test_selection_scope_preserves_all_24_gates_and_required_results_without_changing_policy(self):
        import json
        current=decision.policy();before=deepcopy(current);scope=decision.selection_scope()
        self.assertEqual(set(scope),{'version','gates','required_core'})
        self.assertEqual(len(scope['gates']),24);self.assertEqual(len(scope['required_core']),24)
        for key in scope:self.assertEqual(scope[key],current[key])
        self.assertEqual(decision.policy(),before)
        frozen=json.loads((Path(__file__).resolve().parents[3]/'backend/internal/zhiyongli/process-decision-policy-20261210-v12.json').read_text())
        self.assertEqual(current,frozen)

    def test_feedback_clarification_keeps_all_other_gates_and_numeric_anchors(self):
        import json
        previous=json.loads((Path(__file__).resolve().parents[3]/'backend/internal/zhiyongli/process-decision-policy-20261208-v11.json').read_text())
        current=decision.policy()
        self.assertEqual(previous['required_core'],current['required_core'])
        self.assertEqual([code for code in previous['gates'] if previous['gates'][code]!=current['gates'][code]],['M22'])
        self.assertTrue(set(previous['rules'])<set(current['rules']))

    def test_tool_regular_shape_adds_only_unused_gap_null_without_changing_quality(self):
        from . import candidate_payload
        original=worksheet();wire=deepcopy(original);del wire['gap_level']
        expanded=candidate_payload.decision('P11',wire,{})
        self.assertEqual(expanded,original);self.assertNotIn('gap_level',wire)
        wire['requirements'][0]['assessment']='unknown'
        self.assertEqual(decision.derive('P11',candidate_payload.decision('P11',wire,{})),('unobservable',None))
        wire['performance']='attributable_gap'
        with self.assertRaises(ValueError):candidate_payload.decision('P11',wire,{})
        wire=deepcopy(original);wire['gap_level']=1
        with self.assertRaisesRegex(ValueError,'归责等级'):candidate_payload.decision('P11',wire,{})

    def test_e23_relabeling_generic_core_is_not_a_task_specific_need(self):
        row=worksheet('E23');copy=deepcopy(row['requirements'][0]);copy['need_basis']='observed_context'
        row['requirements'].append(copy)
        with self.assertRaisesRegex(ValueError,'具体控制需要'):decision.derive('E23',row)

    def test_ordinary_adequacy_and_observed_partial_quality_are_separate(self):
        row=worksheet();self.assertEqual(decision.derive('P11',row),('scored',3))
        row['requirements'][0]['assessment']='observed_partial'
        self.assertEqual(decision.derive('P11',row),('scored',2))

    def test_not_applicable_and_unobserved_are_not_interchangeable(self):
        row=worksheet();row.update(behavior_status='unobserved',behavior_refs=[],requirements=[])
        self.assertEqual(decision.derive('P11',row),('unobservable',None))
        row['applicability']='not_applicable'
        self.assertEqual(decision.derive('P11',row),('not_applicable',None))

    def test_generic_delegation_does_not_prove_judgment_or_feedback(self):
        for code in ('J11','J12','J13','M21','M22'):
            row=worksheet(code);row['behavior_kind']='instruction'
            with self.assertRaisesRegex(ValueError,'要求行为类型'):
                decision.derive(code,row)

    def test_explicit_reasoned_choice_can_be_evaluated_in_initial_request(self):
        self.assertEqual(decision.derive('J11',worksheet('J11')),('scored',3))

    def test_path_reference_alone_does_not_prove_material_readiness(self):
        row=worksheet('P22');row['behavior_kind']='information_provision'
        with self.assertRaisesRegex(ValueError,'material_readiness'):
            decision.derive('P22',row)

    def test_no_material_need_cannot_also_have_required_conditions(self):
        row=worksheet('P22');row['applicability']='not_applicable'
        row['material_need']['basis']='no_existing_content_needed'
        with self.assertRaisesRegex(ValueError,'不适用不能同时'):
            decision.derive('P22',row)

    def test_unknown_cannot_be_overridden_by_excellence_or_attribution(self):
        for performance in ('exceptional','attributable_gap'):
            row=worksheet();row['requirements'][0]['assessment']='unknown';row['performance']=performance
            with self.assertRaisesRegex(ValueError,'缺证或不适用'):
                decision.derive('P11',row)

    def test_attributable_failure_requires_observed_partial(self):
        row=worksheet();row.update(performance='attributable_gap',gap_level=1)
        with self.assertRaisesRegex(ValueError,'先有已观察短缺'):
            decision.derive('P11',row)
        row['requirements'][0]['assessment']='observed_partial'
        self.assertEqual(decision.derive('P11',row),('scored',1))

    def test_known_conditions_require_source_support(self):
        row=worksheet();row['requirements'][0]['support_refs']=[]
        with self.assertRaisesRegex(ValueError,'均须有原文'):
            decision.derive('P11',row)


class DecisionIntegrationTests(unittest.TestCase):
    setUp=fixtures.CandidateTests.setUp
    setUpBase=fixtures.CandidateTests.setUpBase
    tearDown=fixtures.CandidateTests.tearDown
    task=fixtures.CandidateTests.task
    ref=fixtures.CandidateTests.ref
    observation=fixtures.CandidateTests.observation
    expose=fixtures.CandidateTests.expose
    group=fixtures.CandidateTests.group
    disposition=fixtures.CandidateTests.disposition
    freeze=fixtures.CandidateTests.freeze

    def arguments(self,code='P1'):
        rows=[]
        for index in (1,2,3):
            row=self.observation(code,index);row.pop('state');row.pop('level')
            row['decision']=worksheet(code+str(index))
            for name in ('scope_refs','behavior_refs'):
                row['decision'][name]=[self.reference]
            row['decision']['requirements'][0]['support_refs']=[self.reference]
            rows.append(row)
        return dict(item_code=code,observations=rows,capability_cases=[])

    def test_full_quality_path_derives_grade_and_keeps_decision(self):
        self.freeze();result=candidate_agent.dispatch(self.directory,'quality_item',self.arguments())
        self.assertEqual(result['score'],'85.0')
        import json
        item=json.loads((self.directory/'task-agent-staged.json').read_text())['items'][0]
        self.assertTrue(all(row['level']==3 and row['decision'] for row in item['quality_score']['observations']))

    def test_initial_grading_after_restore_requires_current_source_delivery(self):
        import shutil
        self.freeze();args=self.arguments();restored=self.root/'restored-grading'
        shutil.copytree(self.directory,restored)
        path=restored/'task-agent-staged.json';before=path.read_bytes()
        with self.assertRaisesRegex(ValueError,'当前判断会话'):
            candidate_agent.dispatch(restored,'quality_item',args)
        self.assertEqual(path.read_bytes(),before)
        page=candidate_agent.dispatch(restored,'saved_task',dict(task_id='t1',cursor=0))
        self.expose(restored,page)
        self.assertEqual(candidate_agent.dispatch(restored,'quality_item',args)['score'],'85.0')

    def test_quality_batch_preserves_individual_decisions_and_rejects_partial_writes(self):
        from .candidate_protocol import load
        self.freeze();path=self.directory/'task-agent-staged.json';before=path.read_bytes()
        def item(code):
            value=self.arguments(code)
            for row in value['observations']:row.pop('task_id')
            return value
        batch=dict(task_id='t1',items=[item('P1'),item('P2')])
        batch['items'][1]['observations'][0]['decision']['behavior_kind']='invalid'
        with self.assertRaises(ValueError):candidate_agent.dispatch(self.directory,'compact_quality_batch',batch)
        self.assertEqual(path.read_bytes(),before)
        batch['items'][1]=item('P2')
        mixed=deepcopy(batch);mixed['items'][0]['observations'][0]['task_id']='other'
        with self.assertRaisesRegex(ValueError,'顶层task_id'):
            candidate_agent.dispatch(self.directory,'compact_quality_batch',mixed)
        self.assertEqual(path.read_bytes(),before)
        result=candidate_agent.dispatch(self.directory,'compact_quality_batch',batch)
        self.assertEqual(result['saved'],['P1','P2'])
        items=load(path)['items'];self.assertEqual(sum(len(row['quality_score']['observations']) for row in items),6)
        self.assertTrue(all(row['level']==3 and row['decision'] for item in items for row in item['quality_score']['observations']))
        after=path.read_bytes()
        with self.assertRaises(ValueError):candidate_agent.dispatch(self.directory,'compact_quality_batch',batch)
        self.assertEqual(path.read_bytes(),after)

    def test_batch_reports_all_items_and_facets_without_partial_writes(self):
        self.freeze();path=self.directory/'task-agent-staged.json';before=path.read_bytes()
        batch=dict(task_id='t1',items=[self.arguments('P1'),self.arguments('P2')])
        for item in batch['items']:
            for row in item['observations']:
                row.pop('task_id')
                row['decision']['behavior_refs']=['missing:'+row['facet_code']]
        with self.assertRaises(ValueError) as stopped:
            candidate_agent.dispatch(self.directory,'compact_quality_batch',batch)
        for code in ['P11','P12','P13','P21','P22','P23']:
            self.assertIn(code,str(stopped.exception))
        self.assertEqual(path.read_bytes(),before)

    def test_compact_quality_still_validates_exposure_and_preserves_evidence_limits(self):
        from .candidate_protocol import load
        self.freeze();args=self.arguments()
        task=load(self.directory/'task-agent-staged.json')['analysis']['tasks'][0]
        fact_id=task['process'][0]['id']
        for row in args['observations']:
            row.pop('reason');row.pop('responsibility');row.pop('excellence')
            row['decision']['scope_refs']=[fact_id]
            row['decision']['behavior_refs']=[fact_id]
            row['decision']['requirements'][0].update(condition='@core',support_refs=[fact_id])
        result=candidate_agent.dispatch(self.directory,'compact_quality_item',args)
        self.assertEqual(result['score'],'85.0')
        rows=load(self.directory/'task-agent-staged.json')['items'][0]['quality_score']['observations']
        for before,after in zip(args['observations'],rows):
            self.assertEqual(after['evidence_state'],before['evidence_state'])
            self.assertEqual(after['evidence_note'],before['evidence_note'])
            self.assertEqual(after['limitations'],before['limitations'])
            self.assertEqual(after['decision']['scope_refs'],task['process'][0]['refs'])
            self.assertEqual(after['reason'],before['decision']['requirements'][0]['explanation'])

    def test_compact_path_cannot_accept_direct_grades_or_foreign_facts(self):
        self.freeze();args=self.arguments()
        args['observations'][0]['state']='scored'
        with self.assertRaisesRegex(ValueError,'不接收state/level'):
            candidate_agent.dispatch(self.directory,'compact_quality_item',args)
        args['observations'][0].pop('state')
        args['observations'][0]['decision']['scope_refs']=['foreign-task-fact']
        with self.assertRaisesRegex(ValueError,'不属于当前任务'):
            candidate_agent.dispatch(self.directory,'compact_quality_item',args)

    def test_direct_level_cannot_bypass_worksheet(self):
        self.freeze();args=self.arguments();args['observations'][0]['level']=4
        with self.assertRaisesRegex(ValueError,'不接收直接state/level'):
            candidate_agent.dispatch(self.directory,'quality_item',args)

    def test_all_semantic_errors_return_together_without_partial_scoring(self):
        self.freeze();args=self.arguments()
        for row in args['observations']:row['decision']['behavior_kind']='invalid_behavior'
        with self.assertRaises(ValueError) as raised:
            candidate_agent.dispatch(self.directory,'quality_item',args)
        for facet in ['P11','P12','P13']:self.assertIn('t1/'+facet,str(raised.exception))
        import json
        self.assertEqual(json.loads((self.directory/'task-agent-staged.json').read_text())['items'],[])

    def test_ai_text_cannot_prove_personal_judgment(self):
        self.group()
        record=self.evidence.dispatch('read',dict(event_id=self.ids[1],start=0,max_chars=1000),'ai-text.json')
        self.expose(self.directory,record)
        task=self.task()['task'];task['process'].append(dict(id='p2',subject='assistant_claim',evidence_stage='agent_execution',text='AI自报，不是本人判断',refs=[dict(event_id=record['event_id'],span_id=record['spans'][0]['span_id'])]))
        from .quality_agent import dispatch
        dispatch(self.directory,'task',dict(task=task,input_attributions=[]))
        self.freeze();args=self.arguments('J1')
        args['observations'][0]['decision']['behavior_refs']=[dict(event_id=record['event_id'],span_id=record['spans'][0]['span_id'])]
        with self.assertRaisesRegex(ValueError,'本人行为不能以AI'):
            candidate_agent.dispatch(self.directory,'quality_item',args)

    def test_occurrence_metadata_cannot_prove_quality(self):
        self.freeze();args=self.arguments()
        args['observations'][0]['decision']['scope_refs']=[dict(event_id='r1',observation='occurrence')]
        with self.assertRaisesRegex(ValueError,'不能用目录出现'):
            candidate_agent.dispatch(self.directory,'quality_item',args)


if __name__=='__main__':
    unittest.main()
