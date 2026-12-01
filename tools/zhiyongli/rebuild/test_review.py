"""语义意见必须绑定已核来源和原候选，不能自动覆盖候选或漏审目标。"""
import json

from . import test_evidence as fixtures
from .analysis import submit
from .review import dispatch,packet
from .timeline import digest
import unittest


class ReviewTests(unittest.TestCase):
    def setUp(self):
        fixtures.EvidenceTests.setUp(self)
        self.evidence.dispatch('window',{},'window.json')
        submit(fixtures.EvidenceTests.value(self),self.evidence)
        self.review=self.root/'review';self.review.mkdir()
        (self.review/'manifest.json').write_text((self.root/'scope/manifest.json').read_text())
        packet(self.root/'scope',self.review,page_size=None)

    def tearDown(self):fixtures.EvidenceTests.tearDown(self)
    def ref(self,*args,**kwargs):return fixtures.EvidenceTests.ref(self,*args,**kwargs)

    def findings(self):
        return [dict(target_type=kind,target_id=target,status='supported',reason='按已核原文支持当前范围',
                     issues=[],source_ids=['c1'],stage_check=dict(stage='current_instruction',reason='安排本次只检查') if kind=='fact' else None,band_check=None)
                for kind,target in [('input','r1'),('task','t1'),('fact','t1/p1')]]

    def test_review_preserves_original_and_requires_every_target(self):
        original=(self.root/'scope/submitted.json').read_bytes()
        dispatch(self.review,'read',{})
        with self.assertRaisesRegex(ValueError,'逐项覆盖'):
            dispatch(self.review,'submit',dict(findings=self.findings()[:1],limitations=[]))
        result=dispatch(self.review,'submit',dict(findings=self.findings(),limitations=[]))
        self.assertEqual(result['findings'],3)
        self.assertEqual((self.root/'scope/submitted.json').read_bytes(),original)
        saved=json.loads((self.review/'submitted.json').read_text())
        self.assertIn('不是独立人工真值',saved['limitation'])

    def test_unknown_source_cannot_support_review(self):
        dispatch(self.review,'read',{})
        findings=self.findings();findings[0]['source_ids']=['outside']
        with self.assertRaisesRegex(ValueError,'实际来源'):
            dispatch(self.review,'submit',dict(findings=findings,limitations=[]))

    def test_context_sources_require_actual_model_exposure(self):
        (self.review/'execution-policy.json').write_text('{"require_model_exposure":true}')
        first=dispatch(self.review,'read',{})
        result=dispatch(self.review,'context',dict(event_id='r1',start=0,max_chars=7))
        findings=self.findings();findings[0]['source_ids']=list(result['review_sources'])
        exposures=self.review/'exposures';exposures.mkdir()
        proof=dict(case_id=first['case_id'],result_sha256=[digest(first)])
        (exposures/'request-2.json').write_text(json.dumps(proof))
        with self.assertRaisesRegex(ValueError,'实际来源'):
            dispatch(self.review,'submit',dict(findings=findings,limitations=[]))
        proof['result_sha256'].append(digest(result))
        (exposures/'request-3.json').write_text(json.dumps(proof))
        dispatch(self.review,'submit',dict(findings=findings,limitations=[]))
        saved=json.loads((self.review/'submitted.json').read_text())
        self.assertEqual(next(iter(saved['context_proofs'].values()))['quote'],'只检查，不修改')

    def test_context_read_cannot_cross_frozen_scope(self):
        with self.assertRaisesRegex(ValueError,'冻结人员'):
            dispatch(self.review,'context',dict(event_id='other-person'))

    def test_equal_line_numbers_in_different_records_have_distinct_sources(self):
        dispatch(self.review,'read',{})
        first=dispatch(self.review,'context',dict(event_id='r1',max_chars=100))
        second=dispatch(self.review,'context',dict(event_id='r2',max_chars=100))
        self.assertTrue(set(first['review_sources']).isdisjoint(second['review_sources']))
        self.assertEqual(set(first['review_sources']),{'x:r1:L1'})
        self.assertEqual(set(second['review_sources']),{'x:r2:L1'})

    def test_task_level_support_cannot_hide_unreviewed_fact_stage(self):
        dispatch(self.review,'read',{})
        with self.assertRaisesRegex(ValueError,'逐项覆盖'):
            dispatch(self.review,'submit',dict(findings=self.findings()[:2],limitations=[]))

    def test_stage_disagreement_cannot_be_recorded_as_supported(self):
        dispatch(self.review,'read',{})
        findings=self.findings();findings[-1]['stage_check']['stage']='future_requirement'
        with self.assertRaisesRegex(ValueError,'阶段与原候选不一致'):
            dispatch(self.review,'submit',dict(findings=findings,limitations=[]))
        findings[-1]['status']='uncertain'
        dispatch(self.review,'submit',dict(findings=findings,limitations=[]))

    def test_only_cited_supplemental_proofs_are_in_final_result(self):
        dispatch(self.review,'read',{})
        dispatch(self.review,'context',dict(event_id='r1',max_chars=100))
        dispatch(self.review,'context',dict(event_id='r2',max_chars=100))
        findings=self.findings();findings[0]['source_ids']=['x:r1:L1']
        dispatch(self.review,'submit',dict(findings=findings,limitations=[]))
        result=json.loads((self.review/'submitted.json').read_text())
        self.assertEqual(set(result['context_proofs']),{'x:r1:L1'})

    def test_pages_require_each_target_and_exposed_source_before_submission(self):
        packet(self.root/'scope',self.review,page_size=1)
        overview=dispatch(self.review,'read',{})
        self.assertNotIn('candidate',overview)
        self.assertEqual(overview['page_count'],3)
        with self.assertRaisesRegex(ValueError,'前页目标'):
            dispatch(self.review,'page',dict(page=1))
        with self.assertRaisesRegex(ValueError,'页面尚未'):
            dispatch(self.review,'stage',dict(findings=self.findings()[:1]))
        for index,row in enumerate(self.findings()):
            page=dispatch(self.review,'page',dict(page=index))
            self.assertEqual(page['review_targets'],[dict(target_type=row['target_type'],target_id=row['target_id'])])
            dispatch(self.review,'stage',dict(findings=[row]))
        saved=dispatch(self.review,'submit',dict(limitations=[]))
        self.assertEqual(saved['findings'],3)

    def test_page_read_without_model_exposure_cannot_authorize_findings(self):
        packet(self.root/'scope',self.review,page_size=1)
        (self.review/'execution-policy.json').write_text('{"require_model_exposure":true}')
        overview=dispatch(self.review,'read',{})
        page=dispatch(self.review,'page',dict(page=0))
        exposures=self.review/'exposures';exposures.mkdir()
        (exposures/'request-2.json').write_text(json.dumps(dict(case_id=overview['case_id'],result_sha256=[digest(overview)])))
        with self.assertRaisesRegex(ValueError,'页面尚未'):
            dispatch(self.review,'stage',dict(findings=self.findings()[:1]))
        (exposures/'request-3.json').write_text(json.dumps(dict(case_id=overview['case_id'],result_sha256=[digest(page)])))
        dispatch(self.review,'stage',dict(findings=self.findings()[:1]))

    def test_review_resume_keeps_saved_findings_and_cumulative_budget(self):
        from .resume import prepare,verify
        packet(self.root/'scope',self.review,page_size=1)
        dispatch(self.review,'read',{})
        dispatch(self.review,'page',dict(page=0))
        dispatch(self.review,'stage',dict(findings=self.findings()[:1]))
        original=(self.review/'review-staged.json').read_bytes()
        state=dict(runtime='pi',model='deepseek-v4.1-flash-local',phase='semantic_review',
                   state='context_budget_exhausted',requests=1,request_limit=12)
        (self.review/'run-state.json').write_text(json.dumps(state))
        (self.review/'request-1.json').write_text(json.dumps(dict(payload=dict(model=state['model']))))
        (self.review/'response-1.json').write_text('{"stopReason":"stop"}')
        (self.review/'http-1.json').write_text('{"status":200}')
        (self.review/'implementation-manifest.json').write_text('{"files":{}}')
        destination=self.root/'resumed-review'
        note=prepare(self.review,destination,'只继续未读页，不改写已保存意见')
        self.assertEqual(note['cumulative_requests'],1)
        overview=dispatch(destination,'read',{})
        self.assertEqual(overview['next_page'],1)
        self.assertEqual(overview['saved_findings'],self.findings()[:1])
        changed=dict(self.findings()[0],reason='另一个意见')
        with self.assertRaisesRegex(ValueError,'已保存意见不可改写'):
            dispatch(destination,'stage',dict(findings=[changed]))
        for index,row in enumerate(self.findings()[1:],1):
            dispatch(destination,'page',dict(page=index))
            dispatch(destination,'stage',dict(findings=[row]))
        dispatch(destination,'submit',dict(limitations=[]))
        verify(destination)
        self.assertEqual((self.review/'review-staged.json').read_bytes(),original)

    def test_task_field_review_does_not_expose_notes_as_goal_or_fact(self):
        value=packet(self.root/'scope',self.review,page_size=1,task_fields=True)
        self.assertEqual(len(value['review_targets']),5)
        dispatch(self.review,'read',{})
        mapping={row['target_id']:row for row in value['task_review_fields']}
        for index,target in enumerate(value['review_targets']):
            page=dispatch(self.review,'page',dict(page=index))
            row=dict(**target,status='supported',reason='核对本目标字段',issues=[],source_ids=['c1'],stage_check=None,band_check=None)
            if target['target_type']=='task':
                section=mapping[target['target_id']]['section']
                if section!='limitations':self.assertNotIn('limitations',page['candidate']['tasks'][0])
                else:row.update(status='revise',reason='限制说明中混入字段序列化片段',issues=['wording'],source_ids=[])
            elif target['target_type']=='fact':
                row['stage_check']=dict(stage='current_instruction',reason='只作当前检查安排')
                self.assertNotIn('limitations',page['candidate']['tasks'][0])
            dispatch(self.review,'stage',dict(findings=[row]))
        dispatch(self.review,'submit',dict(limitations=[]))
        submitted=json.loads((self.review/'submitted.json').read_text())
        self.assertEqual(submitted['task_review_fields'],value['task_review_fields'])


if __name__=='__main__':unittest.main()
