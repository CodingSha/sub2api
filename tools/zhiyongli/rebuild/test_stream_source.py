"""流式读取在切块、中文和直接协议对象上的回归。"""
import base64
import io
import json
from pathlib import Path
import tempfile
import unittest
import zlib
import sqlite3

from .stream_source import BodySink,build_index,entries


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
