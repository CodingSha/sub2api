"""原始导出边界回归：直接协议对象、真实重复输入和不匹配回复不能消失。"""
import base64
import json
from pathlib import Path
import tempfile
import unittest

from .source import Capture,build_index,captures,entries,parse_capture,requests


def fixture(request, response, count=1):
    return Capture('fixture.tsv',0,1,'fixture',dict(user_id='fixture',id='1',request_id='outer',
        session_id='session',request_count=str(count),created_at='2026-11-02T08:00:00+08:00',
        request_truncated=False,response_truncated=False),request,response)


class SourceTests(unittest.TestCase):
    def test_direct_audit_events_are_preserved(self):
        text=json.dumps({'audit_events':[{'kind':'user','text':'合成本人输入'}]})
        row=list(requests(fixture(text,'回复')))[0]
        self.assertEqual(row['request_content'],text)
        self.assertEqual(row['response_match'],'single_http_capture')

    def test_scalar_input_remains_text(self):
        self.assertEqual(entries('1'),([{'content':'1'}],False))
        self.assertEqual(entries('null'),([{'content':'null'}],False))

    def test_aggregate_replies_are_not_assigned_by_position(self):
        qs=[dict(request_id='q1',created_at='2026-11-02T08:00:00+08:00',content='相同输入'),
            dict(request_id='q2',created_at='2026-11-02T08:01:00+08:00',content='相同输入')]
        rs=[dict(request_id='q2',created_at='2026-11-02T08:01:01+08:00',content='q2回复')]
        rows=list(requests(fixture(json.dumps(qs),json.dumps(rs),2)))
        self.assertEqual(len(rows),2)
        self.assertEqual(rows[0]['responses'],[])
        self.assertEqual(rows[1]['response_indices'],[0])
        self.assertEqual(rows[0]['request_content'],rows[1]['request_content'])

    def test_original_column_contract_rejects_missing_flags(self):
        with self.assertRaisesRegex(ValueError,'列数'):
            parse_capture(b'1\tbroken\n','fixture',0)

    def test_index_round_trip_keeps_original_offset_and_body(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            source=root/'source'
            source.mkdir()
            body='{"audit_events":[{"kind":"user","text":"合成测试输入"}]}'
            fields=['1','00000000-0000-0000-0000-000000000001','session','1','scope',
                    'fixture','fixture@example.invalid','1','fixture','1','fixture','openai',
                    '/responses','POST','fixture-model','200',
                    base64.b64encode(body.encode()).decode(),base64.b64encode('回复'.encode()).decode(),
                    'f','f','1','127.0.0.1','fixture','2026-11-02 08:00:00.12345+08']
            raw=('\t'.join(fields)+'\n').encode()
            custom=raw.replace(b'00000000-0000-0000-0000-000000000001',b'custom-request-fixture')
            (source/'user_fixture.tsv').write_bytes(raw+custom)
            captured=list(captures(source/'user_fixture.tsv'))
            self.assertEqual(len(captured),2)
            self.assertEqual(captured[0].request_body,body)
            self.assertEqual(captured[0].length,len(raw))
            self.assertEqual(captured[1].offset,len(raw))
            self.assertEqual(captured[1].metadata['request_id'],'custom-request-fixture')
            output=root/'inventory.json'
            build_index(source,root/'index.sqlite',output)
            result=json.loads(output.read_text())
            self.assertTrue(result['complete'])
            self.assertEqual(result['counters']['request_shape:json:audit_events'],2)


if __name__=='__main__':
    unittest.main()
