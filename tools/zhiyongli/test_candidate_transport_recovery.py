"""5xx恢复只保留已知工具检查点，未知上游成本不清零；合成原件不证明真实网络。"""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from . import candidate_transport_recovery as recovery
from . import candidate_release_evidence as release
from .rebuild.inventory import save,file_fingerprint
from .rebuild.timeline import digest


class CandidateTransportRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.parent=self.root/'parent';self.parent.mkdir()
        p=self.parent
        manifest=dict(case_id='f'*64);save(p/'manifest.json',manifest)
        save(p/'candidate-policy.json',dict(version='zhiyongli-evidence-candidate-20261209.101',manifest_sha256=digest(manifest),production_import_allowed=False))
        save(p/'execution-budget.json',dict(case_id=manifest['case_id'],phase='candidate_independent_review',max_requests=100))
        state=dict(runtime='pi',model='deepseek-v4.1-flash-local',runtime_version='1.6.1',reasoning_effort='high',producer_pid=9999999,
            phase='candidate_independent_review',state='needs_receipt_review',requests=2,resume_requests=0,cumulative_requests=2,
            request_limit=100,tool_errors=0,pending_request=2,request_receipts={'1':dict(state='completed'),'2':dict(state='sent_result_unknown')})
        save(p/'run-state.json',state)
        for n in(1,2):save(p/f'request-{n}.json',dict(payload=dict(model='deepseek-v4.1-flash-local')))
        first=dict(role='assistant',stopReason='toolUse',responseId='fixture-success',content=[dict(type='toolCall',id='c1',name='read_review_page',arguments={})])
        response=dict(role='assistant',stopReason='error',responseId=None,content=[])
        save(p/'response-1.json',first);save(p/'http-1.json',dict(status=200))
        save(p/'response-2.json',response);save(p/'assistant-2.json',response);save(p/'http-2.json',dict(status=502))
        body=p/'http-body-2.bin';body.write_text(json.dumps(dict(error=dict(type='upstream_error',message='synthetic unavailable'))))
        save(p/'http-body-2.json',dict(version='zhiyongli-http-body-20261209.1',request_number=2,file=body.name,status=502,closure='eof',
            captured_before_sse_decode=True,http_decoded_body_bytes=True,sha256=file_fingerprint(body)['sha256'],bytes=body.stat().st_size))
        trace=p/'provider-tool-deltas-2.ndjson';trace.write_bytes(b'')
        save(p/'provider-tool-deltas-2.json',dict(version='zhiyongli-provider-tool-deltas-20261209.1',request_number=2,bytes=0,records=0,provider_events_seen=0,
            captured_before_sdk_tool_assembly=True,assistant_stop_reason='error',sha256=file_fingerprint(trace)['sha256']))
        events=[dict(type=kind,toolCallId='c1',toolName='read_review_page')for kind in('tool_execution_start','tool_execution_end')]
        (p/'events.ndjson').write_text(''.join(json.dumps(x)+'\n'for x in events))
        source=p/'implementation/tools/zhiyongli/rebuild/x.py';source.parent.mkdir(parents=True);source.write_text('synthetic-only')
        save(p/'implementation-manifest.json',dict(files={'x.py':file_fingerprint(source)['sha256']}))

    def mutate(self,name,change):
        p=self.parent/name;value=json.loads(p.read_text());change(value);save(p,value)

    def test_failed_generation_stays_unknown_and_all_used_budget_is_preserved(self):
        before={str(p):file_fingerprint(p)['sha256']for p in self.parent.rglob('*')if p.is_file()}
        proof=recovery.prepare(self.parent,self.root/'continued',attempt=1)
        self.assertEqual(proof['upstream_generation_outcome'],'unknown');self.assertFalse(proof['failed_output_adopted'])
        self.assertEqual(proof['cumulative_requests'],2)
        target=self.root/'continued';note=json.loads((target/'resume-parent.json').read_text())
        self.assertEqual(note['cumulative_requests'],2);self.assertEqual(note['abandoned_uncommitted_requests'],['2'])
        self.assertEqual(json.loads((target/'execution-budget.json').read_text())['max_requests'],100)
        self.assertTrue(all(file_fingerprint(Path(p))['sha256']==sha for p,sha in before.items()))
        with self.assertRaises(FileExistsError):recovery.prepare(self.parent,self.root/'second-branch',attempt=1)

    def test_partial_or_unattributed_tool_execution_cannot_be_recovered(self):
        path=self.parent/'events.ndjson';original=path.read_text()
        for kind in('tool_execution_start','tool_execution_end'):
            path.write_text(original+json.dumps(dict(type=kind,toolCallId='unrecorded-call',toolName='save_review_findings'))+'\n')
            with self.subTest(kind=kind),self.assertRaisesRegex(ValueError,'不属于'):recovery.verify_failure(self.parent)
        path.write_text(json.dumps(dict(type='tool_execution_start',toolCallId='c1',toolName='read_review_page'))+'\n')
        with self.assertRaisesRegex(ValueError,'未收口'):recovery.verify_failure(self.parent)

    def test_auth_errors_partial_body_provider_content_and_live_process_are_rejected(self):
        self.mutate('http-2.json',lambda d:d.update(status=401))
        with self.assertRaises(ValueError):recovery.verify_failure(self.parent)
        self.mutate('http-2.json',lambda d:d.update(status=502))
        self.mutate('http-body-2.json',lambda d:d.update(closure='consumer_cancelled'))
        with self.assertRaises(ValueError):recovery.verify_failure(self.parent)
        self.mutate('http-body-2.json',lambda d:d.update(closure='eof'))
        self.mutate('provider-tool-deltas-2.json',lambda d:d.update(provider_events_seen=1))
        with self.assertRaises(ValueError):recovery.verify_failure(self.parent)
        self.mutate('provider-tool-deltas-2.json',lambda d:d.update(provider_events_seen=0))
        with patch.object(recovery,'producer_alive',return_value=True):
            with self.assertRaisesRegex(ValueError,'仍存活'):recovery.verify_failure(self.parent)

    def test_nonempty_model_content_or_exhausted_budget_never_becomes_no_submission_proof(self):
        response=json.loads((self.parent/'response-2.json').read_text());changed=deepcopy(response)
        changed['content']=[dict(type='toolCall',id='c2',name='save_review_findings',arguments={})]
        save(self.parent/'response-2.json',changed);save(self.parent/'assistant-2.json',changed)
        with self.assertRaises(ValueError):recovery.verify_failure(self.parent)
        save(self.parent/'response-2.json',response);save(self.parent/'assistant-2.json',response)
        self.mutate('run-state.json',lambda d:d.update(cumulative_requests=100))
        with self.assertRaises(ValueError):recovery.verify_failure(self.parent)

    def native_chain(self):
        p=self.parent
        contract=p/'implementation/tools/zhiyongli/rebuild/candidate_review_contract.cjs'
        contract.write_text('// 合成复核合同，不证明员工语义\n')
        self.mutate('implementation-manifest.json',lambda d:d['files'].update({contract.name:file_fingerprint(contract)['sha256']}))
        save(p/'execution-policy.json',dict(require_model_exposure=True))
        self.mutate('run-state.json',lambda d:d.update(execution_budget_sha256=file_fingerprint(p/'execution-budget.json')['sha256'],
            contract_sha256=file_fingerprint(contract)['sha256']))
        for n in(1,2):self.mutate(f'request-{n}.json',lambda d:d['payload'].update(reasoning_effort='high'))
        save(p/'assistant-1.json',json.loads((p/'response-1.json').read_text()))
        target=self.root/'continued';recovery.prepare(p,target,attempt=1)
        # recover() 已在原子呈现恢复目录前复制冻结实现和清单；这里直接复用，避免二次覆盖。
        self.assertTrue((target/'implementation/tools/zhiyongli/rebuild/candidate_review_contract.cjs').is_file())
        self.assertTrue((target/'implementation-manifest.json').is_file())
        save(target/'run-state.json',dict(runtime='pi',runtime_version='1.6.1',model='deepseek-v4.1-flash-local',
            reasoning_effort='high',request_limit=100,requests=1,resume_requests=2,cumulative_requests=3,
            state='completed',phase='candidate_independent_review',
            execution_budget_sha256=file_fingerprint(target/'execution-budget.json')['sha256'],
            contract_sha256=file_fingerprint(contract)['sha256']))
        save(target/'request-1.json',dict(payload=dict(model='deepseek-v4.1-flash-local',reasoning_effort='high')))
        response=dict(role='assistant',stopReason='stop',responseId='continued-success',content=[])
        save(target/'response-1.json',response);save(target/'assistant-1.json',response);save(target/'http-1.json',dict(status=200))
        return target

    def test_native_execution_chain_keeps_unknown_and_failed_bytes_instead_of_requiring_success(self):
        target=self.native_chain();before=(self.parent/'run-state.json').read_bytes()
        rows,files,_=release.execution_chain(target)
        self.assertEqual([r['cumulative_requests']for r in rows],[2,3])
        self.assertEqual(rows[0]['state'],'needs_receipt_review')
        self.assertEqual(rows[0]['transport_failure']['proof']['upstream_generation_outcome'],'unknown')
        self.assertEqual(rows[0]['transport_failure']['continuation_context_id'],rows[1]['context_id'])
        self.assertIn(str((self.parent/'http-body-2.bin').resolve()),files)
        self.assertIn(str((target/'transport-recovery.json').resolve()),files)
        self.assertEqual((self.parent/'run-state.json').read_bytes(),before)
        self.assertEqual(json.loads((self.parent/'http-2.json').read_text())['status'],502)
        (target/'transport-recovery.json').unlink()
        with self.assertRaisesRegex(ValueError,'请求终态'):release.execution_chain(target)

    def test_recovery_branch_and_original_failure_are_rechecked_at_packaging(self):
        target=self.native_chain();proof_path=target/'transport-recovery.json';proof=proof_path.read_bytes()
        saved=json.loads(proof);saved['failed_output_adopted']=True
        saved['sha256']=digest({k:v for k,v in saved.items()if k!='sha256'});save(proof_path,saved)
        with self.assertRaisesRegex(ValueError,'原失败不一致'):release.execution_chain(target)
        proof_path.write_bytes(proof)
        note_path=target/'resume-parent.json';note=note_path.read_bytes();saved=json.loads(note)
        saved['abandoned_uncommitted_requests']=[];save(note_path,saved)
        with self.assertRaisesRegex(ValueError,'没有绑定'):release.execution_chain(target)
        note_path.write_bytes(note)
        reservation=self.parent.parent/'transport-recoveries'/(digest(str(self.parent.resolve()))+'.json')
        saved=json.loads(reservation.read_text());saved['target']=str(self.root/'other');save(reservation,saved)
        with self.assertRaisesRegex(ValueError,'没有绑定'):release.execution_chain(target)

    def output_failure(self):
        p=self.parent
        self.mutate('run-state.json',lambda d:d.update(state='output_limit',pending_request=None,
            request_receipts={'1':dict(state='completed'),'2':dict(state='output_limit')}))
        response=dict(role='assistant',stopReason='length',responseId='synthetic-truncated',content=[dict(type='thinking',thinking='合成截断，不是员工判断')])
        save(p/'response-2.json',response);save(p/'assistant-2.json',response);save(p/'http-2.json',dict(status=200))
        event=dict(id=response['responseId'],choices=[dict(index=0,delta={},finish_reason='length')])
        body=p/'http-body-2.bin';body.write_text('data: '+json.dumps(event)+'\n\ndata: [DONE]\n\n')
        save(p/'http-body-2.json',dict(version='zhiyongli-http-body-20261209.1',request_number=2,file=body.name,status=200,
            closure='eof',captured_before_sse_decode=True,http_decoded_body_bytes=True,network_bytes_captured=False,chunks=1,
            sha256=file_fingerprint(body)['sha256'],bytes=body.stat().st_size))
        trace=p/'provider-tool-deltas-2.ndjson';trace.write_text(json.dumps(dict(event_number=1,response_id=response['responseId'],
            choices=[dict(position=0,index=0,finish_reason='length')]))+'\n')
        save(p/'provider-tool-deltas-2.json',dict(version='zhiyongli-provider-tool-deltas-20261209.1',request_number=2,file=trace.name,
            closure='assistant_message',captured_before_sdk_tool_assembly=True,network_bytes_captured=False,assistant_stop_reason='length',
            sha256=file_fingerprint(trace)['sha256'],bytes=trace.stat().st_size,records=1,provider_events_seen=1))

    def test_known_thinking_truncation_preserves_cost_and_is_allowed_only_once(self):
        self.output_failure();target=self.native_chain()
        rows,_,_=release.execution_chain(target)
        proof=rows[0]['transport_failure']['proof']
        self.assertEqual(proof['version'],recovery.OUTPUT_VERSION)
        self.assertEqual(proof['upstream_generation_outcome'],'known_truncated')
        self.assertEqual(proof['cumulative_requests'],2)
        saved=json.loads((target/'run-state.json').read_text());saved.update(state='output_limit',pending_request=None,producer_pid=9999999,
            request_receipts={'1':dict(state='output_limit')})
        save(target/'run-state.json',saved)
        response=dict(role='assistant',stopReason='length',responseId='second-truncation',content=[dict(type='thinking',thinking='another')])
        save(target/'response-1.json',response);save(target/'assistant-1.json',response)
        with self.assertRaisesRegex(ValueError,'已使用一次'):recovery.verify_failure(target)

    def test_truncated_text_or_tool_output_is_not_a_pure_thinking_checkpoint(self):
        self.output_failure()
        for part in [dict(type='text',text='未收口结论'),dict(type='toolCall',id='c2',name='save_review_findings',arguments={})]:
            response=json.loads((self.parent/'response-2.json').read_text());response['content']=[part]
            save(self.parent/'response-2.json',response);save(self.parent/'assistant-2.json',response)
            with self.assertRaisesRegex(ValueError,'非推理内容'):recovery.verify_failure(self.parent)
