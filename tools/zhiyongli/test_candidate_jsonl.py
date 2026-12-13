"""事件解析修复保留全部原字段、摘要及拒绝边界，不改变语义和原件。"""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from .candidate_jsonl import events


class CandidateJSONLTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/'events.ndjson'

    def test_unicode_source_characters_remain_in_the_original_event(self):
        rows=[dict(type='tool_execution_end',toolCallId='call1',isError=False,
                   detail='原文\u0085NEL\u2028LS\u2029PS\r\n以及😀'),
              dict(type='tool_execution_end',toolCallId='call2',isError=True)]
        raw=''.join(json.dumps(row,ensure_ascii=False)+'\n' for row in rows).encode()
        self.path.write_bytes(raw);files={}
        self.assertEqual(list(events(self.path,files)),rows)
        self.assertEqual(self.path.read_bytes(),raw)
        self.assertEqual(files[str(self.path)],hashlib.sha256(raw).hexdigest())
        self.assertTrue(any(key.endswith('candidate_jsonl.py') for key in files))
        with self.assertRaises(json.JSONDecodeError):
            [json.loads(line) for line in raw.decode().splitlines()]

    def test_crlf_and_complete_last_record_without_newline_keep_all_events(self):
        self.path.write_bytes(b'{"type":"first"}\r\n{"type":"last"}')
        self.assertEqual(list(events(self.path)),[dict(type='first'),dict(type='last')])
        self.path.write_bytes(b'');self.assertEqual(list(events(self.path)),[])

    def test_corrupt_tail_blank_line_or_unicode_as_record_separator_is_rejected(self):
        for raw in (b'{"type":"first"}\n{"type":',b'{}\n\n{}\n',
                    '{}\u0085{}\n'.encode(),b'[]\n',b'{"x":"\xff"}\n'):
            with self.subTest(raw=raw),self.assertRaises(ValueError):
                self.path.write_bytes(raw);list(events(self.path))

    def test_existing_fingerprint_cannot_be_overwritten_to_hide_event_changes(self):
        self.path.write_text('{}\n');files={str(self.path):'0'*64}
        with self.assertRaisesRegex(ValueError,'发生变化'):list(events(self.path,files))
