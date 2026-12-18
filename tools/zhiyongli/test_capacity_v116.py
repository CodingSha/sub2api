import unittest
import tempfile
import json
from datetime import datetime
from pathlib import Path
from .release_gate_v116 import file_sha256

from .capacity_v116 import delivery_deadline, verify


class CapacityV116Tests(unittest.TestCase):
    def test_dispatch_and_receipt_share_calendar_boundaries(self):
        def epoch(value):
            return datetime.fromisoformat(value+'+08:00').timestamp()

        for scope, start, end in (
                ('maximum_week', '2026-12-18T23:00', '2026-12-21T08:00'),
                ('maximum_month', '2027-01-01T00:00', '2027-01-04T08:00'),
                ('full_incremental', '2027-01-01T00:00', '2027-01-04T08:00'),
                ('maximum_week', '2026-09-30T23:00', '2026-10-08T08:00')):
            with self.subTest(scope=scope, start=start):
                for stamp in (epoch(start), epoch(end)-1):
                    self.assertEqual(delivery_deadline(scope, stamp), epoch(end))
                for stamp in (epoch(start)-1, epoch(end), epoch('2026-12-15T23:15')):
                    with self.assertRaises(ValueError):
                        delivery_deadline(scope, stamp)

    def test_historical_or_simulated_evidence_does_not_pass(self):
        manifest = {"candidate_version": "v116", "implementation_sha256": "impl", "scopes": {
            scope: {"status": "passed", "candidate_version": "v115", "implementation_sha256": "old",
                    "end_to_end": True, "real_model_requests": 0, "production_touched": False,
                    "production_import_allowed": False, "receipt": "old.json"}
            for scope in ("maximum_week", "maximum_month", "full_incremental")
        }, "go_or_database_verified": True}
        result = verify(manifest, candidate_version="v116", implementation_sha256="impl")
        self.assertEqual(result["status"], "not_passed")
        self.assertFalse(result["end_to_end_verified"])

    def test_three_self_declared_scopes_do_not_replace_job_evidence(self):
        manifest = {"candidate_version": "v116", "implementation_sha256": "impl", "scopes": {
            scope: {"status": "passed", "candidate_version": "v116", "implementation_sha256": "impl",
                    "end_to_end": True, "real_model_requests": 1, "production_touched": False,
                    "production_import_allowed": False, "receipt": scope + ".json"}
            for scope in ("maximum_week", "maximum_month", "full_incremental")
        }, "go_or_database_verified": True}
        def status():
            return verify(manifest, candidate_version='v116', implementation_sha256='impl')['status']
        self.assertEqual(status(), 'not_passed')
        with tempfile.TemporaryDirectory() as directory:
            for scope, row in manifest['scopes'].items():
                path = Path(directory)/row['receipt']
                receipt = dict(row, scope=scope, cumulative_requests_by_job={'sample':1},
                               deadline_met=True, resource_limits_verified=True, go_or_database_verified=True)
                path.write_text(json.dumps(receipt))
                row.update(receipt=str(path), receipt_sha256=file_sha256(path))
            self.assertEqual(status(), 'not_passed')
            path.write_text(json.dumps(dict(receipt, cumulative_requests_by_job={'sample':101})))
            self.assertEqual(status(), 'not_passed')
            row.update(receipt_sha256=file_sha256(path), real_model_requests=101)
            self.assertEqual(status(), 'not_passed')


if __name__ == "__main__":
    unittest.main()
