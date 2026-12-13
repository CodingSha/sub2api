"""独立SSE还原与篡改/中断反例；夹具不代替真实模型证据。"""
import hashlib
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from .candidate_http_body import VERSION, sse_data, verify


class HttpBodyProofTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        # 畸形内层参数原样保留，不影响外层SSE本身仍是合法JSON。
        self.events = [dict(id='response1', choices=[dict(index=0, delta=dict(role='assistant'))]),
                       dict(choices=[dict(index=0, delta=dict(tool_calls=[dict(index=0, id='c1',
                            function=dict(name='save', arguments='{"text":"中文\u2028😀" broken}'))]))]),
                       dict(choices=[dict(index=0, delta={}, finish_reason='tool_calls')])]
        self.body = self.root/'http-body-1.bin'
        self.note = self.root/'http-body-1.json'
        self.trace = self.root/'provider-tool-deltas-1.ndjson'
        self.trace_note = self.root/'provider-tool-deltas-1.json'
        self.body.write_bytes(('\ufeff: keepalive\r\n\r\n' + ''.join(
            'data: '+json.dumps(row, ensure_ascii=False)+'\r\n\r\n' for row in self.events)
            + 'data: [DONE]\r\n\r\n').encode())
        records = [dict(event_number=2, response_id='response1', choices=[dict(position=0, index=0,
                        tool_calls=self.events[1]['choices'][0]['delta']['tool_calls'])]),
                   dict(event_number=3, response_id='response1', choices=[dict(position=0, index=0, finish_reason='tool_calls')])]
        self.trace.write_text(''.join(json.dumps(row, ensure_ascii=False)+'\n' for row in records))
        self.write_note(self.note, dict(version=VERSION, request_number=1, file=self.body.name,
                        bytes=self.body.stat().st_size, chunks=7, sha256=self.sha(self.body), status=200,
                        closure='consumer_cancelled', captured_before_sse_decode=True,
                        http_decoded_body_bytes=True, network_bytes_captured=False))
        self.write_note(self.trace_note, dict(sha256=self.sha(self.trace), bytes=self.trace.stat().st_size, provider_events_seen=3))

    @staticmethod
    def sha(path): return hashlib.sha256(path.read_bytes()).hexdigest()

    @staticmethod
    def write_note(path, value): path.write_text(json.dumps(value))

    def rehash(self, note, data):
        value = json.loads(note.read_text()); value.update(sha256=self.sha(data), bytes=data.stat().st_size)
        self.write_note(note, value)

    def test_original_unicode_and_malformed_arguments_preserved(self):
        before = self.body.read_bytes()
        self.assertEqual(len(verify(self.root, 1)), 4)
        self.assertEqual(self.body.read_bytes(), before)
        self.assertIn(b'broken}', before)

    def test_rehashed_parameter_change_cannot_match_original_provider_trace(self):
        self.body.write_bytes(self.body.read_bytes().replace(b'broken}', b'fixed}'))
        self.rehash(self.note, self.body)
        with self.assertRaisesRegex(ValueError, '不一致'): verify(self.root, 1)

    def test_missing_event_rejected_even_with_new_hash(self):
        lines = self.trace.read_text().splitlines(); self.trace.write_text(lines[-1]+'\n')
        self.rehash(self.trace_note, self.trace)
        with self.assertRaisesRegex(ValueError, '不一致'): verify(self.root, 1)

    def test_cancelled_without_done_rejected_but_actual_eof_remains_distinct(self):
        self.body.write_bytes(self.body.read_bytes().replace(b'data: [DONE]\r\n\r\n', b''))
        self.rehash(self.note, self.body)
        with self.assertRaisesRegex(ValueError, 'DONE或EOF'): verify(self.root, 1)
        value = json.loads(self.note.read_text()); value['closure'] = 'eof'; self.write_note(self.note, value)
        verify(self.root, 1)
        value['closure'] = 'read_error'; self.write_note(self.note, value)
        with self.assertRaisesRegex(ValueError, '接收边界'): verify(self.root, 1)

    def test_byte_tamper_or_false_network_claim_rejected(self):
        self.body.write_bytes(self.body.read_bytes()+b' ')
        with self.assertRaisesRegex(ValueError, '摘要'): verify(self.root, 1)
        self.rehash(self.note, self.body)
        value = json.loads(self.note.read_text()); value['network_bytes_captured'] = True; self.write_note(self.note, value)
        with self.assertRaisesRegex(ValueError, '接收边界'): verify(self.root, 1)

    def test_sse_comments_multiline_and_unterminated_event(self):
        data = ': comment\ndata: {"v":\ndata: "原文\u2028"}\n\ndata: unfinished'
        self.assertEqual(list(sse_data(io.StringIO(data))), ['{"v":\n"原文\u2028"}'])
