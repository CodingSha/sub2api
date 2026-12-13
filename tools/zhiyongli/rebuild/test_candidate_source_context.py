"""标题原文交付与模型实际读取边界；不将标题当作型号或数量结论。"""
import base64
import json
from pathlib import Path
import tempfile
import unittest

from . import candidate_agent, candidate_protocol as protocol, candidate_wire
from .candidate_source_context import heading_windows
from .evidence import Evidence,freeze
from .inventory import save
from .stream_source import build_index
from .task_index import build as build_task_index
from .timeline import build,digest


class HeadingTests(unittest.TestCase):
    def texts(self,text,start,end):return [text[w['start']:w['end']] for w in heading_windows(text,start,end)]

    def test_same_record_different_sections_keep_correct_hierarchy_and_unicode_offsets(self):
        text='# 查询聚合\n## 1. [设备专业版](https://example.invalid/a)\n甲段\n## 2. [设备标准版](https://example.invalid/b)\n乙段 参数值\n'
        start=text.index('参数值')
        self.assertEqual(self.texts(text,start,start+3),['# 查询聚合','## 2. [设备标准版](https://example.invalid/b)'])

    def test_fenced_code_inline_hash_and_indented_code_do_not_change_heading(self):
        text='# 资料\n## 实际章节\n```python\n# 假标题\n```\n    # 缩进代码\n行内 # 也不是标题\n目标内容'
        self.assertEqual(self.texts(text,text.index('目标'),len(text)),['# 资料','## 实际章节'])

    def test_cross_section_quote_retains_both_sections_instead_of_one_document_claim(self):
        text='# 检索\n## 标准版\n第一段\n## 另一个版本\n第二段\n'
        self.assertEqual(self.texts(text,text.index('第一段'),len(text)),['# 检索','## 标准版','## 另一个版本'])

    def test_nested_headings_and_long_title_are_only_literal_bounded_windows(self):
        text='# 根\n## '+('标题'*400)+'\n### 小节\n目标'
        parts=self.texts(text,text.index('目标'),len(text))
        self.assertEqual(parts[0],'# 根');self.assertEqual(parts[-1],'### 小节')
        self.assertEqual(len(parts[1]),600)
        self.assertEqual(self.texts('没有标题，只有目标',7,9),[])
        for start,end in [(0,0),(-1,2),(0,len(text)+1),(False,1)]:
            with self.assertRaisesRegex(ValueError,'坐标'):heading_windows(text,start,end)


class SourceContextDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.temporary=tempfile.TemporaryDirectory();self.addCleanup(self.temporary.cleanup)
        self.root=Path(self.temporary.name);source=self.root/'original';source.mkdir()
        self.body='# Search Results\n## 1. [不同版本](https://example.invalid/a)\n原文甲\n## 2. [实际片段标题](https://example.invalid/b)\n'+('前文'*500)+'目标参数文字'+('后文'*500)
        fields=['1','fixture','session','1','scope','fixture','fixture@example.invalid','1','fixture','1','fixture','openai','/responses','POST','fixture-model','200',
                base64.b64encode('请查询设备参数'.encode()).decode(),base64.b64encode(json.dumps(dict(audit_events=[dict(kind='tool_result',text=self.body)]),ensure_ascii=False).encode()).decode(),
                'f','f','1','127.0.0.1','fixture','2026-11-02 08:00:00+08']
        (source/'fixture.tsv').write_text('\t'.join(fields)+'\n')
        index=self.root/'source.sqlite';timeline=self.root/'timeline.sqlite';result=self.root/'result.json'
        build_index(source,index,result);build(index,timeline,result)
        self.directory=self.root/'scope';freeze(timeline,self.directory,'fixture','session');protocol.initialize(self.directory)
        build_task_index(self.directory);save(self.directory/'execution-policy.json',dict(require_model_exposure=True))

    def expose(self,value):
        save(self.directory/'exposures'/('test-'+digest(value)+'.json'),dict(case_id=protocol.load(self.directory/'manifest.json')['case_id'],result_sha256=[digest(value)]))

    def test_record_search_delivers_heading_with_match_without_altering_original_or_claiming_scope(self):
        value=candidate_agent.dispatch(self.directory,'record_search',dict(event_id='r2',terms=['目标参数'],cursor=0));page=candidate_wire.decode(value)
        headings=[p for p in page['records'] if p.get('search_heading_context')]
        self.assertEqual(len(headings),2)
        text=''.join(span['text'] for p in headings for span in p['spans'])
        self.assertIn('实际片段标题',text);self.assertNotIn('不同版本',text)
        self.assertTrue(any('目标参数' in span['text'] for p in page['records'] for span in p['spans']))
        self.assertLessEqual(len(json.dumps(value,ensure_ascii=False).encode()),24000)
        self.assertTrue(all(p['event_id']=='r2' for p in page['records']))

    def test_single_character_search_stays_literal_and_bounded_within_known_record(self):
        value=candidate_agent.dispatch(self.directory,'record_search',dict(event_id='r2',terms=['标'],cursor=0))
        page=candidate_wire.decode(value)
        self.assertTrue(page['records']);self.assertTrue(all(row['event_id']=='r2' for row in page['records']))
        self.assertLessEqual(len(json.dumps(value,ensure_ascii=False).encode()),24000)
        for terms in [[''],[' ']]:
            with self.assertRaises(ValueError):candidate_agent.dispatch(self.directory,'record_search',dict(event_id='r2',terms=terms,cursor=0))

    def test_fact_submission_requires_actual_heading_delivery_and_does_not_commit_early(self):
        user=candidate_agent.dispatch(self.directory,'record',dict(event_id='r1',start=0,max_chars=100));self.expose(user)
        ref=dict(event_id='r1',span_id=candidate_wire.decode(user)['spans'][0]['span_id'])
        candidate_agent.dispatch(self.directory,'attributions',dict(items=[dict(event_id='r1',kind='person_instruction',reason='合成本人输入',refs=[ref])]))
        start=self.body.index('目标参数文字')
        for lo,size in [(start,6),(len(self.body)-600,600)]:
            value=candidate_agent.dispatch(self.directory,'record',dict(event_id='r2',start=lo,max_chars=size));self.expose(value)
        args=dict(task=dict(id='t1',title='设备查询',goal='查询设备参数',goal_state='observed',goal_refs=[ref],
            process=[dict(id='f1',text='本人请求设备参数',subject='person_instruction',evidence_stage='current_instruction',refs=[ref]),
                     dict(id='f2',text='实际回执中出现参数文字，未推断数量或版本适用',subject='tool_feedback',evidence_stage='agent_execution',refs=[dict(event_id='r2',quote='目标参数文字')])],
            outcome='尚未核清参数归属',outcome_refs=[],limitations=[]))
        result=candidate_agent.dispatch(self.directory,'observed_task',args);page=candidate_wire.decode(result)
        self.assertEqual(page['state'],'execution_context_required');self.assertEqual(page['accepted'],[])
        headings=[p for p in page['records'] if p.get('source_heading_context')]
        self.assertTrue(any('实际片段标题' in span['text'] for p in headings for span in p['spans']))
        self.assertFalse(any(t['id']=='t1' for t in protocol.load(self.directory/'task-agent-staged.json')['analysis']['tasks']))
        again=candidate_wire.decode(candidate_agent.dispatch(self.directory,'observed_task',args))
        self.assertEqual(again['accepted'],[])
        self.expose(result)
        accepted=candidate_agent.dispatch(self.directory,'observed_task',args)
        self.assertNotEqual(accepted.get('state'),'execution_context_required')
