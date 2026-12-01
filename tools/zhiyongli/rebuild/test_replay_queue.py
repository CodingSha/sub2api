import json
import tempfile
import unittest
from pathlib import Path

from .replay_queue import build


class ReplayQueueTests(unittest.TestCase):
    def test_grouping_keeps_scores_unstarted_and_prioritizes_long_tail(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            partitions = {"sha256": "p", "scope_kind": "study_batch", "limits": {}, "partitions": [
                {"user_id": "1", "week_start": "2026-11-02", "session_id": "s", "requests": [{"request_row": 1}], "candidate_inputs": 1, "candidate_chars": 20_000_000, "oversized_input": True},
                {"user_id": "1", "week_start": "2026-11-02", "session_id": "s", "requests": [{"request_row": 2}], "candidate_inputs": 1, "candidate_chars": 2, "oversized_input": False},
                {"user_id": "2", "week_start": "2026-11-02", "session_id": None, "requests": [{"request_row": 3}], "candidate_inputs": 1, "candidate_chars": 2, "oversized_input": False},
            ]}
            preflight = {"weekly_rows_by_user": {"1": 1, "2": 1}}
            p1, p2 = root / "partitions.json", root / "preflight.json"
            p1.write_text(json.dumps(partitions)); p2.write_text(json.dumps(preflight))
            value = build(p1, p2)
            self.assertEqual(value["summary"]["queue_count"], 2)
            self.assertEqual(value["queue"][0]["priority"], "long_tail")
            self.assertEqual(value["queue"][0]["partition_count"], 2)
            self.assertEqual(value["summary"]["weekly_scores_generated"], 0)


if __name__ == "__main__":
    unittest.main()
