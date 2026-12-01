import json
import tempfile
import unittest
from pathlib import Path

from .replay_scheduler import ReplayScheduler, row_status, week_window


class ReplaySchedulerTests(unittest.TestCase):
    def test_week_window_requires_monday_and_uses_beijing_boundary(self):
        self.assertEqual(week_window("2026-11-09"),
                         ("2026-11-09T00:00:00+08:00", "2026-11-16T00:00:00+08:00"))
        with self.assertRaises(ValueError):
            week_window("2026-11-10")

    def test_plan_does_not_treat_review_or_long_tail_as_ready(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); output = root / "cohort"; output.mkdir()
            queue = root / "queue.json"; source = root / "source"; timeline = root / "timeline"
            source.write_text(""); timeline.write_text("")
            model_key = root / "key"; model_key.write_text("test"); model_key.chmod(0o600)
            model = root / "model.json"; model.write_text(json.dumps({
                "base_url": "https://ai.apsatcom.com", "api_key_file": str(model_key),
                "model": "deepseek-v4.1-flash-local", "timeout_seconds": 180}))
            queue.write_text(json.dumps({"version": "q", "sha256": "q", "queue": [
                {"queue_id": "a", "user_id": "1", "week_start": "2026-11-09", "rank": 1,
                 "priority": "standard", "candidate_chars": 10},
                {"queue_id": "b", "user_id": "2", "week_start": "2026-11-09", "rank": 2,
                 "priority": "long_tail", "candidate_chars": 10}], "summary": {}}))
            (output / "user1-20261109-scope").mkdir()
            (output / "user1-20261109-scope" / "review-required.json").write_text("{}")
            scheduler = ReplayScheduler(output, timeline=timeline, source=source,
                                        queue=queue, model_config=model, runtime=root)
            result = scheduler.plan()
            self.assertEqual(result["rows"][0]["state"], "needs_review")
            self.assertFalse(result["rows"][0]["eligible"])
            self.assertFalse(result["rows"][1]["eligible"])
            self.assertEqual(row_status(output, result["rows"][0]), {
                "state": "needs_review", "fact": "needs_review", "period": "not_started",
                "fact_review": "not_started",
                "scope": str(output / "user1-20261109-scope"),
                "period_directory": str(output / "user1-20261109-period")})

    def test_unknown_execution_is_blocked_without_retry(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); output = root / "cohort"; output.mkdir()
            queue = root / "queue.json"; source = root / "source"; timeline = root / "timeline"
            source.write_text(""); timeline.write_text("")
            key = root / "key"; key.write_text("test"); key.chmod(0o600)
            model = root / "model.json"; model.write_text(json.dumps({
                "base_url": "https://ai.apsatcom.com", "api_key_file": str(key),
                "model": "deepseek-v4.1-flash-local", "timeout_seconds": 180}))
            queue.write_text(json.dumps({"version": "q", "sha256": "q", "queue": [
                {"queue_id": "a", "user_id": "1", "week_start": "2026-11-09", "rank": 1,
                 "priority": "standard", "candidate_chars": 10}], "summary": {}}))
            scope = output / "user1-20261109-scope"; scope.mkdir()
            (scope / "run-state.json").write_text(json.dumps({"state": "needs_receipt_review"}))
            scheduler = ReplayScheduler(output, timeline=timeline, source=source,
                                        queue=queue, model_config=model, runtime=root)
            row = scheduler.plan()["rows"][0]
            self.assertEqual(row["state"], "execution_blocked")
            self.assertFalse(row["eligible"])

    def test_budget_scales_with_frozen_candidate_size(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); output = root / "cohort"; output.mkdir()
            queue = root / "queue.json"; source = root / "source"; timeline = root / "timeline"
            source.write_text(""); timeline.write_text("")
            key = root / "key"; key.write_text("test"); key.chmod(0o600)
            model = root / "model.json"; model.write_text(json.dumps({
                "base_url": "https://ai.apsatcom.com", "api_key_file": str(key),
                "model": "deepseek-v4.1-flash-local", "timeout_seconds": 180}))
            queue.write_text(json.dumps({"version": "q", "sha256": "q", "queue": [
                {"queue_id": "a", "user_id": "1", "week_start": "2026-11-09", "rank": 1,
                 "priority": "standard", "candidate_chars": 84000}], "summary": {}}))
            scheduler = ReplayScheduler(output, timeline=timeline, source=source,
                                        queue=queue, model_config=model, runtime=root)
            scope = output / "user1-20261109-scope"; scope.mkdir()
            (scope / "manifest.json").write_text(json.dumps({"case_id": "case"}))
            scheduler._budget(scope, scheduler.rows[0])
            budget = json.loads((scope / "execution-budget.json").read_text())
            self.assertEqual(budget["max_requests"], 48)

    def test_fact_review_failure_blocks_period_without_retry(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for suffix, state in [("scope", "completed"), ("fact-review", "output_limit")]:
                directory = root / ("user1-20261109-" + suffix)
                directory.mkdir()
                (directory / "run-state.json").write_text(json.dumps({"state": state}))
                if state == "completed":
                    (directory / "submitted.json").write_text("{}")
            result = row_status(root, {"user_id": "1", "week_start": "2026-11-09"})
            self.assertEqual(result["state"], "execution_blocked")
            self.assertEqual(result["fact_review"], "output_limit")

    def test_new_period_requires_reviewed_facts_and_current_rule(self):
        from unittest.mock import Mock, patch
        from .rules import SCOPED_CANDIDATE
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            scheduler = object.__new__(ReplayScheduler)
            scheduler.root = root
            scheduler.repository = root
            scope = root / "scope"; scope.mkdir()
            (scope / "manifest.json").write_text("{}")
            period = root / "period"
            scheduler._freeze = Mock(return_value=(scope, period))
            scheduler._budget = Mock()
            scheduler._probe = Mock()
            scheduler._run_command = Mock()
            with patch('tools.zhiyongli.rebuild.replay_scheduler.prepare_review') as review, patch(
                    'tools.zhiyongli.rebuild.replay_scheduler.prepare_period') as prepare:
                scheduler.execute_row({"user_id": "1", "week_start": "2026-11-09"})
            review_dir = root / "user1-20261109-fact-review"
            review.assert_called_once_with(scope, review_dir,task_fields=True)
            prepare.assert_called_once_with(period, [scope], SCOPED_CANDIDATE,
                                           source_complete=True, fact_review_directories=[review_dir],sequential_items=True)
            self.assertEqual([call.args[1] for call in scheduler._probe.call_args_list],
                             ["evidence_contract.cjs", "review_contract.cjs", "period_contract.cjs"])

    def test_only_context_boundary_may_enter_one_bounded_resume(self):
        from unittest.mock import Mock, patch
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp) / "stage"; directory.mkdir()
            scheduler = object.__new__(ReplayScheduler)
            scheduler._probe = Mock(side_effect=[RuntimeError('停止'), None])
            (directory / 'run-state.json').write_text('{"state":"context_budget_exhausted"}')
            with patch('tools.zhiyongli.rebuild.replay_scheduler.prepare_resume') as resume:
                destination = scheduler._probe_with_resume(directory, 'review_contract.cjs')
                self.assertEqual(destination.name, 'stage-resume1')
                self.assertEqual(resume.call_count, 1)
            scheduler._probe = Mock(side_effect=RuntimeError('结果未知'))
            (directory / 'run-state.json').write_text('{"state":"needs_receipt_review"}')
            with patch('tools.zhiyongli.rebuild.replay_scheduler.prepare_resume') as resume:
                with self.assertRaises(RuntimeError):
                    scheduler._probe_with_resume(directory, 'review_contract.cjs')
                resume.assert_not_called()


if __name__ == "__main__":
    unittest.main()
