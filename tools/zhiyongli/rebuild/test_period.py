"""周期不能借用别人的事实、遗漏分区、伪造档位或靠缺维生成低分。"""
import json
import copy
from pathlib import Path
import subprocess
import unittest

from . import test_evidence as fixtures
from .analysis import submit
from .evidence import Evidence,freeze,freeze_period
from .period import dispatch,prepare,fact_page
from .rules import REFERENCE,CANDIDATE,STAGED_CANDIDATE,FACT_CANDIDATE,REVIEWED_CANDIDATE,FACTUAL_CANDIDATE,OBSERVED_CANDIDATE,FOCUSED_CANDIDATE,SCOPED_CANDIDATE,ASPECT_CANDIDATE,rubric
from .report import build as build_report
from .resume import prepare as resume,verify as verify_resume


class PeriodTests(unittest.TestCase):
    def setUp(self):
        fixtures.EvidenceTests.setUp(self)
        self.evidence.dispatch('window',{},'window.json')
        submit(fixtures.EvidenceTests.value(self),self.evidence)
        parent=self.root/'scope'
        (parent/'run-state.json').write_text(json.dumps(dict(runtime='pi',model='deepseek-v4.1-flash-local',requests=1,state='completed')))
        (parent/'request-1.json').write_text('{"payload":{"model":"deepseek-v4.1-flash-local"}}')
        (parent/'response-1.json').write_text('{"stopReason":"stop"}')
        self.period=self.root/'period'
        freeze_period(self.root/'timeline.sqlite',self.root/'source.sqlite',self.period,'fixture',
            '2026-11-02T00:00:00+08:00','2026-11-09T00:00:00+08:00',[179,230])
        prepare(self.period,[parent],REFERENCE,source_complete=True)
        dispatch(self.period,'read',{});dispatch(self.period,'facts',dict(batch_id='f1'))

    def ref(self,*args,**kwargs):return fixtures.EvidenceTests.ref(self,*args,**kwargs)
    def tearDown(self):fixtures.EvidenceTests.tearDown(self)

    def item(self,code,score=None):
        judgments=[]
        if score is not None:
            judgments=[dict(id=code+'-behavior',task_id='f1:t1',need='检查边界需要明确',behavior='本人限定只检查',
                reason='限制清楚可执行',effect='support',support=[self.ref()],counter=[],responsibility=None,limitations=[])]
            dispatch(self.period,'behaviors',dict(items=[dict(judgments[0],item_code=code)]))
        return dict(item_code=code,state='scored' if score is not None else 'no_opportunity',score=score,
            necessary_gap=False,blocking=False,summary='本期已核范围说明',band_reason='具体要求与行为相称',
            adjacent_band_reason='没有足够事实证实更高档，不推为本人不足',behavior_ids=[row['id'] for row in judgments],linked_items=[],limitations=[])

    def test_missing_dimension_preserves_observed_score_without_zero(self):
        for row in rubric(REFERENCE)['items']:
            dispatch(self.period,'item',dict(item=self.item(row['item_code'],80 if row['item_code']=='P1' else None)))
        result=dispatch(self.period,'finish',dict(summary='只可评价已核范围，缺维不出总分',limitations=[]))
        self.assertEqual(result['calculation']['status'],'observation_only')
        self.assertIsNone(result['calculation']['score'])
        self.assertEqual(result['calculation']['dimensions'][0]['score'],'80.0')

    def test_combined_item_rejection_does_not_leave_orphan_behavior(self):
        behavior=dict(id='atomic-P1',task_id='f1:t1',item_code='P1',need='检查边界需要明确',
            behavior='本人限定只检查',reason='限制清楚可执行',effect='support',support=[self.ref()],
            counter=[],responsibility=None,limitations=[])
        item=dict(self.item('P1'),state='scored',score=55,behavior_ids=['atomic-P1'])
        with self.assertRaises(ValueError):dispatch(self.period,'assess',dict(behaviors=[behavior],item=item))
        self.assertFalse((self.period/'period-staged.json').exists())
        self.assertFalse(list((self.period/'behavior-stages').glob('*.json')))
        item['score']=80
        dispatch(self.period,'assess',dict(behaviors=[behavior],item=item))
        original=(self.period/'period-staged.json').read_bytes()
        other=dict(behavior,id='atomic-P2',item_code='P2',behavior='本人明确限定修改范围')
        bad=dict(self.item('P2'),state='scored',score=55,behavior_ids=['atomic-P2'])
        with self.assertRaises(ValueError):dispatch(self.period,'assess',dict(behaviors=[other],item=bad))
        self.assertEqual((self.period/'period-staged.json').read_bytes(),original)

    def test_old_facts_cannot_silently_gain_new_human_interaction_interpretation(self):
        from .evidence import INTERACTION_POLICY
        target=self.root/'new-interaction-period'
        freeze_period(self.root/'timeline.sqlite',self.root/'source.sqlite',target,'fixture',
            '2026-11-02T00:00:00+08:00','2026-11-09T00:00:00+08:00',[179,230],interaction_policy=INTERACTION_POLICY)
        with self.assertRaisesRegex(ValueError,'人机问答来源合同不一致'):
            prepare(target,[self.root/'scope'],REFERENCE,source_complete=True)

    def test_sequential_item_delivery_cannot_skip_or_rewrite_saved_item(self):
        target=self.root/'sequential-period'
        freeze_period(self.root/'timeline.sqlite',self.root/'source.sqlite',target,'fixture',
            '2026-11-02T00:00:00+08:00','2026-11-09T00:00:00+08:00',[179,230])
        prepare(target,[self.root/'scope'],FACT_CANDIDATE,source_complete=True,sequential_items=True)
        first=dispatch(target,'read',{})
        self.assertEqual(first['active_item_code'],'P1')
        self.assertEqual([row['item_code'] for row in first['rubric']['items']],['P1'])
        dispatch(target,'facts',dict(batch_id='f1'))
        with self.assertRaisesRegex(ValueError,'只能保存当前分项'):
            dispatch(target,'item',dict(item=self.item('P2')))
        result=dispatch(target,'item',dict(item=self.item('P1')))
        self.assertEqual(result['next_item_code'],'P2')
        with self.assertRaisesRegex(ValueError,'当前分项判据尚未交付'):
            dispatch(target,'item',dict(item=self.item('P2')))
        second=dispatch(target,'read',{})
        self.assertEqual(second['active_item_code'],'P2')
        dispatch(target,'item',dict(item=self.item('P2')))
        with self.assertRaisesRegex(ValueError,'只能保存当前分项'):
            dispatch(target,'item',dict(item=self.item('P1')))

    def test_omitted_items_or_unread_facts_cannot_finish(self):
        with self.assertRaisesRegex(ValueError,'分项缺失'):
            dispatch(self.period,'finish',dict(summary='不完整',limitations=[]))
        for row in rubric(REFERENCE)['items']:dispatch(self.period,'item',dict(item=self.item(row['item_code'])))
        for p in (self.period/'reads').glob('period-facts-*'):p.unlink()
        with self.assertRaisesRegex(ValueError,'逐项交付'):
            dispatch(self.period,'finish',dict(summary='没有材料',limitations=[]))

    def test_low_score_requires_person_responsibility_not_absence(self):
        row=self.item('P1',60)
        with self.assertRaisesRegex(ValueError,'可归责不足'):
            dispatch(self.period,'item',dict(item=row))
        staged=json.loads((self.period/'period-staged.json').read_text())
        behavior=staged['behaviors'][row['behavior_ids'][0]];behavior['effect']='shortfall'
        with self.assertRaisesRegex(ValueError,'结构字段'):
            dispatch(self.period,'behaviors',dict(items=[behavior]))

    def test_same_behavior_cannot_score_in_another_item(self):
        row=self.item('P1',80);row['item_code']='M1'
        with self.assertRaisesRegex(ValueError,'主归其他'):
            dispatch(self.period,'item',dict(item=row))

    def test_duplicate_description_cannot_be_registered_with_new_id(self):
        self.item('P1',80)
        staged=json.loads((self.period/'period-staged.json').read_text())
        behavior=dict(next(iter(staged['behaviors'].values())),id='different-id')
        with self.assertRaisesRegex(ValueError,'相同行为已登记'):
            dispatch(self.period,'behaviors',dict(items=[behavior]))

    def test_stage_rules_allow_check_design_but_reject_future_reuse_claim(self):
        scope=self.root/'stage-rule';scope.mkdir()
        (scope/'manifest.json').write_text((self.period/'manifest.json').read_text())
        prepare(scope,[self.root/'scope'],STAGED_CANDIDATE,source_complete=True)
        dispatch(scope,'read',{});dispatch(scope,'facts',dict(batch_id='f1'))
        behavior=dict(id='check',task_id='f1:t1',item_code='J2',evidence_stage='test_design',need='核对检查边界',
            behavior='本人安排只检查不改动',reason='检查边界可以按原文核对',effect='support',support=[self.ref()],
            counter=[],responsibility=None,limitations=[])
        dispatch(scope,'behaviors',dict(items=[behavior]))
        future=dict(behavior,id='future',item_code='E2',evidence_stage='future_requirement')
        with self.assertRaisesRegex(ValueError,'不接受该证据阶段'):
            dispatch(scope,'behaviors',dict(items=[future]))
        facets=rubric(STAGED_CANDIDATE)['items'][5]['observation_facets']
        self.assertFalse(facets[0]['execution_required'])

    def fact_stage_scope(self,mutate=None,review_stage=None,review_issues=None,compact=False,rule_id=None):
        parent=self.root/'new-facts'
        freeze(self.root/'timeline.sqlite',parent,'fixture','session')
        evidence=Evidence(parent)
        try:
            evidence.dispatch('window',{},'window.json')
            value=fixtures.EvidenceTests.value(self)
            if mutate:mutate(value)
            submit(value,evidence)
        finally:evidence.close()
        for name in ('run-state.json','request-1.json','response-1.json'):
            (parent/name).write_text((self.root/'scope'/name).read_text())
        review_dirs=None
        if review_stage:
            from .review import packet,dispatch as review_dispatch
            review_dir=self.root/'fact-review';review_dir.mkdir()
            (review_dir/'manifest.json').write_text((parent/'manifest.json').read_text())
            packet(parent,review_dir,page_size=None);review_dispatch(review_dir,'read',{})
            targets=[('input',row['event_id']) for row in value['input_attributions']]+[('task',row['id']) for row in value['tasks']]
            stages={task['id']+'/'+fact['id']:fact['evidence_stage'] for task in value['tasks'] for fact in task['process']}
            targets += [('fact',key) for key in stages]
            findings=[]
            for kind,target in targets:
                proposed=review_stage if target=='t1/p1' else stages.get(target)
                issues=(review_issues if review_issues is not None else ['criterion'] if proposed!=stages[target] else []) if kind=='fact' else []
                findings.append(dict(target_type=kind,target_id=target,status='revise' if issues else 'supported',
                    reason='保留两种事实解释',issues=issues,source_ids=['c1'],
                    stage_check=dict(stage=proposed,reason='独立核对阶段') if kind=='fact' else None,band_check=None))
            review_dispatch(review_dir,'submit',dict(findings=findings,limitations=[]))
            for name in ('run-state.json','request-1.json','response-1.json'):
                (review_dir/name).write_text((self.root/'scope'/name).read_text())
            review_dirs=[review_dir]
        scope=self.root/'fact-stage-period';scope.mkdir()
        (scope/'manifest.json').write_text((self.period/'manifest.json').read_text())
        prepare(scope,[parent],rule_id or (FACTUAL_CANDIDATE if compact else REVIEWED_CANDIDATE if review_stage else FACT_CANDIDATE),
                source_complete=True,fact_review_directories=review_dirs)
        dispatch(scope,'read',{});dispatch(scope,'facts',dict(batch_id='f1'))
        return scope

    def fact_behavior(self,**changes):
        return dict(dict(id='fact-behavior',task_id='f1:t1',item_code='J2',fact_ids=['f1:t1:p1'],need='明确检查边界',
            behavior='本人安排只检查',reason='该安排可由已读原文核对',effect='support',support=[self.ref()],
            counter=[],responsibility=None,limitations=[]),**changes)

    def test_fact_stage_inherits_unexecuted_check_design(self):
        def design(value):value['tasks'][0]['process'][0]['evidence_stage']='test_design'
        scope=self.fact_stage_scope(design)
        dispatch(scope,'behaviors',dict(items=[self.fact_behavior()]))
        saved=json.loads((scope/'period-staged.json').read_text())['behaviors']['fact-behavior']
        self.assertEqual(saved['evidence_stage'],'test_design')
        self.assertEqual(saved['fact_ids'],['f1:t1:p1'])
        with self.assertRaisesRegex(ValueError,'结构字段'):
            dispatch(scope,'behaviors',dict(items=[self.fact_behavior(evidence_stage='current_instruction')]))

    def test_scoring_cannot_relabel_future_fact_to_actual_reuse(self):
        def future(value):value['tasks'][0]['process'][0]['evidence_stage']='future_requirement'
        scope=self.fact_stage_scope(future)
        with self.assertRaisesRegex(ValueError,'阶段归属事实层'):
            dispatch(scope,'behaviors',dict(items=[self.fact_behavior(item_code='E2')]))

    def test_fact_from_another_task_cannot_support_behavior(self):
        scope=self.fact_stage_scope()
        with self.assertRaisesRegex(ValueError,'本任务事实层'):
            dispatch(scope,'behaviors',dict(items=[self.fact_behavior(task_id='f1:other')]))

    def test_allowed_stage_cannot_be_borrowed_for_another_source_passage(self):
        scope=self.fact_stage_scope()
        evidence=Evidence(scope)
        try:evidence.dispatch('window',{},'extra-read.json')
        finally:evidence.close()
        with self.assertRaisesRegex(ValueError,'未对应引用事实|超出所引用事实'):
            dispatch(scope,'behaviors',dict(items=[self.fact_behavior(support=[self.ref(quote='不修改',start=4)])]))

    def test_duplicate_fact_ids_are_rejected(self):
        scope=self.fact_stage_scope()
        with self.assertRaisesRegex(ValueError,'事实编号重复'):
            dispatch(scope,'behaviors',dict(items=[self.fact_behavior(fact_ids=['f1:t1:p1']*2)]))

    def test_stage_disagreement_preserves_both_interpretations_and_limits_use(self):
        scope=self.fact_stage_scope(review_stage='future_requirement')
        before=json.loads((self.root/'new-facts/submitted.json').read_text())
        with self.assertRaisesRegex(ValueError,'引用的事实阶段'):
            dispatch(scope,'behaviors',dict(items=[self.fact_behavior(item_code='M2')]))
        dispatch(scope,'behaviors',dict(items=[self.fact_behavior(item_code='P1')]))
        staged=json.loads((scope/'period-staged.json').read_text())
        self.assertEqual(staged['behaviors']['fact-behavior']['evidence_stage'],'mixed')
        self.assertEqual(json.loads((self.root/'new-facts/submitted.json').read_text()),before)
        packet=json.loads((scope/'period-packet.json').read_text())
        self.assertEqual(packet['fact_constraints']['f1:t1:p1']['possible_stages'],['current_instruction','future_requirement'])

    def test_grounding_dispute_is_not_automatically_repaired_by_review_stage(self):
        scope=self.fact_stage_scope(review_stage='future_requirement',review_issues=['grounding','criterion'])
        with self.assertRaisesRegex(ValueError,'只能保留未决'):
            dispatch(scope,'behaviors',dict(items=[self.fact_behavior(item_code='P1')]))
        dispatch(scope,'behaviors',dict(items=[self.fact_behavior(item_code='P1',effect='unresolved')]))
        row=self.item('P1');row.update(state='unobservable',behavior_ids=['fact-behavior'])
        with self.assertRaisesRegex(ValueError,'未决依据须保留待复核'):
            dispatch(scope,'item',dict(item=row))
        row.update(state='needs_review',blocking=True)
        dispatch(scope,'item',dict(item=row))

    def test_observed_goal_is_usable_without_duplicating_it_in_process(self):
        scope=self.fact_stage_scope()
        dispatch(scope,'behaviors',dict(items=[self.fact_behavior(item_code='P1',fact_ids=['f1:t1'])]))
        with self.assertRaisesRegex(ValueError,'引用的事实阶段'):
            dispatch(scope,'behaviors',dict(items=[self.fact_behavior(id='not-reuse',item_code='E2',fact_ids=['f1:t1'])]))

    def test_native_schema_lists_only_exact_ids_in_current_period(self):
        scope=self.fact_stage_scope()
        repository=Path(__file__).resolve().parents[3]
        code="const c=require(process.argv[1]);const t=c.toolsFor(process.argv[2]).find(t=>t.name==='save_period_behaviors');process.stdout.write(JSON.stringify(t.parameters.items));"
        result=subprocess.run(['node','-e',code,str(repository/'tools/zhiyongli/rebuild/period_contract.cjs'),str(scope)],
            stdout=subprocess.PIPE,stderr=subprocess.PIPE,universal_newlines=True)
        self.assertEqual(result.returncode,0,result.stderr)
        spec=json.loads(result.stdout)
        self.assertEqual(spec['maxItems'],3)
        self.assertEqual(spec['items']['properties']['task_id']['enum'],['f1:t1'])
        self.assertEqual(set(spec['items']['properties']['fact_ids']['items']['enum']),{'f1:t1','f1:t1:p1'})

    def test_fact_period_contract_does_not_reopen_raw_source_walkers(self):
        scope=self.fact_stage_scope()
        repository=Path(__file__).resolve().parents[3]
        code="const c=require(process.argv[1]);process.stdout.write(JSON.stringify(c.toolsFor(process.argv[2]).map(t=>t.name)));"
        result=subprocess.run(['node','-e',code,str(repository/'tools/zhiyongli/rebuild/period_contract.cjs'),str(scope)],
            stdout=subprocess.PIPE,stderr=subprocess.PIPE,universal_newlines=True)
        self.assertEqual(result.returncode,0,result.stderr)
        names=json.loads(result.stdout)
        self.assertEqual(names[:2],['read_period','read_period_facts'])
        self.assertIn('save_period_behaviors',names)
        self.assertIn('save_period_item',names)
        self.assertIn('finish_analysis',names)
        for forbidden in ('catalog','read_record','read_segments','read_edges','related_records'):
            self.assertNotIn(forbidden,names)

    def test_fact_selection_derives_behavior_and_citations_without_rewriting(self):
        scope=self.fact_stage_scope(review_stage='future_requirement',compact=True)
        row=dict(id='selection',item_code='P1',fact_ids=['f1:t1:p1'],effect='support',reason='需求边界可核对',
                 context_fact_ids=[],counter_fact_ids=[],responsibility=None,limitations=[])
        dispatch(scope,'behaviors',dict(items=[row]))
        saved=json.loads((scope/'period-staged.json').read_text())['behaviors']['selection']
        self.assertEqual(saved['behavior'],'限定检查范围')
        self.assertEqual(saved['support'],[self.ref()])
        with self.assertRaisesRegex(ValueError,'结构字段'):
            dispatch(scope,'behaviors',dict(items=[dict(row,behavior='未发生的行为',support=[self.ref(1,'已经部署')])]))

    def test_current_request_can_be_observed_choice_without_relabeling_facts(self):
        # 此处验证入口不再误拦截；是否确有选择作用仍由真实原文的语义审查判断。
        scope=self.fact_stage_scope(review_stage='current_instruction',rule_id=OBSERVED_CANDIDATE)
        before=(self.root/'new-facts/submitted.json').read_bytes()
        row=dict(id='choice',item_code='E2',fact_ids=['f1:t1:p1'],effect='support',reason='核对本人当期方法选择的实际作用',
                 context_fact_ids=[],counter_fact_ids=[],responsibility=None,limitations=[])
        dispatch(scope,'behaviors',dict(items=[row]))
        self.assertEqual(json.loads((scope/'period-staged.json').read_text())['behaviors']['choice']['evidence_stage'],'current_instruction')
        self.assertEqual((self.root/'new-facts/submitted.json').read_bytes(),before)

    def test_observed_action_rule_still_blocks_future_reuse(self):
        scope=self.fact_stage_scope(review_stage='future_requirement',rule_id=OBSERVED_CANDIDATE)
        row=dict(id='future',item_code='E2',fact_ids=['f1:t1:p1'],effect='support',reason='不能把未来功能记作已复用',
                 context_fact_ids=[],counter_fact_ids=[],responsibility=None,limitations=[])
        with self.assertRaisesRegex(ValueError,'引用的事实阶段'):
            dispatch(scope,'behaviors',dict(items=[row]))
        dispatch(scope,'behaviors',dict(items=[dict(row,item_code='P1')]))

    def test_period_context_reads_actual_cited_passage_with_bounded_tools(self):
        scope=self.fact_stage_scope(review_stage='current_instruction',rule_id=OBSERVED_CANDIDATE)
        result=dispatch(scope,'context',dict(fact_id='f1:t1:p1',ref_index=0,reason='核对该指令附近的限制'))
        self.assertIn('只检查，不修改',''.join(span['text'] for span in result['spans']))
        evidence=Evidence(scope)
        try:self.assertEqual(evidence.cite(self.ref())['quote'],self.ref()['quote'])
        finally:evidence.close()
        with self.assertRaisesRegex(ValueError,'已有事实'):
            dispatch(scope,'context',dict(fact_id='other',ref_index=0,reason='不允许任意读取其他来源'))
        repository=Path(__file__).resolve().parents[3]
        code="const c=require(process.argv[1]);process.stdout.write(JSON.stringify(c.toolsFor(process.argv[2]).map(t=>t.name)));"
        result=subprocess.run(['node','-e',code,str(repository/'tools/zhiyongli/rebuild/period_contract.cjs'),str(scope)],
            stdout=subprocess.PIPE,stderr=subprocess.PIPE,universal_newlines=True)
        self.assertEqual(result.returncode,0,result.stderr)
        names=json.loads(result.stdout)
        self.assertIn('read_fact_context',names);self.assertIn('finish_analysis',names)
        self.assertNotIn('read_record',names);self.assertNotIn('catalog',names)

    def test_distinct_decisions_in_same_fact_use_exact_focus_without_duplicate_full_fact(self):
        def compound(value):value['tasks'][0]['process'][0]['refs']=[self.ref(quote='只检查，不修改')]
        scope=self.fact_stage_scope(compound,review_stage='current_instruction',rule_id=FOCUSED_CANDIDATE)
        row=dict(id='scope',item_code='P1',fact_ids=['f1:t1:p1'],effect='support',reason='独立作用的具体原句',
                 focuses=[dict(fact_id='f1:t1:p1',quote='只检查')],
                 context_fact_ids=[],counter_fact_ids=[],responsibility=None,limitations=[])
        other=dict(row,id='boundary',item_code='M1',focuses=[dict(fact_id='f1:t1:p1',quote='不修改')])
        dispatch(scope,'behaviors',dict(items=[row,other]))
        behaviors=json.loads((scope/'period-staged.json').read_text())['behaviors']
        self.assertEqual(behaviors['scope']['behavior'],'只检查');self.assertEqual(behaviors['boundary']['behavior'],'不修改')
        self.assertEqual(behaviors['boundary']['support'][0]['start'],4)
        with self.assertRaisesRegex(ValueError,'相同行为已登记'):
            dispatch(scope,'behaviors',dict(items=[dict(row,id='duplicate',item_code='E1')]))
        with self.assertRaisesRegex(ValueError,'唯一逐字定位'):
            dispatch(scope,'behaviors',dict(items=[dict(row,id='invented',focuses=[dict(fact_id='f1:t1:p1',quote='已经检查完成')])]))

    def aspect_claim(self,**changes):
        return dict(dict(id='goal',item_code='P1',fact_ids=['f1:t1:p1'],effect='support',reason='明确本次只检查的目标边界',
            context_fact_ids=[],counter_fact_ids=[],responsibility=None,limitations=[]),**changes)

    def test_same_source_supports_distinct_quality_but_not_repeated_claims(self):
        scope=self.fact_stage_scope(review_stage='current_instruction',rule_id=ASPECT_CANDIDATE)
        goal=self.aspect_claim()
        method=self.aspect_claim(id='delegation',item_code='M1',reason='将本次协作职责限定为检查')
        dispatch(scope,'behaviors',dict(items=[goal,method]))
        saved=json.loads((scope/'period-staged.json').read_text())['behaviors']
        self.assertEqual(saved['goal']['support'],saved['delegation']['support'])
        self.assertNotIn('focuses',saved['goal'])
        with self.assertRaisesRegex(ValueError,'相同行为已登记'):
            dispatch(scope,'behaviors',dict(items=[dict(goal,id='duplicate',fact_ids=['f1:t1'],reason='换词仍引用同一实际来源')]))
        with self.assertRaisesRegex(ValueError,'重复了同一质量说明'):
            dispatch(scope,'behaviors',dict(items=[dict(method,id='efficiency',item_code='E1')]))

    def test_aspect_outcome_is_context_and_cannot_become_person_action(self):
        def outcome(value):
            value['tasks'][0].update(outcome='AI声称已经部署，实际结果未核验',outcome_refs=[self.ref(1,'已经部署')])
        scope=self.fact_stage_scope(outcome,review_stage='current_instruction',rule_id=ASPECT_CANDIDATE)
        from .period import packet
        context=packet(scope)['outcome_facts'][0]
        self.assertEqual(context['id'],'f1:t1:outcome')
        self.assertEqual(context['evidence_stage'],'agent_execution')
        self.assertIn('不证明本人已验收',context['text'])
        dispatch(scope,'behaviors',dict(items=[self.aspect_claim(context_fact_ids=[context['id']])]))
        with self.assertRaisesRegex(ValueError,'未对应引用事实'):
            dispatch(scope,'behaviors',dict(items=[self.aspect_claim(id='not-person',item_code='J1',fact_ids=[context['id']])]))

    def test_aspect_does_not_require_or_hide_speculative_band_comparison(self):
        scope=self.fact_stage_scope(review_stage='current_instruction',rule_id=ASPECT_CANDIDATE)
        row=self.item('P1');row.update(state='unobservable',adjacent_band_reason=None)
        del row['adjacent_band_reason']
        dispatch(scope,'item',dict(item=row))
        saved=json.loads((scope/'period-staged.json').read_text())['items'][0]
        self.assertIsNone(saved['adjacent_band_reason'])
        with self.assertRaisesRegex(ValueError,'不填写相邻档'):
            dispatch(scope,'item',dict(item=dict(row,adjacent_band_reason='没有更多文件所以不到高档')))
        repository=Path(__file__).resolve().parents[3]
        code="const c=require(process.argv[1]);const t=c.toolsFor(process.argv[2]).find(t=>t.name==='save_period_item');process.stdout.write(JSON.stringify(t.parameters.item.properties));"
        result=subprocess.run(['node','-e',code,str(repository/'tools/zhiyongli/rebuild/period_contract.cjs'),str(scope)],capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertNotIn('adjacent_band_reason',json.loads(result.stdout))

    def test_aspect_does_not_promote_future_reuse_to_actual_use(self):
        def future(value):value['tasks'][0]['process'][0]['evidence_stage']='future_requirement'
        scope=self.fact_stage_scope(future,review_stage='future_requirement',rule_id=ASPECT_CANDIDATE)
        with self.assertRaisesRegex(ValueError,'事实阶段'):
            dispatch(scope,'behaviors',dict(items=[self.aspect_claim(item_code='E2')]))

    def field_review_scope(self,section,**delivery):
        from .review import packet as review_packet,dispatch as review_dispatch
        source=self.root/'field-facts';freeze(self.root/'timeline.sqlite',source,'fixture','session')
        e=Evidence(source)
        try:
            e.dispatch('window',{},'window.json');value=fixtures.EvidenceTests.value(self)
            value['tasks'][0].update(outcome='AI自报已经部署，结果未核验',outcome_refs=[self.ref(1,'已经部署')],
                limitations=['限制说明中混入了 {"outcome_refs":[]} 序列化片段'])
            submit(value,e)
        finally:e.close()
        review=self.root/'field-review';review.mkdir()
        (review/'manifest.json').write_bytes((source/'manifest.json').read_bytes())
        packet=review_packet(source,review,page_size=None,task_fields=True);review_dispatch(review,'read',{})
        fields_by_id={row['target_id']:row['section'] for row in packet['task_review_fields']}
        rows=[]
        for target in packet['review_targets']:
            row=dict(**target,status='supported',reason='本字段和实际引用一致',issues=[],source_ids=['c1'],stage_check=None,band_check=None)
            if target['target_type']=='fact':row['stage_check']=dict(stage='current_instruction',reason='本次检查要求')
            if target['target_type']=='task' and fields_by_id[target['target_id']]==section:
                row.update(status='revise',reason='本字段仍需复核',issues=['wording'] if section=='limitations' else ['grounding'],
                    source_ids=[] if section=='limitations' else ['c1'])
            rows.append(row)
        review_dispatch(review,'submit',dict(findings=rows,limitations=[]))
        for directory in (source,review):
            for name in ('run-state.json','request-1.json','response-1.json'):
                (directory/name).write_bytes((self.root/'scope'/name).read_bytes())
        target=self.root/'field-period';target.mkdir()
        (target/'manifest.json').write_bytes((self.period/'manifest.json').read_bytes())
        prepare(target,[source],ASPECT_CANDIDATE,source_complete=True,fact_review_directories=[review],**delivery)
        dispatch(target,'read',{});dispatch(target,'facts',dict(batch_id='f1'))
        return target

    def test_next_item_receipt_requires_intact_model_exposure_and_preserves_sequence(self):
        from unittest.mock import patch
        scope=self.field_review_scope('limitations',sequential_items=True,next_item_in_receipt=True)
        dispatch(scope,'behaviors',dict(items=[self.aspect_claim()]))
        first=self.item('P1');first.update(state='scored',score=80,behavior_ids=['goal'],adjacent_band_reason=None)
        result=dispatch(scope,'item',dict(item=first))
        self.assertEqual(result['next_item'],rubric(ASPECT_CANDIDATE)['items'][1])
        receipt=scope/'reads/period-next-P2.json';original=receipt.read_text()
        second=self.item('P2');second.update(state='unobservable',adjacent_band_reason=None)
        next_signature=json.loads(original)['result_sha256']
        with patch.object(Evidence,'_exposed',lambda self,signature:signature!=next_signature):
            with self.assertRaisesRegex(ValueError,'判据尚未交付'):dispatch(scope,'item',dict(item=second))
        tampered=json.loads(original);tampered['result']['next_item']['name']='篡改判据'
        receipt.write_text(json.dumps(tampered))
        with self.assertRaisesRegex(ValueError,'判据尚未交付'):dispatch(scope,'item',dict(item=second))
        receipt.write_text(original)
        for definition in rubric(ASPECT_CANDIDATE)['items'][1:]:
            row=self.item(definition['item_code']);row.update(state='unobservable',adjacent_band_reason=None)
            result=dispatch(scope,'item',dict(item=row))
        self.assertIsNone(result['next_item']);self.assertEqual(result['next_operation'],'finish_analysis')
        with self.assertRaisesRegex(ValueError,'只能保存当前分项'):dispatch(scope,'item',dict(item=first))
        checkpoint=dispatch(scope,'read',{})['saved_progress']
        self.assertNotIn('support',checkpoint['behaviors']['goal'])
        self.assertNotIn('band_reason',checkpoint['items'][0])
        result=dispatch(scope,'finish',dict(summary='保留已核项和说明待复核状态',limitations=[]))
        self.assertEqual(result['calculation']['status'],'data_pending')
        self.assertIsNone(result['calculation']['score'])

    def test_receipt_delivery_prompt_does_not_request_repeated_period_reads(self):
        scope=self.field_review_scope('limitations',sequential_items=True,next_item_in_receipt=True)
        repository=Path(__file__).resolve().parents[3]
        code="const c=require(process.argv[1]);process.stdout.write(c.promptFor(process.argv[2]));"
        result=subprocess.run(['node','-e',code,str(repository/'tools/zhiyongli/rebuild/period_contract.cjs'),str(scope)],capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertIn('next_item已交付下一项完整判据',result.stdout)
        self.assertNotIn('保存后read_period读取下一项',result.stdout)

    def test_quality_aspect_reconsideration_uses_primary_facts_and_freezes_other_items(self):
        from .reconsideration import bind,primary_refs,read_context,check_frozen
        from .review import packet as review_packet,dispatch as review_dispatch
        from .timeline import digest
        scope=self.field_review_scope('limitations')
        dispatch(scope,'behaviors',dict(items=[self.aspect_claim(context_fact_ids=['f1:t1:outcome'])]))
        for definition in rubric(ASPECT_CANDIDATE)['items']:
            row=self.item(definition['item_code']);row.update(state='unobservable',adjacent_band_reason=None)
            if row['item_code']=='P1':row.update(state='scored',score=80,behavior_ids=['goal'])
            dispatch(scope,'item',dict(item=row))
        dispatch(scope,'finish',dict(summary='保留分维评价与待复核边界',limitations=[]))
        for name in ('run-state.json','request-1.json','response-1.json'):
            (scope/name).write_bytes((self.root/'scope'/name).read_bytes())
        (scope/'implementation-manifest.json').write_text('{"files":{"fixture":"fixture"}}')
        review=self.root/'aspect-judgment-review';review.mkdir()
        (review/'manifest.json').write_bytes((scope/'manifest.json').read_bytes())
        value=review_packet(scope,review,target_scope='period_judgments',page_size=None);review_dispatch(review,'read',{})
        findings=[dict(**target,status='revise' if target['target_id'] in {'goal','P1'} else 'supported',
            reason='按原文核对本项解释',issues=['wording'] if target['target_id'] in {'goal','P1'} else [],source_ids=['c1'],stage_check=None,
            band_check=dict(basis='revise' if target['target_id']=='P1' else 'supported',adjacent='supported',reason='核对实际质量')
                if target['target_type']=='item' else None) for target in value['review_targets']]
        review_dispatch(review,'submit',dict(findings=findings,limitations=[]))
        for name in ('run-state.json','request-1.json','response-1.json'):
            (review/name).write_bytes((self.root/'scope'/name).read_bytes())
        target=self.root/'aspect-reconsideration';target.mkdir()
        (target/'manifest.json').write_bytes((scope/'manifest.json').read_bytes())
        value=json.loads((scope/'period-packet.json').read_text());bind(target,value,scope,review,1)
        self.assertEqual(value['reconsideration']['affected_items'],['P1'])
        old=value['reconsideration']['prior_behaviors'][0]
        refs=primary_refs(value,old)
        self.assertEqual(len(refs),1);self.assertLess(len(refs),len(old['support']))
        e=Evidence(target)
        try:
            records,catalog=read_context(value,e)
            self.assertTrue(records);self.assertTrue(catalog)
            self.assertTrue(all(record['event_id']=='r1' for record in records))
        finally:e.close()
        frozen=json.loads((target/'period-staged.json').read_text())['items'][0]
        with self.assertRaisesRegex(ValueError,'冻结，不能重评'):
            check_frozen(value,dict(frozen,summary='擅自改写'), 'items')
        other=self.root/'repeat-reconsideration';other.mkdir()
        with self.assertRaisesRegex(ValueError,'已经分配一次'):
            bind(other,json.loads((scope/'period-packet.json').read_text()),scope,review,1)

    def test_notes_problem_preserves_supported_facts_but_blocks_period_release(self):
        from .period import packet
        scope=self.field_review_scope('limitations');value=packet(scope)
        self.assertFalse(value['fact_constraints']['f1:t1:p1']['blocked'])
        self.assertFalse(value['fact_constraints']['f1:t1:outcome']['blocked'])
        self.assertEqual(value['quality_issues'][0]['section'],'limitations')
        dispatch(scope,'behaviors',dict(items=[self.aspect_claim()]))
        for definition in rubric(ASPECT_CANDIDATE)['items']:
            row=self.item(definition['item_code']);row.update(state='unobservable',adjacent_band_reason=None)
            if row['item_code']=='P1':row.update(state='scored',score=80,behavior_ids=['goal'])
            dispatch(scope,'item',dict(item=row))
        result=dispatch(scope,'finish',dict(summary='已核部分保留，说明字段待复核',limitations=[]))
        self.assertEqual(result['calculation']['status'],'data_pending')
        self.assertIsNone(result['calculation']['score'])
        self.assertEqual(result['calculation']['dimensions'][0]['score'],'80.0')

    def test_month_reuses_week_facts_and_field_dispute_still_blocks_month_total(self):
        from .period import packet
        self.field_review_scope('limitations')
        target=self.root/'month-period'
        freeze_period(self.root/'timeline.sqlite',self.root/'source.sqlite',target,'fixture',
            '2026-11-01T00:00:00+08:00','2026-12-01T00:00:00+08:00',[179,230])
        prepare(target,[self.root/'field-facts'],ASPECT_CANDIDATE,source_complete=True,
                fact_review_directories=[self.root/'field-review'],monthly_whole_evidence=True)
        value=packet(target);self.assertEqual(value['assessment_kind'],'month_whole_evidence_candidate')
        self.assertEqual(value['coverage']['unprocessed_records'],0)
        dispatch(target,'read',{});dispatch(target,'facts',dict(batch_id='f1'))
        dispatch(target,'behaviors',dict(items=[self.aspect_claim()]))
        for definition in rubric(ASPECT_CANDIDATE)['items']:
            row=self.item(definition['item_code']);row.update(state='unobservable',adjacent_band_reason=None)
            if row['item_code']=='P1':row.update(state='scored',score=80,behavior_ids=['goal'])
            dispatch(target,'item',dict(item=row))
        result=dispatch(target,'finish',dict(summary='本月已核事实保留，说明待复核',limitations=[]))
        self.assertEqual(result['calculation']['version'],'pmje-month-whole-evidence-20261129.1')
        self.assertEqual(result['calculation']['status'],'data_pending');self.assertIsNone(result['calculation']['rating'])
        with self.assertRaisesRegex(ValueError,'完整自然月'):
            prepare(self.period,[self.root/'scope'],REFERENCE,source_complete=True,monthly_whole_evidence=True)

    def test_outcome_problem_blocks_that_context_but_not_person_input(self):
        from .period import packet
        scope=self.field_review_scope('outcome');value=packet(scope)
        self.assertFalse(value['fact_constraints']['f1:t1:p1']['blocked'])
        self.assertTrue(value['fact_constraints']['f1:t1:outcome']['blocked'])
        dispatch(scope,'behaviors',dict(items=[self.aspect_claim()]))
        with self.assertRaisesRegex(ValueError,'仍有事实、主体或范围争议'):
            dispatch(scope,'behaviors',dict(items=[self.aspect_claim(id='bad-context',item_code='M1',context_fact_ids=['f1:t1:outcome'])]))

    def test_goal_dispute_still_blocks_context_dependent_person_claim(self):
        from .period import packet
        scope=self.field_review_scope('goal');value=packet(scope)
        self.assertTrue(value['fact_constraints']['f1:t1:p1']['blocked'])
        with self.assertRaisesRegex(ValueError,'仍有事实、主体或范围争议'):
            dispatch(scope,'behaviors',dict(items=[self.aspect_claim()]))

    def test_observed_scope_does_not_turn_missing_feedback_or_other_primary_into_no_opportunity(self):
        scope=self.fact_stage_scope(review_stage='current_instruction',rule_id=SCOPED_CANDIDATE)
        row=self.item('J1')
        with self.assertRaisesRegex(ValueError,'未见行为用unobservable'):
            dispatch(scope,'item',dict(item=row))
        row['state']='unobservable';dispatch(scope,'item',dict(item=row))
        row.update(item_code='E2',linked_items=['M1'])
        with self.assertRaisesRegex(ValueError,'保留linked'):
            dispatch(scope,'item',dict(item=row))
        row['state']='linked';dispatch(scope,'item',dict(item=row))

    def test_all_fact_metadata_is_paged_and_required_before_scoring(self):
        def large(value):
            original=value['tasks'][0]['process'][0]
            value['tasks'][0]['process']=[dict(copy.deepcopy(original),id='p'+str(index+1),text='检查边界。'*100)
                                         for index in range(45)]
        scope=self.fact_stage_scope(large)
        packet=json.loads((scope/'period-packet.json').read_text());batch=packet['facts'][0]
        first=fact_page(batch,0)
        self.assertIsNotNone(first['next_cursor'])
        with self.assertRaisesRegex(ValueError,'须先完成分页读取'):
            dispatch(scope,'behaviors',dict(items=[self.fact_behavior(item_code='P1')]))
        seen=[];cursor=0
        while True:
            page=dispatch(scope,'facts',dict(batch_id='f1',cursor=cursor))
            self.assertLessEqual(len(json.dumps(page,ensure_ascii=False).encode()),24000)
            seen.extend(entry['fact']['id'] for entry in page['entries'] if 'fact' in entry)
            if page['next_cursor'] is None:break
            cursor=page['next_cursor']
        self.assertEqual(len(seen),45);self.assertEqual(len(set(seen)),45)
        dispatch(scope,'behaviors',dict(items=[self.fact_behavior(item_code='P1')]))

    def test_context_material_does_not_become_the_scored_behavior(self):
        def material(value):
            value['tasks'][0]['process'].append(dict(id='p2',subject='submitted_material',evidence_stage='provided_material',
                text='提供检查情境',refs=[self.ref(quote='不修改',start=4)]))
        scope=self.fact_stage_scope(material,review_stage='current_instruction',compact=True)
        row=dict(id='design',item_code='J2',fact_ids=['f1:t1:p1'],context_fact_ids=['f1:t1:p2'],counter_fact_ids=[],
                 effect='support',reason='检查设计适配所给情境',responsibility=None,limitations=[])
        dispatch(scope,'behaviors',dict(items=[row]))
        saved=json.loads((scope/'period-staged.json').read_text())['behaviors']['design']
        self.assertEqual(saved['evidence_stage'],'current_instruction')
        self.assertEqual(saved['behavior'],'限定检查范围');self.assertEqual(len(saved['support']),2)
        with self.assertRaisesRegex(ValueError,'引用的事实阶段'):
            dispatch(scope,'behaviors',dict(items=[dict(row,id='not-design',fact_ids=['f1:t1:p2'],context_fact_ids=['f1:t1:p1'])]))

    def test_period_review_checks_current_merged_policy_and_keeps_grade_unchanged(self):
        from .review import packet as review_packet,dispatch as review_dispatch
        scope=self.fact_stage_scope(review_stage='future_requirement',compact=True)
        dispatch(scope,'behaviors',dict(items=[dict(id='selection',item_code='P1',fact_ids=['f1:t1:p1'],effect='support',
            reason='要求边界适配',context_fact_ids=[],counter_fact_ids=[],responsibility=None,limitations=[])]))
        for item in rubric(FACTUAL_CANDIDATE)['items']:
            row=self.item(item['item_code'])
            if row['item_code']=='P1':row.update(state='scored',score=80,behavior_ids=['selection'])
            dispatch(scope,'item',dict(item=row))
        dispatch(scope,'finish',dict(summary='保留分维观察',limitations=[]))
        (scope/'implementation-manifest.json').write_text('{"files":{"fixture":"fixture"}}')
        review_dir=self.root/'period-review';review_dir.mkdir()
        (review_dir/'manifest.json').write_text((scope/'manifest.json').read_text())
        value=review_packet(scope,review_dir,target_scope='period_judgments',page_size=None)
        self.assertEqual({r['target_type'] for r in value['review_targets']},{'judgment','item'})
        self.assertEqual(value['context_policy'],'cited_source_windows_v1')
        p1=next(row for row in value['item_policies'] if row['item_code']=='P1')
        self.assertIn('future_requirement',p1['eligible_stages']);self.assertTrue(p1['facets_are_alternatives'])
        review_dispatch(review_dir,'read',{})
        supplement=review_dispatch(review_dir,'context',dict(source_id='c1',reason='核对该判定的原句附近限制'))
        self.assertTrue(supplement['review_sources'])
        with self.assertRaisesRegex(ValueError,'仅围绕'):
            review_dispatch(review_dir,'related',dict(event_id='r1'))
        findings=[dict(**target,status='supported',reason='按冻结判据核对',issues=[],source_ids=['c1'],stage_check=None,
            band_check=dict(basis='supported',adjacent='supported',reason='核对本档和相邻档') if target['target_type']=='item' else None)
            for target in value['review_targets']]
        target=next(row for row in findings if row['target_type']=='item' and row['target_id']=='P1')
        target['band_check']['adjacent']='revise'
        with self.assertRaisesRegex(ValueError,'档位理由仍需修订'):
            review_dispatch(review_dir,'submit',dict(findings=findings,limitations=[]))
        target['status']='revise';review_dispatch(review_dir,'submit',dict(findings=findings,limitations=[]))
        for name in ('run-state.json','request-1.json','response-1.json'):
            (review_dir/name).write_text((self.root/'scope'/name).read_text())
        report=build_report(scope,review_dir)
        self.assertEqual(report['quality_review']['status'],'needs_review')
        self.assertEqual(report['items'][0]['score'],80)
        self.assertIsNone(report['calculation']['score'])

    def test_native_contract_dispatches_behavior_tool_to_python(self):
        row=dict(id='js-behavior',task_id='f1:t1',item_code='P1',need='检查需明确边界',behavior='本人限定检查范围',
            reason='原文明确要求只检查',effect='support',support=[self.ref()],counter=[],responsibility=None,limitations=[])
        implementation=self.period/'implementation';implementation.mkdir()
        repository=Path(__file__).resolve().parents[3]
        (implementation/'tools').symlink_to(repository/'tools',target_is_directory=True)
        code="const c=require(process.argv[1]);process.stdout.write(c.dispatch('save_period_behaviors',JSON.parse(process.argv[2]),process.argv[3]));"
        process=subprocess.run(['node','-e',code,str(repository/'tools/zhiyongli/rebuild/period_contract.cjs'),
            json.dumps(dict(items=[row])),str(self.period)],stdout=subprocess.PIPE,stderr=subprocess.PIPE,universal_newlines=True)
        self.assertEqual(process.returncode,0,process.stderr)
        self.assertEqual(json.loads(process.stdout)['saved_behaviors'],['js-behavior'])

    def test_resume_preserves_known_progress_budget_and_parent_signatures(self):
        dispatch(self.period,'item',dict(item=self.item('P1',80)))
        (self.period/'run-state.json').write_text(json.dumps(dict(runtime='dsh',model='deepseek-v4.1-flash-local',
            requests=1,state='provider_failure',phase='period_judgment')))
        (self.period/'llm-request-1.json').write_text('{"model":"deepseek-v4.1-flash-local"}')
        (self.period/'llm-receipt-1.json').write_text('{"reason":{"kind":"error","failure":{"code":"MALFORMED_RESPONSE"}}}')
        (self.period/'implementation-manifest.json').write_text('{"files":{"fixture":"fixture"}}')
        next_run=self.root/'resumed';note=resume(self.period,next_run,'已知无效JSON后按累计预算继续剩余项')
        self.assertEqual(note['cumulative_requests'],1)
        self.assertEqual(json.loads((next_run/'period-staged.json').read_text())['items'][0]['item_code'],'P1')
        verify_resume(next_run)
        with (self.period/'llm-receipt-1.json').open('a') as handle:handle.write(' ')
        with self.assertRaisesRegex(ValueError,'父阶段已改变'):verify_resume(next_run)

    def test_unknown_request_cannot_resume(self):
        (self.period/'run-state.json').write_text(json.dumps(dict(runtime='dsh',model='deepseek-v4.1-flash-local',
            requests=1,state='provider_failure',phase='period_judgment')))
        (self.period/'llm-request-1.json').write_text('{"model":"deepseek-v4.1-flash-local"}')
        with self.assertRaisesRegex(ValueError,'请求结果未核清'):
            resume(self.period,self.root/'unsafe-resume','不得绕过未知请求')

    def test_fact_partitions_cannot_overlap_and_candidate_is_versioned(self):
        with self.assertRaisesRegex(ValueError,'重复'):
            prepare(self.period,[self.root/'scope']*2,REFERENCE,source_complete=True)
        twelve=rubric(REFERENCE);eight=rubric(CANDIDATE)
        self.assertEqual(len(twelve['items']),12);self.assertEqual(len(eight['items']),8)
        self.assertNotEqual(twelve['sha256'],eight['sha256'])
        self.assertEqual(eight['items'][0]['maps_from'],['P1','P3'])

    def test_readable_report_preserves_scores_and_exact_source_context(self):
        for row in rubric(REFERENCE)['items']:
            item=self.item(row['item_code'],80 if row['item_code']=='P1' else None)
            item['adjacent_band_reason']=None
            dispatch(self.period,'item',dict(item=item))
        dispatch(self.period,'finish',dict(summary='保留可评维度及观察边界',limitations=['仅为研究候选']))
        (self.period/'implementation-manifest.json').write_text('{"files":{"fixture":"fixture"}}')
        report=build_report(self.period)
        self.assertEqual(report['status'],'research_candidate');self.assertIsNone(report['calculation']['score'])
        self.assertEqual(report['items'][0]['score'],80)
        self.assertIsNone(report['items'][0]['adjacent_band_reason'])
        cited=report['citations'][report['items'][0]['assessments'][0]['support'][0]]
        self.assertEqual(cited['quote'],'只检查')
        self.assertEqual(cited['context']['text'],'只检查，不修改')
        self.assertEqual(cited['attribution'],'person_instruction')
        self.assertIsNone(cited['occurred_at'])


if __name__=='__main__':unittest.main()
