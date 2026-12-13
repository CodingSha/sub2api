"""执行取证须交付实际终态，且补交尾部不能跳过命中或冒充已读。"""
import base64
import json
from pathlib import Path
import tempfile
import unittest

from . import candidate_agent, candidate_protocol as protocol, candidate_wire
from .evidence import Evidence, freeze
from .inventory import save
from .stream_source import build_index
from .timeline import build, digest


class ExecutionDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.temporary=tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root=Path(self.temporary.name)
        original=self.root/'original';original.mkdir()
        fields=['1','fixture','session','1','scope','fixture','fixture@example.invalid',
                '1','fixture','1','fixture','openai','/responses','POST','fixture-model','200',
                '', '', 'f','f','1','127.0.0.1','fixture','2026-11-02 08:00:00+08']
        self.bodies=[f'Command: target-{index} '+('命令正文'*700)+'\nStdout: (empty)\nStderr: synthetic failure\nExit Code: 2' for index in range(8)]
        self.bodies.append('Command: short-target\nStdout: ready\nExit Code: 0')
        response={'audit_events':[{'kind':'tool_result','text':body} for body in self.bodies]}
        fields[16]=base64.b64encode('检查执行'.encode()).decode()
        fields[17]=base64.b64encode(json.dumps(response,ensure_ascii=False).encode()).decode()
        (original/'fixture.tsv').write_text('\t'.join(fields)+'\n')
        source=self.root/'source.sqlite';timeline=self.root/'timeline.sqlite';result=self.root/'result.json'
        build_index(original,source,result);build(source,timeline,result)
        self.directory=self.root/'scope';freeze(timeline,self.directory,'fixture','session')
        protocol.initialize(self.directory)
        save(self.directory/'execution-policy.json',dict(require_model_exposure=True))

    def read(self,terms,cursor=0):
        return candidate_wire.decode(candidate_agent.dispatch(self.directory,'execution_sources',dict(terms=terms,cursor=cursor)))

    def test_generic_tool_keeps_protocol_unknown_and_requires_actual_execution(self):
        from .quality_agent import capability
        evidence=Evidence(self.directory)
        try:
            tool=next(alias for alias in evidence.aliases if evidence._row(alias)['chars']==len(self.bodies[-1]))
            refs=[]
            for alias in ['r1',tool]:
                result=candidate_agent.dispatch(self.directory,'record',dict(event_id=alias,start=0,max_chars=500))
                save(self.directory/'exposures'/('generic-'+alias+'.json'),dict(
                    case_id=evidence.manifest['case_id'],result_sha256=[digest(result)]))
                result=candidate_wire.decode(result)
                refs.append(dict(event_id=alias,span_id=result['spans'][0]['span_id']))
            task=dict(id='t1',title='合成检查',goal='检查执行',process=[
                dict(id='t1:f1',refs=[refs[0]]),dict(id='t1:f2',refs=[refs[1]])])
            saved=dict(analysis=dict(tasks=[task]))
            case=dict(id='c1',task_id='t1',capability_kind='tool',capability_name='已观察工具，协议未核明',
                workflow_origin='none',trigger_mode='direct_request',trigger='检查执行',trigger_fact_ids=['t1:f1'],
                definition='工具执行',definition_fact_ids=[],execution_state='completed',
                steps=[dict(name='检查',state='completed',fact_ids=['t1:f2'])],execution_fact_ids=['t1:f2'],
                effect='观察到合成回执',limitations=['没有协议定义'])
            with self.assertRaisesRegex(ValueError,'种类未登记'):
                capability(evidence,saved,case)
            self.assertEqual(capability(evidence,saved,case,allow_generic_tool=True)['capability_kind'],'tool')
            case['execution_fact_ids']=['t1:f1']
            with self.assertRaisesRegex(ValueError,'实际调用'):
                capability(evidence,saved,case,allow_generic_tool=True)
            case['capability_kind']='invented_protocol'
            with self.assertRaisesRegex(ValueError,'种类未登记'):
                capability(evidence,saved,case,allow_generic_tool=True)
        finally:evidence.close()

    def test_long_command_hit_delivers_failed_terminal_and_requires_real_exposure(self):
        result=self.read(['target-0']);tail=next(row for row in result['records'] if row.get('execution_tail'))
        self.assertIn('Exit Code: 2',''.join(span['text'] for span in tail['spans']))
        evidence=Evidence(self.directory)
        try:
            ref=dict(event_id=tail['event_id'],span_id=tail['spans'][-1]['span_id'])
            with self.assertRaises(ValueError):evidence.cite(ref)
            proof=protocol.load(self.directory/'reads'/result['execution_search_receipt'])
            save(self.directory/'exposures/test.json',dict(case_id=evidence.manifest['case_id'],result_sha256=[proof['result_sha256']]))
            self.assertIn('Exit Code: 2',evidence.cite(ref)['quote'])
        finally:evidence.close()

    def test_short_result_does_not_duplicate_tail(self):
        result=self.read(['short-target'])
        self.assertEqual(len(result['records']),1)
        self.assertTrue(result['records'][0]['execution_tail_included'])

    def test_saving_tool_fact_first_delivers_terminal_and_does_not_commit_early(self):
        from .task_index import build as build_task_index
        build_task_index(self.directory)
        def expose(value):
            save(self.directory/'exposures'/('test-'+digest(value)+'.json'),
                 dict(case_id=protocol.load(self.directory/'manifest.json')['case_id'],result_sha256=[digest(value)]))
        user=candidate_agent.dispatch(self.directory,'record',dict(event_id='r1',start=0,max_chars=100));expose(user)
        user=candidate_wire.decode(user)
        ref=dict(event_id='r1',span_id=user['spans'][0]['span_id'])
        candidate_agent.dispatch(self.directory,'attributions',dict(items=[dict(event_id='r1',kind='person_instruction',reason='合成本人输入',refs=[ref])]))
        alias=self.read(['target-0'])['records'][0]['event_id']
        command=candidate_agent.dispatch(self.directory,'record',dict(event_id=alias,start=0,max_chars=500));expose(command)
        command=candidate_wire.decode(command)
        args=dict(task=dict(id='t1',title='合成执行检查',goal='检查执行',goal_state='observed',goal_refs=[ref],
            process=[dict(id='f1',text='该次工具命令的终态须另核',refs=[dict(event_id=alias,span_id=command['spans'][0]['span_id'])],person_stage=None)],
            outcome='尚未判断执行结果',outcome_refs=[],limitations=['仅工程夹具']))
        before=(self.directory/'task-agent-staged.json').read_bytes()
        result=candidate_agent.dispatch(self.directory,'observed_task',args)
        self.assertEqual(result['state'],'execution_context_required')
        self.assertEqual((self.directory/'task-agent-staged.json').read_bytes(),before)
        raw=candidate_wire.decode(result)
        self.assertIn('Exit Code: 2',''.join(s['text'] for row in raw['records'] for s in row['spans']))
        expose(result)
        saved=candidate_agent.dispatch(self.directory,'observed_task',args)
        self.assertEqual(saved['accepted'],['t1:f1'])

    def test_byte_paging_preserves_each_hit_and_terminal_exactly_once(self):
        cursor=0;hits=[];tails=[];pages=[]
        while True:
            result=self.read(['target'],cursor);pages.append(result)
            hits.extend(row['event_id'] for row in result['records'] if 'search_hit' in row)
            tails.extend(row['event_id'] for row in result['records'] if row.get('execution_tail') or row.get('execution_tail_included'))
            self.assertLessEqual(len(json.dumps(candidate_wire.encode(result),ensure_ascii=False).encode()),24000)
            if result['next_cursor'] is None:break
            self.assertGreater(result['next_cursor'],cursor);cursor=result['next_cursor']
        self.assertEqual(len(hits),9);self.assertEqual(len(set(hits)),9)
        self.assertEqual(sorted(hits),sorted(tails));self.assertGreater(len(pages),1)

    def test_plain_source_search_retains_original_hit_window(self):
        candidate=self.read(['target-0'])
        plain=candidate_wire.decode(candidate_agent.dispatch(self.directory,'all_sources',dict(terms=['target-0'],cursor=0)))
        self.assertEqual(len(plain['records']),1)
        self.assertEqual(plain['records'][0],candidate['records'][0])
        self.assertNotIn('Exit Code: 2',''.join(row['text'] for row in plain['records'][0]['spans']))

    def test_unshippable_hit_is_rejected_instead_of_silently_dropping_tail(self):
        evidence=Evidence(self.directory)
        try:
            raw=evidence.search(['target-0'])
            before=digest(raw)
            with self.assertRaisesRegex(ValueError,'不截断尾部'):
                protocol.execution_windows(evidence,raw,maximum_bytes=100)
            self.assertEqual(digest(raw),before)
        finally:evidence.close()
