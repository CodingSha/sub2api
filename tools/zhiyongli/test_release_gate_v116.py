import json
import tempfile
import unittest
from pathlib import Path

from .release_gate_v116 import CANDIDATE, audit, check_a, digest, file_sha256


class ReleaseGateV116Tests(unittest.TestCase):
    def queue(self):
        return {"version": "v116", "rows": [{}] * 107}

    def base(self):
        return {
            "queue": self.queue(),
            "A": {name: True for name in ("sample", "initial_review", "independent_review", "resolution", "python_verification", "go_verification")},
            "B": {"version": "v116", "source_empty_completed": 41, "nonempty_total": 66, "nonempty_completed": 66, "model_requests": 1},
            "capacity": {name: True for name in ("end_to_end_verified", "full_incremental_verified", "go_or_database_verified")},
            "C": {"candidate_version": "v116", "tested_version": "v116", "old_pmje_results_unchanged": True, "production_touched": False, "production_import_allowed": False,
                  "transactional_database_verified": True,
                  "operations": {name: {"status": "passed"} for name in ("positive_integration", "idempotent_reentry", "recovery", "rollback")}},
            "D": {"source_commit": "clean", "clean_snapshot_commit": "clean", "manifest_consistent": True, "rollback_bound_to_snapshot": True,
                  "application_binary_built": True, "frontend_embedded": True, "worker_image_built": True,
                  "version_interface_runtime_verified": True, "rules_bound": True, "config_bound": True, "artifacts": {}},
        }

    def test_any_missing_gate_keeps_candidate_not_ready(self):
        payload = self.base()
        result = audit(payload)
        self.assertEqual(result["state"], "candidate_not_release_ready")
        self.assertFalse(result["release_candidate"])
        self.assertIn("artifact_source_archive_missing", result["gates"]["D"]["reasons"])

    def test_a_binds_go_proof_and_rechecks_originals(self):
        # 仅测试审计字段之间的关联，模拟日志不能替代实际 Go 准入。
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, proof, log = root/'manifest.json', root/'proof.json', root/'go-test.log'
            source.write_text(json.dumps(dict(case_id='sample', records=[{}])))
            chain = [dict(directory=directory, requests=1, cumulative_requests=i+1, phase=phase)
                     for i, phase in enumerate(('candidate_assessment', 'candidate_independent_review',
                                                'candidate_adjudication'))]
            evidence = dict(state='resolved_native_evidence_verified', implementation_sha256='test',
                            candidate_version=CANDIDATE, resolution_submission=dict(unresolved=[]),
                            cumulative_requests=3, resolution_model_evidence=dict(cumulative_requests=3),
                            execution_chain=chain, execution_artifacts={str(source):file_sha256(source)})
            value = dict(kind='native_resolution', resolved_evidence=evidence, cumulative_requests=3,
                         candidate_report=dict(source=dict(case_id='sample')))
            proof.write_text(json.dumps(dict(value, sha256=digest(value))))
            a = dict(self.base()['A'], sample='sample', same_implementation_chain=True,
                     implementation_sha256='test', proof_path=proof, proof_sha256=file_sha256(proof),
                     go_log=log, cumulative_requests=3)

            def verify(marker, extra=''):
                log.write_text(marker + '\n--- PASS: TestReviewedFormalPythonFixture (0.01s)\nPASS\n' + extra)
                a['go_log_sha256'] = file_sha256(log)
                return check_a(a)

            marker = 'verified_proof_sha256=' + a['proof_sha256']
            self.assertEqual(verify(marker)['status'], 'passed')
            for wrong in ('', 'verified_proof_sha256='+'0'*64, marker+'\n'+marker):
                self.assertIn('independent_go_verification', verify(wrong)['missing'])
            self.assertIn('independent_go_verification', verify(marker, 'FAIL\n')['missing'])
            a['cumulative_requests'] = 99
            self.assertIn('request_ledger_mismatch', verify(marker)['missing'])
            a['cumulative_requests'] = 3
            source.write_text(json.dumps(dict(case_id='sample', records=[{}, {}])))
            self.assertIn('native_originals_mismatch', verify(marker)['missing'])

    def test_d_requires_real_files_and_matching_sha256(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "source.tar.gz"
            path.write_bytes(b"source")
            payload = self.base()
            payload["D"]["artifacts"] = {name: {"path": str(path), "sha256": file_sha256(path)} for name in (
                "source_archive", "rules_bundle", "worker_package", "runtime_config", "version_interface_receipt", "rollback_package")}
            self.assertIn('version_interface_proof_missing', audit(payload)['gates']['D']['reasons'])
            self.assertIn('artifact_application_binary_missing', audit(payload)['gates']['D']['reasons'])
            path.write_bytes(b"changed")
            self.assertIn("artifact_source_archive_sha256_mismatch", audit(payload)["gates"]["D"]["reasons"])

    def test_rejection_test_is_not_positive_integration(self):
        payload = self.base()
        payload['C']['operations']['positive_integration']['test'] = 'TestCandidateRejectionPreservesPublishedReportAndRunningJob'
        self.assertIn('operation_positive_integration_not_passed', audit(payload)['gates']['C']['reasons'])


if __name__ == "__main__":
    unittest.main()
