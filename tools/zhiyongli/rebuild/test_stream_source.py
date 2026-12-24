"""流式读取在切块、中文和直接协议对象上的回归。"""
import base64
import io
import json
from pathlib import Path
import tempfile
import unittest
import zlib
import sqlite3

from .stream_source import BodySink,build_index,entries,recover_legacy_rollup


class StreamSourceTests(unittest.TestCase):
    def record(self, number, text='合成', flag='f'):
        fields=[str(number),'custom-'+str(number),'session','1','scope','fixture','fixture@example.invalid',
                '1','fixture','1','fixture','openai','/responses','POST','fixture-model','200',
                base64.b64encode(text.encode()).decode(),base64.b64encode('响应'.encode()).decode(),
                flag,'f','1','127.0.0.1','fixture','2026-11-02 08:00:00.12345+08']
        return ('\t'.join(fields)+'\n').encode()

    def test_base64_arbitrary_chunks_keep_exact_unicode(self):
        text='合成输入🙂\n第二行'
        encoded=base64.b64encode(text.encode())
        for width in (1,3,4,7,76):
            with io.BytesIO() as output:
                sink=BodySink(output)
                for start in range(0,len(encoded),width):sink.write(encoded[start:start+width])
                sink.finish()
                self.assertEqual(output.read().decode(),text)

    def test_direct_audit_object_and_scalar_are_not_lost(self):
        for text in ('{"audit_events":[{"kind":"user","text":"合成"}]}','1','null','纯文本',
                     '[IMPORTANT: 这是一条合成文本]'):
            self.assertEqual(list(entries(io.BytesIO(text.encode()))),[({'content':text},False)])

    def test_rollup_stream_keeps_all_repeated_occurrences(self):
        rows=[dict(request_id='a',created_at='2026-11-01T00:00:00+08:00',content='重复'),
              dict(request_id='b',created_at='2026-11-01T00:00:01+08:00',content='重复')]
        self.assertEqual(list(entries(io.BytesIO(json.dumps(rows).encode()))),[(r,True) for r in rows])

    def test_legacy_rollup_does_not_accept_arbitrary_shapes_or_raw_text(self):
        normal=dict(request_id='a',created_at='2026-11-02T08:00:00+08:00',content='已知')
        wrapper={'legacy_content':'历史'}
        payload=json.dumps([wrapper])
        self.assertEqual(list(entries(io.BytesIO(payload.encode()))),[({'content':payload},False)])
        for wrong in ({'legacy_content':42},{'legacy_content':'历史','created_at':'虚构'},[]):
            with self.assertRaisesRegex(ValueError,'混入未知结构'):
                list(entries(io.BytesIO(json.dumps([normal,wrong]).encode()),legacy_rollup=True))

    def test_legacy_single_audit_turn_requires_its_own_identity_and_timezone(self):
        entry=dict(request_id='original',created_at='2026-12-16T18:42:41.503967687+08:00',content='原文\x00不删除')
        wrapper=lambda value:dict(legacy_content=json.dumps(value,ensure_ascii=False))
        self.assertEqual(recover_legacy_rollup(wrapper([entry])),entry)
        for value in (entry,[],[entry,entry],[dict(entry,created_at='2026-12-16T18:42:41')],
                      [dict(entry,request_id='')],[dict(entry,created_at='不明')],
                      [dict(entry,content={})],[dict(entry,legacy_content='嵌套')]):
            self.assertIsNone(recover_legacy_rollup(wrapper(value)))
        self.assertIsNone(recover_legacy_rollup(dict(legacy_content='普通原文')))

    def test_legacy_wrapper_requires_session_aggregation_metadata(self):
        normal=dict(request_id='a',created_at='2026-12-16T10:00:00+08:00',content='已知')
        wrapper=dict(legacy_content='无法确认时间的历史原文')
        for count,session in ((b'1',b'session'),(b'2',b'\\N')):
            with self.subTest(count=count,session=session),tempfile.TemporaryDirectory() as folder:
                root=Path(folder);original=root/'original';original.mkdir()
                fields=self.record(1).rstrip(b'\n').split(b'\t')
                fields[2]=session;fields[3]=count;fields[4]=b'\\N'
                fields[16]=base64.b64encode(json.dumps([normal,wrapper]).encode())
                (original/'fixture.tsv').write_bytes(b'\t'.join(fields)+b'\n')
                with self.assertRaisesRegex(ValueError,'混入未知结构'):
                    build_index(original,root/'source.sqlite',root/'result.json')

    def test_recovered_nul_turn_preserves_original_but_remains_outside_worktime(self):
        from .evidence import freeze_period
        from .timeline import build,source_text
        from .worktime import contract
        before=dict(request_id='in-scope',created_at='2026-12-16T10:00:00+08:00',content='工作时段请求')
        after=dict(request_id='original',created_at='2026-12-16T18:42:41.503967687+08:00',content='原始\x00内容')
        request_wrapper=dict(legacy_content=json.dumps([after],ensure_ascii=False))
        response_wrapper=dict(legacy_content=json.dumps([dict(after,content='原响应\x00保留')],ensure_ascii=False))
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);original=root/'original';original.mkdir()
            fields=self.record(1).rstrip(b'\n').split(b'\t')
            # 复现正式source_snapshot.AUDIT_COLUMNS未包含session_scope的导出。
            fields[3]=b'2';fields[4]=b'\\N'
            fields[16]=base64.b64encode(json.dumps([before,request_wrapper],ensure_ascii=False).encode())
            fields[17]=base64.b64encode(json.dumps([dict(before,content='工作时段响应'),response_wrapper],ensure_ascii=False).encode())
            raw=b'\t'.join(fields)+b'\n';path=original/'fixture.tsv';path.write_bytes(raw)
            source=root/'source.sqlite';timeline=root/'timeline.sqlite';output=root/'result.json'
            build_index(original,source,output)
            counts=json.loads(output.read_text())['counters']
            self.assertEqual((counts['requests'],counts['response_entries']),(2,2))
            self.assertEqual((counts['recovered_legacy_rollup:request'],counts['recovered_legacy_rollup:response']),(1,1))
            self.assertFalse(any(k.startswith('unknown_legacy_rollup:') for k in counts))
            with sqlite3.connect(source) as db:
                self.assertEqual(db.execute('SELECT request_id,at,request_index,response_indices FROM requests ORDER BY id').fetchall(),
                    [('in-scope',before['created_at'],0,'[0]'),('original',after['created_at'],1,'[1]')])
                for side,sha in db.execute('SELECT side,content_sha256 FROM recovered_legacy_rollup'):
                    expected=request_wrapper if side=='request' else response_wrapper
                    self.assertEqual(source_text(db,sha),expected['legacy_content'])
                sha=db.execute("SELECT content_sha256 FROM requests WHERE request_id='original'").fetchone()[0]
                self.assertEqual(source_text(db,sha),after['content'])
            build_index(original,source,output,resume=True)
            self.assertEqual(json.loads(output.read_text())['counters'],counts)
            build(source,timeline,output)
            manifest=freeze_period(timeline,source,root/'scope','fixture','2026-12-14T00:00:00+08:00',
                '2026-12-21T00:00:00+08:00',[179],worktime_scope=contract('2026-12-14','2026-12-21'))
            self.assertNotIn('unknown_legacy_rollup',manifest)
            self.assertTrue(manifest['records'])
            with sqlite3.connect(timeline) as db:
                selected={db.execute('SELECT request_id FROM events WHERE id=?',(r['event_id'],)).fetchone()[0]
                          for r in manifest['records']}
            self.assertEqual(selected,{'in-scope'})
            self.assertEqual(path.read_bytes(),raw)

    def test_legacy_rollup_keeps_original_and_blocks_period_without_model(self):
        import hashlib
        from unittest.mock import Mock,patch
        from .evidence import Evidence,freeze_period
        from .production_runner import Incomplete
        from .production_worker import evaluate
        from .timeline import build,source_text
        time='2026-11-02T08:00:00+08:00'
        text='原历史正文不补写时间🙂'
        wrapper={'legacy_content':text}
        rows=[dict(request_id='a',created_at=time,content='请求 A'),wrapper,
              dict(request_id='b',created_at=time,content='请求 B')]
        responses=[wrapper,dict(request_id='a',created_at=time,content='与 A 对应'),
                   dict(request_id='b',created_at=time,content='与 B 对应')]
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);original=root/'original';original.mkdir()
            path=original/'fixture.tsv'
            fields=self.record(1).rstrip(b'\n').split(b'\t')
            fields[3]=b'3';fields[4]=b'\\N'
            for pos,values in [(16,rows),(17,responses)]:
                fields[pos]=base64.b64encode(json.dumps(values,ensure_ascii=False).encode())
            raw=b'\t'.join(fields)+b'\n'
            path.write_bytes(raw)
            source=root/'source.sqlite';timeline=root/'timeline.sqlite';output=root/'result.json'
            build_index(original,source,output)
            counts=json.loads(output.read_text())['counters']
            self.assertEqual((counts['requests'],counts['response_entries']), (2,2))
            self.assertEqual((counts['unknown_legacy_rollup:request'],counts['unknown_legacy_rollup:response']), (1,1))
            self.assertNotIn('aggregate_count_mismatch',counts)
            with sqlite3.connect(source) as db:
                preserved=db.execute('SELECT side,entry_index,content_sha256 FROM unknown_legacy_rollup ORDER BY side').fetchall()
                self.assertEqual([row[:2] for row in preserved],[('request',1),('response',0)])
                for _,_,sha in preserved:self.assertEqual(source_text(db,sha),text)
                self.assertEqual(db.execute('SELECT request_id,request_index,response_indices FROM requests ORDER BY id').fetchall(),
                                 [('a',0,'[1]'),('b',2,'[2]')])
                self.assertEqual(db.execute('SELECT sha256 FROM captures').fetchone()[0],hashlib.sha256(raw).hexdigest())
            build_index(original,source,output,resume=True)
            self.assertEqual(json.loads(output.read_text())['counters'],counts)
            self.assertEqual(path.read_bytes(),raw)
            build(source,timeline,output)
            start='2026-11-02T00:00:00+08:00';end='2026-11-09T00:00:00+08:00'
            manifest=freeze_period(timeline,source,root/'scope','fixture',start,end,[179])
            self.assertIs(manifest['source_complete'],False)
            self.assertEqual(manifest['unknown_legacy_rollup']['count'],2)
            evidence=Evidence(root/'scope')
            try:
                self.assertEqual(len(evidence.allowed),4)
                for alias in evidence.aliases:
                    self.assertNotIn(text,json.dumps(evidence.read(alias,0,100),ensure_ascii=False))
            finally:
                evidence.close()
            empty=freeze_period(timeline,source,root/'later','fixture',end,'2026-11-16T00:00:00+08:00',[179])
            self.assertEqual(empty['records'],[])
            self.assertIs(empty['source_complete'],False)
            excluded=freeze_period(timeline,source,root/'excluded','fixture',start,end,[1])
            self.assertNotIn('unknown_legacy_rollup',excluded)
            self.assertEqual(excluded['records'],[])
            (root/'manifest.json').write_text(json.dumps(manifest))
            runner=Mock()
            job=dict(user_id='fixture',user_email='fixture@example.invalid',period_start='2026-11-02',period_end='2026-11-09')
            with patch('tools.zhiyongli.rebuild.production_worker.prepare_source',return_value=(source,timeline)):
                with self.assertRaisesRegex(Incomplete,'暂不调用模型或发布'):
                    evaluate(root,job,root,runner,[179])
            runner.evaluate.assert_not_called()

    def test_stream_index_contains_original_text_and_capture_pair(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            original=root/'original';original.mkdir()
            text='{"audit_events":[{"kind":"user","text":"合成原文"}]}'
            fields=['1','custom-fixture-request','session','1','scope','fixture','fixture@example.invalid',
                '1','fixture','1','fixture','openai','/responses','POST','fixture-model','200',
                base64.b64encode(text.encode()).decode(),base64.b64encode('响应'.encode()).decode(),
                'f','f','1','127.0.0.1','fixture','2026-11-02 08:00:00.12345+08']
            (original/'fixture.tsv').write_text('\t'.join(fields)+'\n')
            build_index(original,root/'index.sqlite',root/'result.json')
            with sqlite3.connect(root/'index.sqlite') as db:
                row=db.execute('SELECT response_match,compressed FROM requests JOIN texts ON requests.content_sha256=texts.sha256').fetchone()
                self.assertEqual(row[0],'single_http_capture')
                self.assertEqual(zlib.decompress(row[1]).decode(),text)

    def test_resume_accepts_append_but_rejects_changed_committed_bytes(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);original=root/'original';original.mkdir()
            path=original/'fixture.tsv';path.write_bytes(self.record(1))
            database=root/'index.sqlite';output=root/'result.json'
            build_index(original,database,output)
            with path.open('ab') as stream:stream.write(self.record(2,'新增'))
            build_index(original,database,output,resume=True)
            self.assertEqual(json.loads(output.read_text())['counters']['requests'],2)
            self.assertEqual(json.loads(output.read_text())['files'][0]['reused_captures'],1)
            build_index(original,database,output,resume=True)
            self.assertEqual(json.loads(output.read_text())['files'][0]['counts'],{})
            path.write_bytes(path.read_bytes().replace(b'fixture-model',b'changed-model',1))
            with self.assertRaisesRegex(ValueError,'发生修订'):
                build_index(original,database,output,resume=True)

    def test_failure_rolls_back_partial_capture_then_resumes_from_commit(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);original=root/'original';original.mkdir()
            path=original/'fixture.tsv'
            prefix=b''.join(self.record(i) for i in range(1,251))
            path.write_bytes(prefix+self.record(251,flag='unknown'))
            database=root/'index.sqlite';output=root/'result.json'
            with self.assertRaisesRegex(ValueError,'截断标记'):
                build_index(original,database,output)
            with sqlite3.connect(database) as db:
                self.assertEqual(db.execute('SELECT count(*) FROM captures').fetchone()[0],250)
            path.write_bytes(prefix+self.record(251))
            build_index(original,database,output,resume=True)
            self.assertEqual(json.loads(output.read_text())['counters']['requests'],251)
            with sqlite3.connect(database) as db:
                self.assertEqual(db.execute('SELECT count(DISTINCT request_id) FROM requests').fetchone()[0],251)


if __name__=='__main__':unittest.main()
