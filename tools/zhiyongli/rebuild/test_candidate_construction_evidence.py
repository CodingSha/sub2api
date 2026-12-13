"""联合来源只核关系和事前交付，不把成功或内容质量写成程序结论。"""
from contextlib import nullcontext
from copy import deepcopy
from types import SimpleNamespace
import unittest

from .candidate_construction_evidence import link,validate,references


class ConstructionEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.rows={
            'r1':dict(id='r1',kind='tool_call',call_id='call-1',request_row=1,session_id='session',chars=1000,body_sha256='a'*64),
            'r2':dict(id='r2',kind='tool_result',call_id='call-1',request_row=1,session_id='session',chars=100,body_sha256='b'*64),
            'r3':dict(id='r3',kind='tool_result',call_id='call-2',request_row=2,session_id='other',chars=100,body_sha256='c'*64)}
        self.exposed={'r1','r2','r3'}
        self.allowed={key:{} for key in self.rows}
        self.e=SimpleNamespace(allowed=self.allowed,reverse={key:key for key in self.rows},manifest=dict(case_id='program-only'),
            _row=lambda key:self.rows[key],_header=lambda row:dict(restricted=False,requires_input_attribution=False),
            cite=lambda ref:(dict(event_id=ref['event_id'],record_alias=ref['event_id'],metadata=self.rows[ref['event_id']])
                if ref.get('observation')=='occurrence' else
                dict(event_id=ref['event_id'],record_alias=ref['event_id'],quote=ref['quote'],start=0,end=len(ref['quote']))),
            citation_validation=nullcontext,_citation_records=lambda alias,**kwargs:
                [dict(event_id=alias,start=0,end=self.rows[alias]['chars'],spans=[])] if alias in self.exposed else [])
        self.payload=[dict(event_id='r1',quote='拟写入的正文')]
        self.receipts=[dict(event_id='r2',quote='工具实际返回文本')]
        self.task=dict(id='t1',process=[dict(refs=self.receipts)])

    def test_matching_payload_and_receipt_link_without_claiming_success_or_scoring(self):
        original=deepcopy((self.payload,self.receipts,self.task))
        proof=link(self.e,self.task,self.payload,self.receipts)
        self.assertEqual(proof['pairs'][0]['relation'],'same_request_and_call_id')
        for flag in ['execution_success_verified','artifact_content_verified','score_changes_allowed']:
            self.assertFalse(proof[flag])
        self.assertEqual((self.payload,self.receipts,self.task),original)

    def test_cross_call_cross_session_background_and_unread_sources_are_rejected(self):
        with self.assertRaises(ValueError):link(self.e,dict(id='t1',process=[dict(refs=[dict(event_id='r3',quote='其他任务回执')])]),self.payload,[dict(event_id='r3',quote='其他任务回执')])
        self.rows['r2']['request_row']=2;self.rows['r2']['session_id']='other'
        with self.assertRaises(ValueError):link(self.e,self.task,self.payload,self.receipts)
        self.rows['r2'].update(request_row=1,session_id='session');self.allowed['r2']['context_only']=True
        with self.assertRaises(ValueError):link(self.e,self.task,self.payload,self.receipts)
        self.allowed['r2'].clear();self.exposed.remove('r1')
        with self.assertRaisesRegex(ValueError,'实际交付'):link(self.e,self.task,self.payload,self.receipts)

    def test_failure_text_is_not_automatically_converted_to_success(self):
        proof=link(self.e,self.task,self.payload,[dict(event_id='r2',quote='写入失败')])
        self.assertFalse(proof['execution_success_verified'])
        self.assertFalse(proof['artifact_content_verified'])

    def test_same_session_later_receipt_and_no_unrelated_receipt_borrowing(self):
        self.rows['r2']['request_row']=2
        self.assertEqual(link(self.e,self.task,self.payload,self.receipts)['pairs'][0]['relation'],'same_session_and_call_id')
        with self.assertRaisesRegex(ValueError,'没有明确Call ID'):
            self.rows['r1']['call_id']=None
            link(self.e,self.task,self.payload,self.receipts)

    def claim(self):
        return dict(artifact_refs=self.payload,content_kind='assertion',parts=[dict(kind='artifact',relation='direct')],
            construction=dict(receipt_refs=self.receipts,metadata_refs=[dict(event_id=key,observation='occurrence') for key in ('r1','r2')],
                payload_status='literal_artifact_content',execution_status='confirmed_success',explanation='合成写入正文与成功回执的模型判断，不是外部事实真值'))

    def test_explicit_construction_requires_all_real_occurrence_metadata(self):
        claim=self.claim();before=deepcopy(claim)
        self.assertEqual(len(validate(self.e,self.task,claim)['pairs']),1)
        self.assertEqual(claim,before)
        self.assertEqual(len(references(claim)),3)
        for refs in (claim['construction']['metadata_refs'][:1],
                     [dict(event_id='r1',observation='occurrence')]*2,
                     [dict(event_id='r1',observation='occurrence'),dict(event_id='r3',observation='occurrence')],
                     [dict(event_id='r1',observation='occurrence',call_id='self-supplied'),dict(event_id='r2',observation='occurrence')]):
            changed=deepcopy(claim);changed['construction']['metadata_refs']=refs
            with self.assertRaises(ValueError):validate(self.e,self.task,changed)

    def test_unknown_or_failed_construction_stays_unknown_and_cannot_self_prove_external_facts(self):
        for key,status in [('payload_status','instructions_or_unknown'),('execution_status','failed_or_unknown')]:
            claim=self.claim();claim['construction'][key]=status
            with self.assertRaisesRegex(ValueError,'unresolved'):validate(self.e,self.task,claim)
            claim['parts'][0]['relation']='unresolved'
            self.assertFalse(validate(self.e,self.task,claim)['score_changes_allowed'])
        for kind in ('external','execution'):
            claim=self.claim();claim['parts'][0]['kind']=kind
            with self.assertRaisesRegex(ValueError,'产物属性'):validate(self.e,self.task,claim)
        claim=self.claim();claim.update(content_kind='context',parts=[])
        with self.assertRaisesRegex(ValueError,'产物属性'):validate(self.e,self.task,claim)

    def test_empty_sessions_do_not_link_unrelated_requests(self):
        self.rows['r1']['session_id']='';self.rows['r2'].update(session_id='',request_row=2)
        with self.assertRaisesRegex(ValueError,'没有当前任务'):validate(self.e,self.task,self.claim())
