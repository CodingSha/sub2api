"""首件观察必须覆盖当前生产阶段，不能把准备情况当正式发布。"""
from datetime import datetime, timedelta
import hashlib
import json
import tempfile
from pathlib import Path
import unittest

from .v116_shadow_host import WORKTIME_VERSION, can_supersede_ticket, check_observation


class FirstAdmissionTest(unittest.TestCase):
    def setUp(self):
        self.payload = b'queue'
        self.row = dict(job='1', source_manifest_sha256='a', records=4,
                        historical_research_requests=0, historical_segments=[])
        self.ticket = dict(job='1', queue_sha256=hashlib.sha256(self.payload).hexdigest(), source_sha256='a',
                           start='2026-12-18T00:00:00+08:00', end='2026-12-21T08:00:00+08:00')
        self.obs = dict(week_start='2026-12-14', scope_version=WORKTIME_VERSION, worker_healthy=True, schedule='ready',
                        participants=107, pending_preparations=0, running_jobs=0, queued_jobs=0,
                        retryable_jobs=0, active_model_requests=0)

    def check(self, current, **data):
        now = datetime.fromisoformat(current)
        obs = dict(self.obs, sampled_at=now.isoformat())
        return check_observation(self.ticket, self.payload, self.row, dict(obs, **data), now)

    def test_before_seal_requires_current_preparation(self):
        self.check('2026-12-18T06:30:00+08:00', round4_completed=107)
        with self.assertRaises(ValueError):
            self.check('2026-12-18T06:30:00+08:00', round3_completed=107)

    def test_after_seal_needs_formal_completion_and_publication(self):
        self.check('2026-12-19T01:00:00+08:00', formal_week_completed=107, formal_week_published=107)
        for wrong in (dict(round5_completed=107), dict(formal_week_completed=107, formal_week_published=106)):
            with self.assertRaises(ValueError):
                self.check('2026-12-19T01:00:00+08:00', **wrong)

    def test_after_seal_rejects_stale_or_busy(self):
        now = datetime.fromisoformat('2026-12-18T23:02:00+08:00')
        with self.assertRaises(ValueError):
            self.check(now.isoformat(), sampled_at=(now - timedelta(minutes=3)).isoformat(),
                       formal_week_completed=107, formal_week_published=107)
        for key in ('pending_preparations', 'running_jobs', 'queued_jobs', 'retryable_jobs', 'active_model_requests'):
            with self.assertRaises(ValueError):
                self.check(now.isoformat(), formal_week_completed=107, formal_week_published=107, **{key:1})

    def test_only_unclaimed_matching_ticket_can_be_superseded(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            old = root/'h-first-old.json'
            replacement = root/'replacement.json'
            old.write_text(json.dumps({'job':'1'}))
            replacement.write_text(json.dumps({
                'job':'1',
                'supersedes_ticket_sha256': hashlib.sha256(old.read_bytes()).hexdigest(),
            }))
            self.assertTrue(can_supersede_ticket(old, replacement, '1'))
            old.with_suffix('.claimed').write_text('{}')
            self.assertFalse(can_supersede_ticket(old, replacement, '1'))
            self.assertFalse(can_supersede_ticket(old, None, '1'))
