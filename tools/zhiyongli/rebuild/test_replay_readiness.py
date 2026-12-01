import json
import tempfile
import unittest
from pathlib import Path

from .replay_readiness import build


class ReplayReadinessTests(unittest.TestCase):
    def test_source_gate_does_not_create_scores(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            presence = {"users": [
                {"user_id": "1", "observed_source_weeks": 3, "complete_november_source_weeks": 3,
                 "weeks": [{"week_start": "2026-11-02", "requests": 4}, {"week_start": "2026-11-09", "requests": 5}, {"week_start": "2026-11-16", "requests": 6}]},
                {"user_id": "2", "observed_source_weeks": 2, "complete_november_source_weeks": 2,
                 "weeks": [{"week_start": "2026-11-02", "requests": 4}, {"week_start": "2026-11-09", "requests": 5}]},
            ]}
            preflight = {"scope": {"start": "2026-11-01", "end": "2026-11-26"}, "weekly_rows_by_user": {"1": 3, "2": 2}}
            p1, p2 = root / "presence.json", root / "preflight.json"
            p1.write_text(json.dumps(presence)); p2.write_text(json.dumps(preflight))
            value = build(p1, p2)
            self.assertEqual(value["summary"]["source_gate_upper_bound"], 1)
            self.assertEqual(value["summary"]["weekly_scores_generated"], 0)
            self.assertEqual(value["users"][0]["monthly_score_status"], "not_generated")
            self.assertEqual(value["users"][1]["source_gate"], "insufficient_source_upper_bound")
            self.assertTrue(all(week["weekly_score_status"] == "not_generated" for row in value["users"] for week in row["weeks"]))


if __name__ == "__main__":
    unittest.main()
