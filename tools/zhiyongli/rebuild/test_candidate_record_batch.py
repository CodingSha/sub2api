"""合并读取保留原文、分页和真实交付边界，不生成事实或评分。"""
import json
import unittest
from unittest.mock import patch

from . import candidate_agent, candidate_protocol as protocol, candidate_wire
from . import test_candidate_context_flow as fixtures
from .inventory import save


class RecordBatchTests(unittest.TestCase):
    def setUp(self):
        self.f = fixtures.ContextFlowTests()
        self.f.response_text = '这是合成原文窗口，只验证交付，不评价员工。\n'*300
        self.f.setUp(); self.addCleanup(self.f.doCleanups)
        self.case = self.f.case; self.version = 'zhiyongli-evidence-candidate-20261210.107'
        marker = protocol.load(self.case/protocol.MARKER)
        save(self.case/protocol.MARKER, dict(marker, version=self.version))
        save(self.case/'execution-policy.json', dict(require_model_exposure=True))

    def read(self, windows, cursor=0):
        with patch.object(protocol, 'VERSION', self.version):
            return candidate_agent.dispatch(self.case, 'records', dict(windows=windows, cursor=cursor))

    def test_batch_has_identical_text_and_cannot_be_cited_before_actual_delivery(self):
        windows = [dict(event_id=alias, start=0, max_chars=1000) for alias in ['r1', 'r2', 'r3']]
        result = self.read(windows); decoded = candidate_wire.decode(result)
        self.assertEqual(decoded['records'], [self.f.e.read(**row) for row in windows])
        ref = dict(event_id='r2', span_id=decoded['records'][1]['spans'][0]['span_id'])
        with self.assertRaises(ValueError): self.f.e.cite(ref)
        self.f.expose(result); self.assertEqual(self.f.e.cite(ref)['record_alias'], 'r2')
        self.assertFalse((self.case/'task-agent-staged.json').exists())
        self.assertFalse((self.case/'report.json').exists())

    def test_actual_byte_pagination_keeps_every_requested_window_and_order(self):
        windows = [dict(event_id='r'+str(n % 4+1), start=0, max_chars=4000) for n in range(40)]
        cursor = 0; records = []; indices = []; pages = 0
        while cursor is not None:
            encoded = self.read(windows, cursor)
            self.assertLessEqual(len(json.dumps(encoded, ensure_ascii=False).encode()), 22000)
            result = candidate_wire.decode(encoded)
            records.extend(result['records']); indices.extend(row['index'] for row in result['windows'])
            self.assertTrue(result['records']); cursor = result['next_cursor']; pages += 1
        self.assertGreater(pages, 1)
        self.assertEqual(indices, list(range(40)))
        self.assertEqual(records, [self.f.e.read(**row) for row in windows])

    def test_bad_last_window_rejects_entire_batch_without_a_receipt(self):
        before = set((self.case/'reads').glob('*.json'))
        for bad in [dict(event_id='outside', start=0, max_chars=100),
                    dict(event_id='r2', start=100000, max_chars=100),
                    dict(event_id='r2', start=True, max_chars=100)]:
            with self.assertRaises(ValueError):
                self.read([dict(event_id='r1', start=0, max_chars=100), bad])
        self.assertEqual(before, set((self.case/'reads').glob('*.json')))

    def test_old_frozen_candidate_rejects_new_reader(self):
        self.version = 'zhiyongli-evidence-candidate-20261210.106'
        marker = protocol.load(self.case/protocol.MARKER)
        save(self.case/protocol.MARKER, dict(marker, version=self.version))
        with self.assertRaisesRegex(ValueError, '旧冻结'):
            self.read([dict(event_id='r1', start=0, max_chars=100)])
