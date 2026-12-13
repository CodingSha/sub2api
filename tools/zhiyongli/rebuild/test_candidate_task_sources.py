"""任务材料范围不能只取模型引用的几条，也不能跨冻结范围扩大或删掉其他版本。"""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sqlite3
from types import SimpleNamespace
import unittest
import zlib

from . import candidate_task_sources as sources, candidate_wire


class TaskSourceTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.execute('CREATE TABLE events(id TEXT,request_row INTEGER,active INTEGER,kind TEXT,call_id TEXT)')
        self.db.execute('CREATE TABLE bodies(sha256 TEXT PRIMARY KEY,compressed BLOB)')
        self.rows = {}
        self.bodies = {}
        self.allowed = {}
        self.add('r1', 10, 'text', 'user', '问题')
        self.add('r2', 10, 'tool_result', 'tool', '第一资料列3W和6W')
        self.add('r3', 10, 'tool_result', 'tool', '未被摘要引用的另一资料列8W')
        self.add('r4', 20, 'tool_result', 'tool', '另一请求不能强行当成本任务')
        self.add('r5', 10, 'text', 'assistant', '被核答复')
        self.add('r6', 10, 'tool_result', 'tool', '受限内容', restricted=True)
        self.add('r7', 10, 'opaque', 'tool', '')
        self.add('r8', 10, 'tool_result', 'tool', '第一资料列3W和6W', historical=True)
        self.add('r9', 30, 'text', 'user', '本人提交资料')
        self.db.execute('INSERT INTO events(id,request_row,active) VALUES("not-frozen",10,1)')
        self.task = dict(id='t1', goal_refs=[dict(event_id='r1')], outcome_refs=[dict(event_id='r5')],
                         process=[dict(subject='tool_feedback', refs=[dict(event_id='r2')]),
                                  dict(subject='submitted_material', refs=[dict(event_id='r9')])])
        self.reads = []
        self.evidence = SimpleNamespace(directory=Path('/program-only'), db=self.db, allowed=self.allowed,
                                        reverse={key: key for key in self.rows},
                                        manifest=dict(case_id='synthetic', records=list(self.allowed)),
                                        _row=lambda key: self.rows[key],
                                        _header=lambda row: dict(restricted=row['restricted'],requires_input_attribution=row['protocol_role']=='user'), read=self.read)

    def add(self, key, request, kind, role, body, restricted=False, historical=False, call_id=None):
        self.db.execute('INSERT INTO events VALUES(?,?,1,?,?)', (key, request, kind,call_id))
        self.rows[key] = dict(id=key, request_row=request, kind=kind, protocol_role=role,
                              chars=len(body), body_sha256=hashlib.sha256(body.encode()).hexdigest(),
                              restricted=restricted,call_id=call_id)
        self.allowed[key] = dict(event_id=key, context_only=historical)
        self.bodies[key] = body
        self.db.execute('INSERT OR IGNORE INTO bodies VALUES(?,?)',(self.rows[key]['body_sha256'],zlib.compress(body.encode())))

    def read(self, event_id, start, size):
        self.reads.append(event_id)
        self.assertFalse(self.rows[event_id]['restricted'])
        end = min(start+size, len(self.bodies[event_id]))
        return dict(event_id=event_id, start=start, end=end,
                    spans=[dict(span_id='S'+str(start), start=start, end=end,
                                text=self.bodies[event_id][start:end])])

    def test_scope_includes_unmentioned_tool_result_and_explicit_submission_without_crossing_requests(self):
        before = deepcopy(self.task)
        scope = sources.build(self.evidence, self.task)
        self.assertEqual([row['event_id'] for row in scope['records']], ['r2', 'r3', 'r6', 'r7', 'r8', 'r9'])
        self.assertIn('r3', {row['event_id'] for row in scope['records']})
        self.assertEqual(scope['scope_kind'], 'captured_request_tool_context_and_explicit_submissions')
        self.assertEqual(self.task, before)
        self.assertEqual(self.reads, [])

    def test_repeated_body_occurrences_empty_unknown_and_restricted_states_are_preserved(self):
        scope = sources.build(self.evidence, self.task)
        rows = {row['event_id']: row for row in scope['records']}
        self.assertEqual(rows['r2']['body_sha256'], rows['r8']['body_sha256'])
        self.assertTrue(rows['r8']['context_only'])
        self.assertTrue(rows['r6']['restricted'])
        self.assertEqual(rows['r7']['chars'], 0)
        self.assertFalse(rows['r7']['external_source_candidate'])
        self.assertEqual({r['event_id'] for r in sources.requirements(scope)}, {'r2', 'r3', 'r5', 'r8', 'r9'})

    def test_full_pages_preserve_all_readable_text_and_refuse_unbound_continuations(self):
        body = '不同版本😀及条件\n' * 4000
        self.bodies['r3'] = body
        self.rows['r3'].update(chars=len(body), body_sha256=hashlib.sha256(body.encode()).hexdigest())
        first = sources.page(self.evidence, self.task, dict(cursor=0, expected_scope_sha256=None))
        self.assertIsNotNone(first['next_cursor'])
        with self.assertRaisesRegex(ValueError, '绑定原范围'):
            sources.page(self.evidence, self.task, dict(cursor=first['next_cursor'], expected_scope_sha256=None))
        changed = deepcopy(self.task)
        changed['goal_refs'].append(dict(event_id='r4'))
        with self.assertRaisesRegex(ValueError, '绑定原范围'):
            sources.page(self.evidence, changed, dict(cursor=first['next_cursor'], expected_scope_sha256=first['scope_sha256']))
        seen = []
        page = first
        while True:
            self.assertLessEqual(len(json.dumps(candidate_wire.encode(page), ensure_ascii=False).encode()), 22000)
            seen.extend(page['records'])
            if page['next_cursor'] is None:
                break
            page = sources.page(self.evidence, self.task,
                                dict(cursor=page['next_cursor'], expected_scope_sha256=first['scope_sha256']))
        for key in ['r2', 'r3', 'r8', 'r9']:
            reconstructed = ''.join(span['text'] for record in seen if record['event_id'] == key
                                    for span in record['spans'])
            self.assertEqual(reconstructed, self.bodies[key])
        self.assertNotIn('r6', self.reads)
        self.assertNotIn('r7', self.reads)

    def test_invalid_cursor_is_rejected_without_reading_or_scope_changes(self):
        for cursor in [True, -1, 100000]:
            with self.assertRaises(ValueError):
                sources.page(self.evidence, self.task, dict(cursor=cursor, expected_scope_sha256=None))
        self.assertEqual(self.reads, [])

    def test_reader_shortening_a_window_never_skips_undelivered_characters(self):
        original = self.evidence.read
        self.evidence.read = lambda event, start, size: original(event, start, min(size, 3))
        page = sources.page(self.evidence, self.task, dict(cursor=0, expected_scope_sha256=None))
        records = page['records']
        while page['next_cursor'] is not None:
            page = sources.page(self.evidence, self.task,
                                dict(cursor=page['next_cursor'], expected_scope_sha256=page['scope_sha256']))
            records.extend(page['records'])
        for key in ['r2', 'r3', 'r8', 'r9']:
            own = [row for row in records if row['event_id'] == key]
            self.assertEqual(own[0]['start'], 0)
            self.assertEqual(own[-1]['end'], len(self.bodies[key]))
            self.assertTrue(all(a['end'] == b['start'] for a, b in zip(own, own[1:])))
            self.assertEqual(''.join(span['text'] for row in own for span in row['spans']), self.bodies[key])

    def test_request_association_never_makes_answer_its_own_independent_source(self):
        scope = sources.build(self.evidence, self.task)
        self.assertNotIn('r5', {row['event_id'] for row in scope['records']})
        self.assertNotIn('r1', {row['event_id'] for row in scope['records']})
        self.assertIn('r9', {row['event_id'] for row in scope['records'] if row['external_source_candidate']})

    def test_overview_preserves_source_inventory_and_links_only_declared_frozen_call_context(self):
        self.rows['r2']['call_id']='call-one'
        self.db.execute('UPDATE events SET call_id=? WHERE id=?',('call-one','r2'))
        self.add('r10',10,'tool_call','assistant','原始调用参数，仅用于上下文',call_id='call-one')
        self.add('r11',20,'tool_call','assistant','另一次请求，不能猜成当前调用',call_id='call-one')
        self.db.execute('INSERT INTO events VALUES("not-frozen-call",10,1,"tool_call","call-one")')
        self.evidence.reverse.update({key:key for key in ['r10','r11']})
        before=sources.build(self.evidence,self.task)
        result=sources.overview(self.evidence,self.task,dict(cursor=0,expected_scope_sha256=None))
        entries=result['entries']
        self.assertEqual([row['source'] for row in entries if row['role']=='captured_source'],before['records'])
        calls=[row for row in entries if row['role']=='call_context']
        self.assertEqual([(r['event_id'],r['source_event_id'],r['relation']) for r in calls],
                         [('r10','r2','same_request_and_call_id')])
        self.assertEqual(sources.build(self.evidence,self.task),before)
        self.assertNotIn('r11',[row['event_id'] for row in entries])
        restricted=next(row for row in entries if row['event_id']=='r6')
        self.assertTrue(restricted['restricted']);self.assertFalse(restricted['full_text_in_overview'])
        self.assertTrue(next(row for row in entries if row['event_id']=='r8')['context_only'])
        self.assertNotIn('r6',self.reads)

    def test_overview_pages_keep_all_entries_and_only_expose_literal_edges(self):
        for index in range(10,28):
            self.add('r'+str(index),10,'tool_result','tool','头😀'*500+'不可见中段'+'尾😀'*500)
            self.evidence.reverse['r'+str(index)]='r'+str(index)
        page=sources.overview(self.evidence,self.task,dict(cursor=0,expected_scope_sha256=None))
        self.assertIsNotNone(page['next_cursor'])
        with self.assertRaisesRegex(ValueError,'绑定原范围'):
            sources.overview(self.evidence,self.task,dict(cursor=page['next_cursor'],expected_scope_sha256=None))
        entries=[];records=[]
        while True:
            self.assertLessEqual(len(json.dumps(candidate_wire.encode(page),ensure_ascii=False).encode()),22000)
            entries.extend(page['entries']);records.extend(page['records'])
            if page['next_cursor'] is None:break
            page=sources.overview(self.evidence,self.task,dict(cursor=page['next_cursor'],expected_scope_sha256=page['scope_sha256']))
        self.assertEqual(len(entries),len(sources.build(self.evidence,self.task)['records']))
        for entry in entries:
            for record in [r for r in records if r['event_id']==entry['event_id']]:
                self.assertEqual(''.join(s['text'] for s in record['spans']),self.bodies[entry['event_id']][record['start']:record['end']])
        self.assertFalse(any(row['full_text_in_overview'] for row in entries if int(row['event_id'][1:])>=10))
        self.assertFalse(any('不可见中段' in span['text'] for row in records for span in row['spans']))

    def test_tool_receipts_and_direct_tool_deliveries_both_keep_full_text_without_header_blacklists(self):
        for body in ['Call ID: c1\nType: tool_result\n\n无法读取二进制内容',
                     'Call ID: c1\nType: tool_result\n\n已生成内容：甲方、乙方和条款']:
            key='r10' if '无法' in body else 'r11'
            self.add(key,10,'tool_result','tool',body)
            self.evidence.reverse[key]=key
            self.evidence.manifest['records'].append(key)
            task=deepcopy(self.task);task['outcome_refs']=[dict(event_id=key)]
            scope=sources.build(self.evidence,task)
            artifact=scope['artifacts'][0]
            self.assertTrue(artifact['artifact_candidate'])
            self.assertEqual(artifact['chars'],len(body))
            self.assertIn(dict(event_id=key,start=0,end=len(body)),sources.requirements(scope))
            page=sources.page(self.evidence,task,dict(cursor=0,expected_scope_sha256=None))
            reconstructed=''.join(span['text'] for row in page['records'] if row['event_id']==key for span in row['spans'])
            self.assertEqual(reconstructed,body)
