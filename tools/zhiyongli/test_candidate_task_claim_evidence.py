"""合成模型回执验证绑定和先后关系；不冒充原生模型或真实语义校准。"""
import json
from pathlib import Path
import unittest

from . import candidate_task_claim_evidence as verifier
from .rebuild import test_candidate_task_claims as fixtures, candidate_protocol as protocol, candidate_grading
from .rebuild.inventory import save
from .rebuild.timeline import digest


class TaskClaimEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.TaskClaimTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.case=self.f.case;self.claim=self.f.claim();self.f.store(self.claim);self.f.finish()
        self.saved=protocol.load(self.case/'task-agent-staged.json')
        self.saved['claim_support']=protocol.load(self.case/'candidate-task-claims.json')
        completion=self.saved['claim_support']['t1']['completion']
        self.calls=[dict(type='toolCall',id='claim',name='save_task_claim',arguments=dict(task_id='t1',claim=self.claim)),
            dict(type='toolCall',id='finish',name='finish_task_claims',arguments=dict(task_id='t1',coverage=completion['coverage'],limitations=[]))]
        self.material=[json.dumps(protocol.load(p)['result'],ensure_ascii=False) for p in (self.case/'reads').glob('*.json')]
        self.rows=[dict(directory=str(self.case),phase='candidate_assessment',requests=1,context_id=digest(str(self.case)))]
        self.write()

    def write(self,material=None):
        save(self.case/'request-1.json',dict(payload=dict(messages=self.material if material is None else material)))
        save(self.case/'response-1.json',dict(content=self.calls))
        (self.case/'events.ndjson').write_text(''.join(json.dumps(dict(type='tool_execution_end',toolCallId=c['id'],toolName=c['name'],isError=False))+'\n' for c in self.calls))

    def verify(self):return verifier.verify(self.case,self.rows,self.saved,{})

    def test_original_calls_and_actual_prior_input_match_without_model_or_score_changes(self):
        self.assertEqual(self.verify(),1)

    def test_review_phase_binds_its_own_calls_and_rejects_scoring_before_its_closure(self):
        self.rows[0]['phase']='candidate_independent_review'
        decision=self.f.f.decision('E13',self.f.f.reference)
        score=dict(type='toolCall',id='review-score',name='save_review_findings',arguments=dict(findings=[dict(
            target_id='observation:E1:t1:E13',decision=decision,verdict='supported',reason='合成原始提交',refs=[self.f.f.reference])]))
        self.calls.append(score);self.write()
        self.assertEqual(verifier.verify(self.case,self.rows,self.saved,{},phase='candidate_independent_review'),1)
        self.calls.insert(0,self.calls.pop());self.write()
        with self.assertRaisesRegex(ValueError,'评分先于'):
            verifier.verify(self.case,self.rows,self.saved,{},phase='candidate_independent_review')

    def test_review_cannot_borrow_assessment_phase_calls(self):
        with self.assertRaisesRegex(ValueError,'最终保存范围不一致'):
            verifier.verify(self.case,self.rows,self.saved,{},phase='candidate_independent_review')

    def test_unexposed_or_later_input_cannot_validate_claim(self):
        self.write(material=[])
        with self.assertRaisesRegex(ValueError,'必要原文'):self.verify()

    def test_rewritten_or_missing_successful_call_cannot_validate_saved_claim(self):
        self.calls[0]['arguments']['claim']['label']='更改模型参数，原件保持'
        self.write()
        with self.assertRaisesRegex(ValueError,'最终保存范围不一致'):self.verify()

    def test_dropping_a_successful_claim_cannot_pass_by_recomputing_summary(self):
        path=self.case/'candidate-task-claims.json';value=protocol.load(path);row=value['t1']
        row['claims']={};row['completion']['claims_sha256']=digest({})
        from .rebuild.candidate_task_claims import aggregate
        row['completion']['summary']=aggregate([])
        save(path,value)
        with self.assertRaisesRegex(ValueError,'具体断言部分|丢弃不利断言'):self.verify()

    def test_finish_cannot_precede_the_claims_it_purports_to_cover(self):
        self.calls.reverse();self.write()
        with self.assertRaisesRegex(ValueError,'保存之后'):self.verify()

    def test_personal_dimension_grades_precede_delivery_checks_only_in_focused_contract(self):
        fixture=self.f.f
        observations=[dict(facet_code='P1'+str(i),fact_ids=['t1:p1'],context_fact_ids=[],
            decision=fixture.decision('P1'+str(i),fixture.reference),evidence_state='sufficient',evidence_note='合成原文',limitations=[]) for i in (1,2,3)]
        variants=[('save_quality_batch',dict(task_id='t1',items=[dict(item_code='P1',observations=observations,capability_cases=[])])),
                  ('save_quality_P1',dict(task_id='t1',**{row['facet_code']:{k:v for k,v in row.items() if k!='facet_code'} for row in observations})),
                  ('save_task_quality',dict(task_id='t1',item_code='P1',**{'criterion_'+str(n):{k:v for k,v in row.items() if k!='facet_code'} for n,row in enumerate(observations,1)}))]
        for name,args in variants:
            if name in candidate_grading.TOOLS:
                helper=self.case/'implementation/tools/zhiyongli/rebuild/candidate_grading.py'
                helper.parent.mkdir(parents=True,exist_ok=True);helper.write_bytes(Path(candidate_grading.__file__).read_bytes())
            self.calls.insert(0,dict(type='toolCall',id='early-grade',name=name,arguments=args))
            self.write()
            # 本人行为维度允许先于交付核查；E13先后约束由独立用例继续覆盖。
            self.verify()
            self.calls.pop(0)

    def test_recomputed_summary_cannot_hide_changed_completion_input(self):
        path=self.case/'candidate-task-claims.json';value=protocol.load(path)
        value['t1']['completion']['limitations']=['后补限制']
        save(path,value)
        with self.assertRaisesRegex(ValueError,'收口原始参数'):self.verify()
