"""原始捕获中遗漏资料、实际交付时序和独立会话的完整材料门槛。"""
import base64
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from . import candidate_agent, candidate_protocol as protocol, candidate_review, candidate_task_sources as sources
from .evidence import Evidence, freeze
from .inventory import save
from .quality_rule import ITEM_CODES
from .stream_source import build_index
from .task_index import build as build_task_index
from .task_agent import dispatch as save_task, state
from .timeline import build, digest


class FullTaskSourceGateTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
        origin=self.root/'raw';origin.mkdir()
        response=dict(audit_events=[dict(kind='tool_result',text='设备参数值1'),
                                   dict(kind='tool_result',text='另一版本条件\n'+'中段资料😀\n'*1500+'另有8W配置'),
                                   dict(kind='assistant',text='答复原句')])
        values=['1','fixture','session','1','scope','fixture','fixture@example.invalid','1','fixture','1','fixture','openai','/responses','POST','fixture-model','200',
                base64.b64encode('请查询设备参数'.encode()).decode(),base64.b64encode(json.dumps(response,ensure_ascii=False).encode()).decode(),
                'f','f','1','127.0.0.1','fixture','2026-11-02 08:00:00+08']
        (origin/'fixture.tsv').write_text('\t'.join(values)+'\n')
        source=self.root/'source.sqlite';timeline=self.root/'timeline.sqlite';receipt=self.root/'index.json'
        build_index(origin,source,receipt);build(source,timeline,receipt)
        self.directory=self.root/'case';freeze(timeline,self.directory,'fixture','session');protocol.initialize(self.directory)
        build_task_index(self.directory);save(self.directory/'execution-policy.json',dict(require_model_exposure=True))
        self.evidence=Evidence(self.directory);self.addCleanup(self.evidence.close)
        refs=[]
        for alias in ['r1','r2','r4']:
            value=candidate_agent.dispatch(self.directory,'record',dict(event_id=alias,start=0,max_chars=1000));self.expose(self.directory,value)
            refs.append(dict(event_id=alias,span_id=value['spans'][0]['span_id']))
        self.task=dict(id='t1',title='合成设备查询',goal='查询设备参数',goal_state='observed',goal_refs=[refs[0]],
                       process=[dict(id='p1',text='本人提出设备参数问题',subject='person_instruction',evidence_stage='current_instruction',refs=[refs[0]]),
                                dict(id='p2',text='已见一条工具资料，未声称全部来源已核',subject='tool_feedback',evidence_stage='agent_execution',refs=[refs[1]]),
                                dict(id='p3',text='可见回复文字，不证明外部事实',subject='assistant_claim',evidence_stage='agent_execution',refs=[refs[2]])],
                       outcome='仅有回复',outcome_refs=[refs[2]],limitations=[])
        save_task(self.directory,'task',dict(task=self.task,input_attributions=[dict(event_id='r1',kind='person_instruction',reason='合成问题',refs=[refs[0]])]))
        self.task=state(self.directory,self.evidence)['analysis']['tasks'][0]
        page=protocol.dispatch(self.directory,'group',dict(group_id='g1',cursor=0));self.expose(self.directory,page)
        protocol.dispatch(self.directory,'dispositions',dict(items=[dict(group_id='g1',disposition='task',task_id='t1',reason='合成输入归属',refs=[refs[0]])]))
        found={}
        for operation,terms in [('task_sources',['设备']),('all_sources',['参数']),('execution_sources',['不存在的执行对象'])]:
            value=candidate_agent.dispatch(self.directory,operation,dict(terms=terms,cursor=0));self.expose(self.directory,value);found[operation]=value
        self.selection=dict(tasks=[dict(task_id='t1',scene='合成查询',stages=['current_instruction','agent_execution'],selected=True,reason='只验证工程合同',source_candidate_ids=['t1'])],
                            counter_checks=[dict(item_code=code,task_ids=['t1'],search_receipt=found['task_sources']['search_receipt'],source_search_receipt=found['all_sources']['source_search_receipt'],reason='合成反证查询') for code in ITEM_CODES],
                            execution_checks=[dict(task_id='t1',execution_search_receipt=found['execution_sources']['execution_search_receipt'],relationship='no_match',fact_ids=[],reason='不以未命中证明没有执行')],unselected_candidates=[])

    def expose(self,directory,value):
        save(directory/'exposures'/('program-'+digest(value)+'.json'),dict(case_id=protocol.load(directory/'manifest.json')['case_id'],result_sha256=[digest(value)],program_simulated=True))

    def material(self,directory=None,review=False):
        directory=directory or self.directory;cursor=0;pages=[];scope=None
        while True:
            dispatcher=candidate_review.dispatch if review else candidate_agent.dispatch
            value=dispatcher(directory,'claim_sources',dict(task_id='t1',cursor=cursor,expected_scope_sha256=scope))
            pages.append(value);scope=value['scope_sha256']
            if value['next_cursor'] is None:return pages
            cursor=value['next_cursor']

    def freeze(self):return protocol.dispatch(self.directory,'selection',self.selection)

    def test_freeze_rejects_unread_full_source_search_pages(self):
        check=self.selection['counter_checks'][0]
        path=self.directory/'reads'/protocol.resolve_receipt(self.directory,check['source_search_receipt'],'source')
        proof=protocol.load(path);proof['result']=dict(proof['result'],next_cursor=1);proof['result_sha256']=digest(proof['result']);save(path,proof)
        self.expose(self.directory,proof['result'])
        with self.assertRaisesRegex(ValueError,'全来源反证搜索尚有后续页'):
            self.freeze()

    @patch.object(protocol,'focused_review',new=lambda directory:False)
    def test_legacy_freeze_preserves_unread_scope_and_requires_full_delivery(self):
        self.freeze();chosen=protocol.load(self.directory/'candidate-selection.json')
        scope=chosen['task_source_scopes']['t1']
        self.assertEqual([r['event_id'] for r in scope['records']],['r2','r3'])
        self.assertEqual(scope,sources.build(self.evidence,self.task))
        ref=dict(event_id='r4',quote='答复原句')
        claim=dict(task_id='t1',claim=dict(id='first',label='合成待核断言',artifact_refs=[ref],limitations=[],
            content_kind='assertion',classification_reason='含待核原句',parts=[dict(
            id='p1',assertion='答复原句',artifact_refs=[ref],kind='artifact',goal_relation='incidental',
            goal_reason='只核文字',goal_refs=self.task['goal_refs'],relation='direct',source_refs=[ref],
            scope_status='matched',scope_refs=[ref],explanation='不证明外部设备属性',support_check=dict(
            source_property_quote='答复原句',property_relation='same_property',alternative_status='excluded',scenario='字面片段',refs=[ref]))]))
        with self.assertRaisesRegex(ValueError,'材料尚未完整'):
            candidate_agent.dispatch(self.directory,'task_claim',claim)
        self.assertFalse((self.directory/'candidate-task-claims.json').exists())
        pages=self.material()
        self.assertGreater(len(pages),1)
        with self.assertRaisesRegex(ValueError,'材料尚未完整'):
            candidate_agent.dispatch(self.directory,'task_claim',claim)
        for page in pages:self.expose(self.directory,page)
        candidate_agent.dispatch(self.directory,'task_claim',claim)
        self.assertEqual(protocol.load(self.directory/'candidate-selection.json'),chosen)
        self.assertEqual(sources.require_delivered(self.evidence,self.task,scope),scope)

    def test_later_full_read_cannot_retroactively_validate_earlier_model_input(self):
        from ..candidate_claim_evidence import verify_before_call
        before=[json.dumps(protocol.load(path)['result'],ensure_ascii=False) for path in (self.directory/'reads').glob('*.json')]
        pages=self.material()
        for page in pages:self.expose(self.directory,page)
        required=sources.requirements(sources.build(self.evidence,self.task))
        save(self.directory/'request-1.json',dict(payload=dict(messages=before)))
        with self.assertRaisesRegex(ValueError,'之前进入实际模型请求'):
            verify_before_call(self.directory,1,required,phase='candidate_assessment')
        save(self.directory/'request-2.json',dict(payload=dict(messages=before+[json.dumps(page,ensure_ascii=False) for page in pages])))
        verify_before_call(self.directory,2,required,phase='candidate_assessment')

    def test_review_must_receive_its_own_full_source_pages(self):
        for page in self.material():self.expose(self.directory,page)
        self.freeze();scope=protocol.load(self.directory/'candidate-selection.json')['task_source_scopes']['t1']
        review=self.root/'review';review.mkdir();shutil.copyfile(self.directory/'manifest.json',review/'manifest.json');protocol.initialize(review)
        save(review/'execution-policy.json',dict(require_model_exposure=True));saved=state(self.directory,self.evidence)
        other=Evidence(review)
        try:
            with self.assertRaisesRegex(ValueError,'材料尚未完整'):sources.require_delivered(other,self.task,scope)
            with patch.object(candidate_review,'inputs',return_value=(self.directory,{},saved,[])):
                for page in self.material(review,review=True):self.expose(review,page)
            self.assertEqual(sources.require_delivered(other,self.task,scope),scope)
        finally:other.close()

    def test_scope_cannot_change_after_freeze_even_with_a_new_self_hash(self):
        for page in self.material():self.expose(self.directory,page)
        self.freeze();scope=protocol.load(self.directory/'candidate-selection.json')['task_source_scopes']['t1']
        scope['records']=scope['records'][:1];scope['sha256']=digest({k:v for k,v in scope.items() if k!='sha256'})
        with self.assertRaisesRegex(ValueError,'与冻结选材不一致'):
            sources.require_delivered(self.evidence,self.task,scope)

    @patch.object(protocol,'focused_review',new=lambda directory:False)
    def test_legacy_finish_requires_the_whole_answer_and_retains_external_unknown(self):
        for page in self.material():self.expose(self.directory,page)
        self.freeze()
        def claim(key,quote):
            ref=dict(event_id='r4',quote=quote)
            return dict(task_id='t1',claim=dict(id=key,label='合成文字片段',artifact_refs=[ref],limitations=[],
                content_kind='assertion',classification_reason='合成原句包含待核主张',parts=[dict(
                id='p1',assertion=quote,artifact_refs=[ref],kind='artifact',goal_relation='incidental',goal_reason='只核回复文字',goal_refs=self.task['goal_refs'],
                relation='direct',source_refs=[ref],scope_status='matched',scope_refs=[ref],explanation='不证明外部设备参数',
                support_check=dict(source_property_quote=quote,property_relation='same_property',alternative_status='excluded',scenario='仅核字面片段',refs=[ref]))]))
        candidate_agent.dispatch(self.directory,'task_claim',claim('first','答复'))
        args=dict(task_id='t1',coverage=[dict(goal='实际设备参数',goal_refs=self.task['goal_refs'],required_kind='external',
                                           part_refs=[dict(claim_id='first',part_id='p1')],reason='文字存在不能替代外部结果')],limitations=[])
        with self.assertRaisesRegex(ValueError,'未核对正文'):
            candidate_agent.dispatch(self.directory,'finish_claims',args)
        candidate_agent.dispatch(self.directory,'task_claim',claim('last','原句'))
        args['coverage'][0]['part_refs'].append(dict(claim_id='last',part_id='p1'))
        result=candidate_agent.dispatch(self.directory,'finish_claims',args)
        self.assertIn('goal:1',result['summary']['necessary_unresolved'])
