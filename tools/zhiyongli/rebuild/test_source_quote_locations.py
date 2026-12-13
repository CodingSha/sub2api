"""真实坐标语义的正反例：定位不选择版本、不丢重复、不授模型阅读资格。"""
from copy import deepcopy
import hashlib
import unittest

from .source_quote_locations import locate


def source(parts):
    spans = []
    cursor = 0
    for index, text in enumerate(parts):
        spans.append(dict(span_id='s' + str(index + 1), start=cursor,
                          end=cursor + len(text), text=text))
        cursor += len(text)
    return dict(event_id='r1', body_sha256=hashlib.sha256(''.join(parts).encode()).hexdigest(),
                spans=spans)


class QuoteLocationTests(unittest.TestCase):
    def test_unicode_boundary_and_cross_span_quote_keep_exact_coordinates(self):
        rows = [source(['😀甲乙', '丙丁'])]
        refs = [dict(event_id='r1', quote='乙丙'), dict(event_id='r1', quote='丙丁')]
        original = deepcopy((rows, refs))
        result = locate(rows, refs)
        self.assertEqual(result[0]['matches'], [dict(start=2, end=4, span_ids=['s1', 's2'])])
        self.assertEqual(result[1]['matches'], [dict(start=3, end=5, span_ids=['s2'])])
        self.assertEqual((rows, refs), original)
        self.assertFalse(result[0]['semantic_support_verified'])
        self.assertFalse(result[0]['model_exposure_verified'])

    def test_all_overlapping_occurrences_remain_without_choosing_a_scope(self):
        result = locate([source(['aaaa'])], [dict(event_id='r1', quote='aa')])[0]
        self.assertEqual([m['start'] for m in result['matches']], [0, 1, 2])
        self.assertFalse(result['unique_location'])
        self.assertNotIn('scope_status', result)

    def test_same_quote_in_multiple_records_keeps_requested_record_and_input_order(self):
        first = source(['相同原句'])
        second = dict(source(['相同原句']), event_id='r2')
        result = locate([first, second], [dict(event_id='r2', quote='原句'),
                                        dict(event_id='r1', quote='原句')])
        self.assertEqual([row['event_id'] for row in result], ['r2', 'r1'])

    def test_hash_gap_duplicate_and_partial_body_are_rejected(self):
        for change in (lambda s: s.update(body_sha256='0' * 64),
                       lambda s: s['spans'][1].update(start=3),
                       lambda s: s['spans'][1].update(span_id='s1'),
                       lambda s: s['spans'][1].update(span_id=[]),
                       lambda s: s['spans'].pop()):
            row = source(['甲乙', '丙丁'])
            change(row)
            with self.assertRaises(ValueError):
                locate([row], [dict(event_id='r1', quote='甲')])

    def test_unknown_record_empty_or_nonliteral_quote_and_duplicate_source_are_rejected(self):
        row = source(['只陈述原始事实'])
        for ref in (dict(event_id='other', quote='原始'), dict(event_id=[], quote='原始'),
                    dict(event_id='r1', quote=' '),
                    dict(event_id='r1', quote='额外扩大事实'), dict(event_id='r1', quote='原始', scope='自造范围')):
            with self.assertRaises(ValueError):
                locate([row], [ref])
        with self.assertRaises(ValueError):
            locate([row, row], [dict(event_id='r1', quote='原始')])
        with self.assertRaises(ValueError):
            locate([dict(row, event_id=[])], [])

    def test_no_references_does_not_invent_a_reading_or_a_result(self):
        self.assertEqual(locate([source(['原文'])], []), [])
