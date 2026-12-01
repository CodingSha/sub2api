"""验证来源误归、重复历史、未知内容和修订恢复的边界。"""
import base64
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from .stream_source import build_index, store_text
from .timeline import build, extract, complete_prefix_fields, source_flag


class TimelineTests(unittest.TestCase):
    def test_truncated_protocol_keeps_raw_capture_and_complete_framing_only(self):
        instruction='引用"旧材料"，路径\\input\n😀请评审'
        raw=json.dumps(dict(model='fixture',instructions=instruction),ensure_ascii=True)[:-1]+',"input":"未闭合'
        events=extract(raw,'request',framing=True,truncated=True)
        self.assertEqual(len(events),2)
        self.assertEqual(events[0]['text'],instruction)
        fragment=events[0]['source_fragment']
        self.assertEqual(json.loads(raw[fragment['start']:fragment['end']]),instruction)
        self.assertEqual(fragment['offset_unit'],'unicode_codepoints')
        self.assertEqual(events[1]['text'],raw)
        self.assertEqual(events[1]['kind'],'opaque')
        self.assertFalse(any(e['actor_class']=='candidate_user' for e in events))
        self.assertNotIn('input',complete_prefix_fields(raw))
        self.assertEqual(extract(raw,'request')[0]['actor_class'],'candidate_user')
        self.assertEqual(extract(raw,'request',framing=True,truncated=False)[0]['actor_class'],'candidate_user')

    def test_incomplete_or_repeated_prefix_does_not_invent_framing(self):
        for raw in ('{"model":"fixture","instructions":"未闭合',
                    '{"model":"fixture","model":"other","instructions":"不恢复","input":',
                    '{"model":"fixture","instructions":"不恢复","instructions":"未闭合'):
            events=extract(raw,'request',framing=True,truncated=True)
            self.assertEqual(len(events),1)
            self.assertEqual(events[0]['text'],raw)
            self.assertEqual(events[0]['kind'],'opaque')

    def test_declared_dsh_draft_is_preserved_with_exact_source_slices(self):
        raw='assistant: 工具执行转录\n\n---\nThe message the user is writing right now, cut at the cursor:\n继续😀'
        client=dict(user_agent='deepseek-harness/0.2.2-rc.5 dsh-profile/desktop')
        events=extract(raw,'request',framing=True,client=client)
        self.assertEqual([e['kind'] for e in events],['context','draft'])
        self.assertEqual(events[-1]['text'],'继续😀')
        self.assertFalse(any(e['actor_class']=='candidate_user' for e in events))
        for event in events:
            span=event['source_fragment']
            self.assertEqual(raw[span['start']:span['end']],event['text'])
        # 真人明确要求分析这段包装文字时，不能只因关键词出现而改成未发送草稿。
        quoted='请分析这段客户端文字：\n'+raw
        self.assertEqual(extract(quoted,'request',framing=True,client=client)[0]['actor_class'],'candidate_user')
        self.assertEqual(extract(raw,'request',framing=True,client={})[0]['actor_class'],'candidate_user')

    def test_source_flag_keeps_unknown_and_rejects_truthy_strings(self):
        self.assertIs(source_flag(1),True)
        self.assertIs(source_flag(0),False)
        self.assertIsNone(source_flag(None))
        for value in ('false','1',[],1.0):
            with self.assertRaises(ValueError):source_flag(value)

    def test_user_protocol_tool_result_is_not_human_input(self):
        value = {'messages':[{'role':'user','content':[
            {'type':'tool_result','tool_use_id':'call-1','content':'失败'},
            {'type':'text','text':'只检查，不修改'}]}]}
        events = extract(json.dumps(value), 'request')
        self.assertEqual(events[0]['actor_class'], 'tool')
        self.assertEqual(events[0]['call_id'], 'call-1')
        self.assertEqual(events[1]['actor_class'], 'candidate_user')

    def test_known_tool_header_does_not_scan_body(self):
        value = {'audit_events':[{'kind':'tool_call','text':'Tool: read\nCall ID: real\nType: function_call\n\nCall ID: fake'},
                                 {'kind':'user','text':'Call ID: not-a-tool'}]}
        events = extract(json.dumps(value), 'request')
        self.assertEqual(events[0]['call_id'], 'real')
        self.assertIsNone(events[1]['call_id'])

    def test_unknown_event_is_retained_and_not_claimed(self):
        text = json.dumps({'audit_events':[{'kind':'future','text':'不可丢失'}]})
        event = extract(text, 'request')[0]
        self.assertEqual(event['text'], '不可丢失')
        self.assertEqual(event['actor_class'], 'context')
        self.assertIn('unsupported_audit_kind', event['issues'])

    def test_repeated_history_and_real_repeat_are_not_deduplicated(self):
        text = json.dumps({'input':[{'role':'user','content':'继续'}, {'role':'assistant','content':'收到'},
                                   {'role':'user','content':'继续'}]})
        events = extract(text, 'request')
        self.assertEqual(len(events), 3)
        self.assertEqual(events[0]['placement'], 'payload_history')
        self.assertEqual(events[-1]['placement'], 'payload_tail')
        self.assertNotEqual(events[0]['pointer'], events[-1]['pointer'])

    def test_plain_wrapper_is_retained_for_attribution(self):
        text = '<system-reminder>用户引用的内容</system-reminder>请检查'
        self.assertEqual(extract(text, 'request')[0]['text'], text)

    def test_sse_uses_unique_completed_output_and_restricts_reasoning(self):
        payload = {'type':'response.completed','response':{'output':[
            {'type':'reasoning','summary':[]},
            {'role':'assistant','type':'message','content':[{'type':'output_text','text':'未验证'}]}]}}
        events = extract('event: response.completed\ndata: '+json.dumps(payload)+'\n\n', 'response')
        self.assertTrue(events[0]['restricted'])
        self.assertEqual(events[1]['text'], '未验证')
        self.assertEqual(events[1]['pointer'], '/sse/0/data/response/output/1/content/0/text')
        self.assertEqual(extract('data: {"type":"response.output_text.delta","delta":"半句"}\n\n', 'response')[0]['kind'], 'opaque_response')

    def test_resume_and_revision_keep_history_without_duplicate_credit(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder); original = root/'original'; original.mkdir()
            fields = ['1','fixture','session','1','scope','fixture','fixture@example.invalid',
                      '1','fixture','1','fixture','openai','/responses','POST','fixture-model','200',
                      base64.b64encode('检查'.encode()).decode(),base64.b64encode('尚未验证'.encode()).decode(),
                      'f','f','1','127.0.0.1','fixture','2026-11-02 08:00:00+08']
            (original/'fixture.tsv').write_text('\t'.join(fields)+'\n')
            source = root/'source.sqlite'; timeline = root/'timeline.sqlite'; output = root/'output.json'
            build_index(original, source, output)
            first = build(source, timeline, output)
            second = build(source, timeline, output)
            self.assertEqual(first['counters']['events_written'], 2)
            self.assertEqual(second['counters']['reused_requests'], 1)
            with sqlite3.connect(source) as db:
                sha, _ = store_text(db, '检查并核验')
                db.execute('UPDATE requests SET content_sha256=?,content_chars=5 WHERE id=1', (sha,))
            changed = build(source, timeline, output)
            self.assertEqual(changed['counters']['revised_requests'], 1)
            with sqlite3.connect(timeline) as db:
                self.assertEqual(db.execute('SELECT count(*) FROM events WHERE active=1').fetchone()[0], 2)
                self.assertEqual(db.execute('SELECT count(*) FROM events WHERE active=0').fetchone()[0], 2)
                self.assertEqual(db.execute('SELECT count(*) FROM invalidations').fetchone()[0], 1)
                meta = json.loads(db.execute('SELECT metadata FROM events WHERE active=1 LIMIT 1').fetchone()[0])
                self.assertIsNone(meta['occurred_at'])
                self.assertEqual(meta['attribution'], 'unconfirmed')


if __name__ == '__main__':unittest.main()
