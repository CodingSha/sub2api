"""兼容续接保留旧身份、失败和累计预算；程序夹具不是模型证据。"""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from . import candidate_upgrade as upgrade,candidate_protocol as protocol
from .inventory import save,file_fingerprint
from .timeline import digest


class UpgradeTests(unittest.TestCase):
    def setUp(self):
        # 98专用兼容器保持原验证范围，不自动授权新合同继承旧失败链。
        version=patch.object(protocol,'VERSION','zhiyongli-evidence-candidate-20261209.98')
        version.start();self.addCleanup(version.stop)
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
        self.source=self.root/'source';self.source.mkdir()
        self.parent=self.root/'parent';self.parent.mkdir()
        manifest=dict(case_id='f'*64)
        save(self.parent/'manifest.json',manifest)
        save(self.parent/protocol.MARKER,dict(version='zhiyongli-evidence-candidate-20261209.96',manifest_sha256=digest(manifest),production_import_allowed=False))
        save(self.parent/'execution-budget.json',dict(case_id=manifest['case_id'],phase='candidate_assessment',max_requests=100))
        save(self.parent/'execution-policy.json',dict(require_model_exposure=True))
        save(self.parent/'candidate-selection.json',dict(tasks=[dict(task_id='t1',selected=True)]))
        save(self.parent/'task-agent-staged.json',dict(analysis=dict(tasks=[]),items=[dict(quality_score=dict(observations=[dict(facet_code='P11',state='scored',level=3)]))]))
        save(self.parent/'task-index.json',{});(self.parent/'task-index.sqlite').write_bytes(b'program-only-index')
        frozen=self.parent/'implementation/tools/zhiyongli/rebuild';frozen.mkdir(parents=True)
        files={}
        for name in upgrade.CARRY_FILES:
            text='合成合同 '+name
            (self.source/name).write_text(text);(frozen/name).write_text(text)
            files[name]=file_fingerprint(frozen/name)['sha256']
        save(self.parent/'implementation-manifest.json',dict(files=files))
        save(self.parent/'run-state.json',dict(runtime='pi',runtime_version='1.6.1',model='deepseek-v4.1-flash-local',reasoning_effort='high',phase='candidate_assessment',
            state='output_limit',request_limit=100,requests=3,cumulative_requests=3,resume_requests=0,tool_errors=1,inherited_tool_errors=0,pending_request=None))
        for n in (1,2,3):
            save(self.parent/f'request-{n}.json',dict(payload=dict(model='deepseek-v4.1-flash-local')))
            save(self.parent/f'response-{n}.json',dict(responseId='program-'+str(n),stopReason='length'if n==3 else 'toolUse',content=[dict(type='thinking',thinking='合成未提交输出')]))
            save(self.parent/f'http-{n}.json',dict(status=200))

    def test_preparation_preserves_old_checkpoint_failure_and_all_used_requests(self):
        before={str(p):file_fingerprint(p)['sha256']for p in self.parent.rglob('*')if p.is_file()}
        case,note=upgrade.prepare(self.parent,self.root/'upgrade',self.source)
        self.assertEqual(note['inherited_requests'],3);self.assertEqual(note['historical_known_output_failures'],1)
        self.assertFalse(note['adopted_failed_output']);self.assertFalse(note['formal_compatibility_verified'])
        self.assertEqual(protocol.load(case/'resume-parent.json')['cumulative_requests'],3)
        self.assertEqual(protocol.load(case/'execution-budget.json')['max_requests'],100)
        self.assertEqual(protocol.load(case/'candidate-policy.inherited.json')['version'],'zhiyongli-evidence-candidate-20261209.96')
        self.assertEqual(protocol.load(case/protocol.MARKER)['version'],protocol.VERSION)
        self.assertEqual((case/'task-agent-staged.json').read_bytes(),(self.parent/'task-agent-staged.json').read_bytes())
        self.assertTrue(all(file_fingerprint(Path(p))['sha256']==sha for p,sha in before.items()))

    def test_unknown_budget_exhaustion_and_nontrivial_failed_output_are_not_automatically_recovered(self):
        for kind in ('unknown','exhausted','adoptable_text','old_claims','old_e','scoring_change'):
            with self.subTest(kind=kind):
                state=protocol.load(self.parent/'run-state.json');response=protocol.load(self.parent/'response-3.json')
                saved=protocol.load(self.parent/'task-agent-staged.json')
                if kind=='unknown':response['stopReason']='aborted'
                if kind=='exhausted':state['cumulative_requests']=100
                if kind=='adoptable_text':response['content'].append(dict(type='text',text='未采用的结论'))
                if kind=='old_claims':save(self.parent/'candidate-task-claims.json',dict(t1=dict(claims={'c1':{}})))
                if kind=='old_e':saved['items'][0]['quality_score']['observations'][0]['facet_code']='E13'
                if kind=='scoring_change':(self.source/'candidate_decision.py').write_text('已改变规则')
                save(self.parent/'run-state.json',state);save(self.parent/'response-3.json',response);save(self.parent/'task-agent-staged.json',saved)

                with self.assertRaises(ValueError):upgrade.compatibility(self.parent,self.source)
                if(self.parent/'candidate-task-claims.json').exists():(self.parent/'candidate-task-claims.json').unlink()
                state['cumulative_requests']=3;response.update(stopReason='length',content=[dict(type='thinking',thinking='合成未提交输出')])
                saved['items'][0]['quality_score']['observations'][0]['facet_code']='P11'
                save(self.parent/'run-state.json',state);save(self.parent/'response-3.json',response);save(self.parent/'task-agent-staged.json',saved)

    def test_new_contract_cannot_silently_reuse_98_only_compatibility(self):
        with patch.object(protocol,'VERSION','zhiyongli-evidence-candidate-20261209.99'):
            with self.assertRaisesRegex(ValueError,'只接收'):upgrade.compatibility(self.parent,self.source)
