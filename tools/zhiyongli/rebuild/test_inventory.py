"""数据盘点边界回归；合成样本不作为真实评分参考。"""
from collections import Counter
import json
from pathlib import Path
import tempfile
import unittest

from .inventory import content_shape, inspect_file, inspect_record, timestamp


class InventoryTests(unittest.TestCase):
    def test_naive_time_is_not_reinterpreted(self):
        self.assertIsNone(timestamp('2026-11-01T12:00:00'))
        self.assertEqual(timestamp('2026-11-01T04:00:00Z').utcoffset().total_seconds(), 0)

    def test_source_fraction_precision_is_not_mistaken_for_missing_time(self):
        for fraction in ('1', '12', '123', '1234', '12345', '123456', '123456789'):
            value = timestamp('2026-11-02T16:26:28.' + fraction + '+08:00')
            self.assertIsNotNone(value)
            self.assertEqual(value.microsecond, int(fraction[:6].ljust(6, '0')))
        self.assertEqual(timestamp('2026-11-01 04:00:00.12345+08').utcoffset().total_seconds(), 28800)

    def test_missing_is_distinct_from_empty_and_protocol(self):
        self.assertEqual(content_shape(None), 'missing')
        self.assertEqual(content_shape(''), 'empty')
        self.assertEqual(content_shape('{"audit_events":[]}'), 'json:audit_events')
        self.assertEqual(content_shape('普通文本'), 'text')

    def test_index_fallback_and_truncation_remain_visible(self):
        counts = Counter()
        inspect_record(dict(request={'content': None}, responses=[], response_match='index_fallback',
                            request_truncated=True), counts, None, None)
        self.assertEqual(counts['request_shape:missing'], 1)
        self.assertEqual(counts['response_match:index_fallback'], 1)
        self.assertEqual(counts['request_truncated'], 1)
        self.assertEqual(counts['no_response'], 1)

    def test_source_time_end_is_exclusive(self):
        counts = Counter()
        inspect_record(dict(request_at='2026-11-26T00:00:00+08:00'), counts,
                       timestamp('2026-11-01T00:00:00+08:00'), timestamp('2026-11-26T00:00:00+08:00'))
        self.assertEqual(counts['request_time_outside_manifest'], 1)

    def test_stream_inventory_does_not_hide_bad_rows(self):
        with tempfile.TemporaryDirectory() as folder:
            account = Path(folder)/'synthetic'
            account.mkdir()
            (account/'summary.json').write_text(json.dumps(dict(records=3)))
            row = dict(account='synthetic', user_id='fixture', session_id='session', request_id='same',
                       request={'content':'内容'}, responses=[])
            raw = (json.dumps(row)+'\n')*2+'{broken\n'
            (account/'requests.jsonl').write_text(raw)
            result = inspect_file(account/'requests.jsonl')
            self.assertFalse(result['declared_count_matches'])
            self.assertEqual(result['counters']['invalid_json'], 1)
            self.assertEqual(result['counters']['duplicate_request_identity'], 1)
            self.assertEqual(result['physical_lines'], 3)


if __name__ == '__main__':
    unittest.main()
