"""时限只能形成已收口检查点；未知请求不能借新边界恢复或清零额度。"""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from . import candidate_run
from .execution import audit,time_boundary
from .inventory import save,file_fingerprint
from .production_runner import recover
from .resume import verify


class TimeBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.temporary=tempfile.TemporaryDirectory();self.addCleanup(self.temporary.cleanup)
        self.root=Path(self.temporary.name);self.parent=self.root/'parent';self.parent.mkdir()
        # 模拟探针已冻结同版实现，时限和阶段轮换均遵守真实恢复合同。
        source=self.parent/'implementation/tools/zhiyongli/rebuild/pi_probe.mjs'
        source.parent.mkdir(parents=True)
        source.write_bytes(Path(__file__).with_name(source.name).read_bytes())
        save(self.parent/'implementation-manifest.json',dict(files={source.name:file_fingerprint(source)['sha256']}))
        save(self.parent/'manifest.json',dict(case_id='synthetic'))
        save(self.parent/'execution-budget.json',dict(case_id='synthetic',phase='candidate_assessment',max_requests=100))
        save(self.parent/'task-agent-staged.json',dict(analysis=dict(tasks=[]),items=[]))
        self.state=dict(runtime='pi',model='deepseek-v4.1-flash-local',runtime_version='1.6.1',requests=2,resume_requests=5,
            cumulative_requests=7,request_limit=100,state='time_budget_exhausted',stop_cause='time_budget_exhausted',
            execution_deadline_policy='checkpoint_before_request',execution_timeout_ms=1000)
        self.proof=dict(version='zhiyongli-request-boundary-20261207.1',policy='checkpoint_before_request',
            request_sent=False,limit_ms=1000,elapsed_ms=1001,requests=2,cumulative_requests=7)
        for number in [1,2]:
            save(self.parent/f'request-{number}.json',dict(payload=dict(model='deepseek-v4.1-flash-local')))
            save(self.parent/f'response-{number}.json',dict(stopReason='toolUse',responseId='synthetic-'+str(number)))
            save(self.parent/f'http-{number}.json',dict(status=200))
        self.persist()

    def persist(self):
        save(self.parent/'run-state.json',self.state);save(self.parent/'time-boundary.json',self.proof)

    def test_known_boundary_recovery_keeps_budget_and_binds_parent_proof(self):
        self.assertEqual(time_boundary(self.parent,self.state),self.proof)
        before=(self.parent/'task-agent-staged.json').read_bytes()
        child=self.root/'child';note=recover(self.parent,child,1)
        self.assertEqual(note['cumulative_requests'],7)
        self.assertEqual(note['files']['time-boundary.json'],file_fingerprint(self.parent/'time-boundary.json')['sha256'])
        self.assertEqual(json.loads((child/'execution-budget.json').read_text())['max_requests'],100)
        self.assertEqual((child/'task-agent-staged.json').read_bytes(),before)
        verify(child)
        self.proof['elapsed_ms']+=1;self.persist()
        with self.assertRaisesRegex(ValueError,'父阶段已改变'):verify(child)

    def test_partial_response_and_inflight_state_are_not_checkpoint_boundaries(self):
        self.state['pending_request']=2
        with self.assertRaisesRegex(ValueError,'未发送边界'):time_boundary(self.parent,self.state)
        del self.state['pending_request']
        save(self.parent/'response-2.json',dict(stopReason='aborted',responseId='synthetic-aborted'))
        self.assertEqual(audit(self.parent,persist=False)['unknown_requests'],1)
        with self.assertRaisesRegex(ValueError,'未核清'):time_boundary(self.parent,self.state)

    def test_candidate_phase_continues_only_known_unsent_time_boundary(self):
        with patch.object(candidate_run,'launch',side_effect=[RuntimeError('synthetic stop'),dict(cumulative_requests=8)]) as launch:
            current,ledger=candidate_run.phase(self.parent,'candidate_contract.cjs',Path('/runtime'),Path('/config'),None)
        self.assertEqual(current.name,'parent-context-2');self.assertEqual(ledger['cumulative_requests'],8)
        self.assertEqual(launch.call_count,2)
        self.assertEqual(json.loads((current/'resume-parent.json').read_text())['cumulative_requests'],7)
        self.state['state']='needs_receipt_review';self.persist()
        with patch.object(candidate_run,'launch',side_effect=RuntimeError('uncertain')),patch.object(candidate_run,'recover') as recovery:
            with self.assertRaises(RuntimeError):candidate_run.phase(self.parent,'candidate_contract.cjs',Path('/runtime'),Path('/config'),None)
            recovery.assert_not_called()

    def test_changed_counters_or_elapsed_policy_are_rejected(self):
        for key,value in [('request_sent',True),('cumulative_requests',0),('elapsed_ms',999),('policy','abort'),('limit_ms',0)]:
            changed=dict(self.proof,**{key:value});save(self.parent/'time-boundary.json',changed)
            with self.assertRaisesRegex(ValueError,'未发送边界'):time_boundary(self.parent,self.state)


if __name__=='__main__':unittest.main()
