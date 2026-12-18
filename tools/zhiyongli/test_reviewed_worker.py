"""登记作业的单槽与运行窗口边界；不加载模型凭据。"""
from datetime import datetime
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from . import reviewed_worker as worker
from .rebuild.production_runner import ProductionRunner, WindowPaused
from .rebuild.replay_scheduler import ExecutionSlotBusy, local_lock


class RegisteredWorkerTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        self.control, self.root = base/'control', base/'reviewed'
        self.control.mkdir()
        self.folder = self.root/'v116/week/2026-11-30/7'
        self.folder.mkdir(parents=True)
        self.runner = ProductionRunner(self.control, runtime=base, model_config=base/'absent',
            model_slot=self.control/'control/model-slot.lock', request_limit=100, enforce_window=True)
        preload = str(Path(worker.__file__).with_name('reviewed_window.cjs'))
        node_option = '--require=' + ('"'+preload+'"' if any(c.isspace() for c in preload) else preload)
        env = patch.dict(os.environ, ZHIYONGLI_REVIEWED_CONTROL_ROOT=str(self.control),
            ZHIYONGLI_REVIEWED_STATE_ROOT=str(self.root),
            NODE_OPTIONS=node_option)
        env.start()
        self.addCleanup(env.stop)

    def test_normal_window_pause_and_model_slot(self):
        with patch.object(worker, 'datetime', wraps=datetime) as clock:
            for hour in (9, 15, 22):
                clock.now.return_value = datetime(2026, 12, 15, hour, tzinfo=worker.worktime.TZ)
                with self.assertRaises(WindowPaused):
                    worker.evaluate(self.root/'source', self.folder, self.runner)
            clock.now.return_value = datetime(2026, 12, 15, 23, tzinfo=worker.worktime.TZ)
            with local_lock(self.runner.model_slot):
                with self.assertRaises(ExecutionSlotBusy):
                    worker.evaluate(self.root/'source', self.folder, self.runner)
            for marker in ('pause-new-requests', 'control/stopping'):
                (self.control/marker).touch()
                with self.assertRaises(WindowPaused):
                    worker.evaluate(self.root/'source', self.folder, self.runner)
                (self.control/marker).unlink()
        self.assertFalse((self.folder/'run').exists())

    def test_no_implicit_restart_or_budget_change(self):
        self.runner.request_limit = 101
        with self.assertRaisesRegex(ValueError, '预算'):
            worker.evaluate(self.root/'source', self.folder, self.runner)
        self.runner.request_limit = 100
        run = self.folder/'run'
        run.mkdir()
        worker.formal.save(run/'acceptance.json', dict(state='technical_pending', cumulative_requests=76))
        with self.assertRaisesRegex(ValueError, '检查点'):
            worker.evaluate(self.root/'source', self.folder, self.runner)
        self.assertEqual(worker.formal.load(run/'acceptance.json')['cumulative_requests'], 76)

    def test_collection_resume_checks_identity_before_reading_source(self):
        job = dict(id=8, user_id=8, user_email='test@example.invalid', period_type='week',
                   period_start='2026-11-30', period_end='2026-12-07', scope_key=worker.SCOPE,
                   rules_version=worker.RULE, phase='queued')
        marker = self.root/'collection-errors/8.json'
        rule = dict(candidate_version=worker.VERSION)
        def run(excluded=(1,)):
            return worker.run_registered(None, 'offline', self.runner, excluded, None, None)
        with patch.dict(os.environ, ZHIYONGLI_REVIEW_PLAN=worker.RULE, ZHIYONGLI_PLAN_EFFECTIVE_WEEK='2026-11-30',
                        ZHIYONGLI_REVIEWED_RULE_REGISTRY='registry'), \
                patch.object(worker, 'datetime', wraps=datetime) as clock, \
                patch.object(worker.formal, 'registered', return_value=rule), \
                patch.object(worker.formal, 'registration', return_value=rule), \
                patch.object(worker, 'tick', side_effect=lambda db, **kw: kw['process'](job)), \
                patch.object(worker, 'transition') as transition, \
                patch.object(worker, 'frozen_source', side_effect=ConnectionError) as source, \
                patch.object(worker, 'original_bundle', side_effect=ValueError) as original, \
                patch.object(worker, 'evaluate') as evaluate:
            clock.now.return_value = datetime(2026, 12, 15, 23, tzinfo=worker.worktime.TZ)
            run()
            initial = marker.read_bytes()
            for phase in ('resume_requested', 'collecting'):
                job['phase'] = phase
                run()
                self.assertEqual(source.call_count, 2 if phase == 'resume_requested' else 3)
                with patch.dict(job, user_id=9):
                    run()
                with patch.dict(rule, revision=2):
                    run()
                run([2])
                self.assertEqual(transition.call_args.args[2:4], ('failed', 'execution_failed'))
            job['phase'] = 'resume_requested'
            self.folder.with_name('8').mkdir()
            run()
            original.assert_not_called()
            worker.formal.save(self.root/'import-retries/8.json', dict(attempts=3, not_before=0))
            run()
            original.assert_called_once()
            self.assertEqual(source.call_count, 3)
            self.assertEqual(marker.read_bytes(), initial)
            evaluate.assert_not_called()

    def test_month_preparation_never_claims_legacy_week_or_sealed_month(self):
        plan = dict(week_start='2026-12-21', month_start='2026-12-01',
                    rules_versions=dict(week=worker.production_worker.RULE, month=worker.RULE),
                    scope_version=worker.worktime.VERSION, users=[dict(user_id=7, user_email='test@example.invalid')])
        def collect(job, root, folder, dsn, excluded, opening, *, provisional):
            self.assertTrue(provisional)
            self.assertEqual(job['period_type'], 'month')
            self.assertEqual(job['period_end'], '2027-01-01')
            worker.formal.save(folder/'manifest.json', {'source_complete':False})
        with patch.dict(os.environ, ZHIYONGLI_REVIEW_PLAN=worker.RULE, ZHIYONGLI_PLAN_EFFECTIVE_WEEK='2026-11-30'), \
                patch.object(worker, 'datetime', wraps=datetime) as clock, \
                patch.object(worker, 'collect_period', side_effect=collect) as calls:
            for stamp, expected in [('2026-12-25T23:00',False),('2026-12-26T00:00',True),
                                    ('2026-12-26T00:05',False),('2026-12-31T23:00',True),
                                    ('2027-01-01T00:00',False)]:
                clock.now.return_value = datetime.fromisoformat(stamp+'+08:00')
                self.assertEqual(worker.prepare_registered(plan,'offline',self.runner,[1]),expected)
            self.assertEqual(calls.call_count,2)
            self.assertEqual([c.args[5].isoformat() for c in calls.call_args_list],
                             ['2026-12-26T00:00:00+08:00','2026-12-31T23:00:00+08:00'])
            self.assertFalse((self.root/'preparation/v116/week').exists())

    def test_node_preload_targets_only_registered_pi(self):
        def invoke(contract, output, *more):
            return subprocess.run(['node', '-e', 'console.log(JSON.stringify(process.argv.slice(2)))',
                'pi_probe.mjs', '--contract', contract, '--output', str(output), *more],
                capture_output=True, text=True, timeout=10)
        for contract in ('candidate_contract.cjs','candidate_review_contract.cjs','candidate_resolution_contract.cjs'):
            result = invoke(contract, self.folder)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout)[-4:], ['--enforce-window','true','--state-root',str(self.control)])
            self.assertNotEqual(invoke(contract, self.control).returncode, 0)
            self.assertNotEqual(invoke(contract, self.folder, '--enforce-window','false').returncode, 0)
        pmje = invoke('quality_agent_contract.cjs', self.control)
        self.assertEqual(json.loads(pmje.stdout), ['--contract','quality_agent_contract.cjs','--output',str(self.control)])
