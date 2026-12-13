"""实际SQLite来源、工具保存和复核各自取证的联合正文合同；不作为语义金标。"""
import base64
from copy import deepcopy
import json
from pathlib import Path
import shutil
import tempfile
import unittest

from . import candidate_agent, candidate_protocol as protocol, candidate_task_claims as claims, candidate_review_claims
from .evidence import Evidence,freeze
from .inventory import save
from .stream_source import build_index
from .timeline import build,digest
from .task_index import build as build_task_index


class ConstructionIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
        origin=self.root/'raw';origin.mkdir()
        response=dict(audit_events=[dict(kind='tool_call',text='Tool: write\nCall ID: call-one\nType: function_call\n\n'+json.dumps(dict(path='/fixture/design.md',content='方案包含模块甲。'),ensure_ascii=False)),
                                   dict(kind='tool_result',text='Tool: write\nCall ID: call-one\nType: function_call_output\n\nCreated file /fixture/design.md')])
        values=['1','fixture','session','1','scope','fixture','fixture@example.invalid','1','fixture','1','fixture','openai','/responses','POST','fixture-model','200',
                base64.b64encode('请写一份包含模块甲的方案'.encode()).decode(),base64.b64encode(json.dumps(response,ensure_ascii=False).encode()).decode(),
                'f','f','1','127.0.0.1','fixture','2026-11-02 08:00:00+08']
        (origin/'fixture.tsv').write_text('\t'.join(values)+'\n')
        build_index(origin,self.root/'source.sqlite',self.root/'index.json')
        build(self.root/'source.sqlite',self.root/'timeline.sqlite',self.root/'index.json')
        self.directory=self.root/'case';freeze(self.root/'timeline.sqlite',self.directory,'fixture','session');protocol.initialize(self.directory)
        build_task_index(self.directory);save(self.directory/'execution-policy.json',dict(require_model_exposure=True))
        self.evidence=Evidence(self.directory);self.addCleanup(self.evidence.close)
        self.read(self.directory)
        ref=lambda event,quote:dict(event_id=event,quote=quote)
        self.task=dict(id='t1',title='合成文档构造',goal='写方案',goal_state='observed',goal_refs=[ref('r1','请写一份包含模块甲的方案')],
            process=[dict(id='p1',text='本人要求方案',subject='person_instruction',evidence_stage='current_instruction',refs=[ref('r1','请写一份包含模块甲的方案')]),
                     dict(id='p2',text='文件创建回执',subject='tool_feedback',evidence_stage='agent_execution',refs=[ref('r3','Created file /fixture/design.md')])],
            outcome='工具返回文件创建',outcome_refs=[ref('r3','Created file /fixture/design.md')],limitations=[])
        from .task_agent import dispatch as save_task,state
        save_task(self.directory,'task',dict(task=self.task,input_attributions=[dict(event_id='r1',kind='person_instruction',reason='合成问题',refs=self.task['goal_refs'])]))
        self.saved=state(self.directory,self.evidence)
        self.task=self.saved['analysis']['tasks'][0]
        from .candidate_task_sources import build as source_scope
        save(self.directory/'candidate-selection.json',dict(tasks=[dict(task_id='t1',selected=True)],task_source_scopes={'t1':source_scope(self.evidence,self.task)}))
        self.claim=dict(id='c1',label='合成正文属性',artifact_refs=[ref('r2','方案包含模块甲。')],content_kind='assertion',classification_reason='核正文包含指定模块，不证明外部技术正确',limitations=[],
            construction=dict(receipt_refs=[ref('r3','Created file /fixture/design.md')],metadata_refs=[dict(event_id=e,observation='occurrence') for e in ('r2','r3')],
                payload_status='literal_artifact_content',execution_status='confirmed_success',explanation='write的content是写入正文，对应成功回执；这是程序夹具的判断'),
            parts=[dict(id='p1',assertion='方案包含模块甲。',artifact_refs=[ref('r2','方案包含模块甲。')],kind='artifact',goal_relation='necessary',goal_reason='目标要求该模块',
                goal_refs=self.task['goal_refs'],relation='direct',source_refs=[ref('r2','方案包含模块甲。')],scope_status='matched',scope_refs=[ref('r3','Created file /fixture/design.md')],
                explanation='只核可见正文属性',support_check=dict(source_property_quote='方案包含模块甲。',property_relation='same_property',scenario='仅核正文含指定模块，不推导外部事实',
                    refs=[ref('r2','方案包含模块甲。')],alternative_status='excluded'))])

    def read(self,directory):
        for alias in ('r1','r2','r3'):
            result=candidate_agent.dispatch(directory,'record',dict(event_id=alias,start=0,max_chars=1000))
            save(directory/'exposures'/('program-'+digest(result)+'.json'),dict(case_id=protocol.load(directory/'manifest.json')['case_id'],result_sha256=[digest(result)],program_simulated=True))

    def finish(self,directory,evidence):
        return claims.dispatch(directory,evidence,self.saved,'finish',dict(task_id='t1',coverage=[dict(goal='方案包含模块甲',goal_refs=self.task['goal_refs'],required_kind='artifact',
            part_refs=[dict(claim_id='c1',part_id='p1')],reason='只核目标正文属性')],limitations=[]))

    def test_tool_call_requires_explicit_joint_evidence_and_closes_with_native_parameters_preserved(self):
        ordinary=deepcopy(self.claim);ordinary.pop('construction')
        with self.assertRaises(ValueError):claims.normalize(self.evidence,self.task,ordinary)
        before=deepcopy(self.claim)
        claims.dispatch(self.directory,self.evidence,self.saved,'claim',dict(task_id='t1',claim=self.claim))
        finished=self.finish(self.directory,self.evidence)
        self.assertTrue(finished['summary']['fully_supported'])
        stored=claims.state(self.directory,self.saved)['t1']
        self.assertEqual(claims.input_claim(self.directory,stored['claims']['c1']),before)
        self.assertEqual(stored['completion']['version'],'zhiyongli-task-claims-20261209.10')
        self.assertEqual(claims.construction_events(self.evidence,{'t1':stored},'t1'),{self.evidence.aliases['r2']})
        self.assertEqual(self.claim,before)

    def test_legacy_contract_rejects_new_fields_without_changing_old_version(self):
        marker=protocol.load(self.directory/protocol.MARKER);marker['version']='zhiyongli-evidence-candidate-20261209.96';save(self.directory/protocol.MARKER,marker)
        self.assertEqual(claims.completion_version(self.directory),'zhiyongli-task-claims-20261209.9')
        with self.assertRaisesRegex(ValueError,'旧冻结'):claims.normalize(self.evidence,self.task,self.claim)

    def test_derived_group_preserves_explicit_construction_and_raw_input(self):
        marker=protocol.load(self.directory/protocol.MARKER)
        save(self.directory/protocol.MARKER,dict(marker,version='zhiyongli-evidence-candidate-20261210.111'))
        submitted=deepcopy(self.claim);submitted.pop('artifact_refs')
        submitted['parts'][0]['assertion']='@artifact:0'
        submitted['parts'][0]['support_check']['source_property_quote']='@source:0'
        before=deepcopy(submitted)
        claims.dispatch(self.directory,self.evidence,self.saved,'claim',dict(task_id='t1',claim=submitted))
        stored=claims.state(self.directory,self.saved)['t1']['claims']['c1']
        self.assertTrue(stored['artifact_refs_derived'])
        self.assertEqual(stored['construction'],self.claim['construction'])
        self.assertEqual(claims.input_claim(self.directory,stored),before)
        self.assertEqual(stored['input_sha256'],digest(before))
        self.assertTrue(self.finish(self.directory,self.evidence)['summary']['fully_supported'])
        self.assertEqual(submitted,before)

    def test_review_must_deliver_and_judge_construction_itself(self):
        claims.dispatch(self.directory,self.evidence,self.saved,'claim',dict(task_id='t1',claim=self.claim));self.finish(self.directory,self.evidence)
        initial=dict(self.saved,claim_support=claims.state(self.directory,self.saved))
        review=self.root/'review';review.mkdir()
        for name in ('manifest.json','task-index.json','task-index.sqlite','candidate-selection.json','execution-policy.json'):shutil.copyfile(self.directory/name,review/name)
        protocol.initialize(review);evidence=Evidence(review)
        try:
            args=dict(task_id='t1',claim=self.claim)
            with self.assertRaises(ValueError):candidate_review_claims.dispatch(review,evidence,self.directory,initial,'claim',args)
            self.read(review)
            candidate_review_claims.dispatch(review,evidence,self.directory,initial,'claim',args)
            self.finish(review,evidence)
            own=candidate_review_claims.result(review,initial)
            self.assertNotEqual(own['t1']['claims']['c1']['judgment_context_id'],initial['claim_support']['t1']['claims']['c1']['judgment_context_id'])
            self.assertEqual(own['t1']['claims']['c1']['construction'],self.claim['construction'])
        finally:evidence.close()
