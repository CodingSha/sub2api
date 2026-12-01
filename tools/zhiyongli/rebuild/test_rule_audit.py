import unittest

from .rule_audit import audit_partitions, audit_presence


class RuleAuditTests(unittest.TestCase):
    def test_source_week_gate_is_reported_as_upper_bound(self):
        value = {
            "users": [
                {"user_id": "a", "observed_source_weeks": 3, "complete_november_source_weeks": 3,
                 "weeks": [{"requests": 1}, {"requests": 2}, {"requests": 3}]},
                {"user_id": "b", "observed_source_weeks": 2, "complete_november_source_weeks": 2,
                 "weeks": [{"requests": 4}, {"requests": 5}]},
            ]
        }
        result = audit_presence(value)
        self.assertEqual(result["source_coverage_upper_bound"]["users_meeting_gate"], 1)
        self.assertEqual(result["source_coverage_upper_bound"]["users_below_gate"], 1)
        self.assertIn("上界", result["source_coverage_upper_bound"]["interpretation"])

    def test_partitions_are_aggregated_without_becoming_tasks(self):
        result = audit_partitions({
            "limits": {"max_candidate_inputs": 8, "max_candidate_chars": 24000, "max_requests": 200},
            "partitions": [
                {"user_id": "a", "week_start": "2026-11-02", "requests": [{"id": 1}, {"id": 2}],
                 "candidate_inputs": 2, "candidate_chars": 100, "oversized_input": False},
                {"user_id": "a", "week_start": "2026-11-02", "requests": [{"id": 3}],
                 "candidate_inputs": 1, "candidate_chars": 200, "oversized_input": True},
            ]
        })
        self.assertEqual(result["partition_count"], 2)
        self.assertEqual(result["week_user_count"], 1)
        self.assertEqual(result["week_users"][0]["requests"], 3)
        self.assertIn("不是任务", result["interpretation"])


if __name__ == "__main__":
    unittest.main()
