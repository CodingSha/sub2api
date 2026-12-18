"""严格审计智用力 v116 的 A-D 发布门槛。

该工具只生成本地验收回执，不导入生产、不改变生产配置，也不会把历史
候选或旧容量证据自动升级为当前 v116 证据。
"""
import argparse
import hashlib
import json
import os
import re
import sys
import tarfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.zhiyongli.capacity_v116 import go_verified_proof, verify as verify_capacity
from tools.zhiyongli.v116_shadow_entry import runtime_files

VERSION = "zhiyongli-release-gate-v116.1"
CANDIDATE = 'zhiyongli-evidence-candidate-20261210.116'
MIN_COHORT_SIZE = 107
POSITIVE_TEST = 'TestReviewedPythonZeroImportsAndRecoversInIsolatedPostgres'
REQUIRED_CAPACITY_FLAGS = (
    "end_to_end_verified",
    "full_incremental_verified",
    "go_or_database_verified",
)
REQUIRED_C_OPERATIONS = ("positive_integration", "idempotent_reentry", "recovery", "rollback")
REQUIRED_D_ARTIFACTS = (
    "source_archive",
    "rules_bundle",
    "worker_package",
    "runtime_config",
    "version_interface_receipt",
    "rollback_package",
    "application_binary",
    "release_build",
    "archive_rebuild",
    "worker_image_archive",
)


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def file_sha256(path):
    value = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(block)
    return value.hexdigest()


def load(path):
    return json.loads(Path(path).read_text())


def check_a(a):
    required = ("initial_review", "independent_review", "resolution", "python_verification", "go_verification")
    missing = [name for name in required if a.get(name) is not True]
    if not a.get('sample'):
        missing.append('sample')
    try:
        raw = Path(a['proof_path']).read_bytes()
        proof_sha = hashlib.sha256(raw).hexdigest()
        proof = json.loads(raw)
        evidence = proof['resolved_evidence']
        log = Path(a['go_log']).read_bytes()
        if hashlib.sha256(log).hexdigest() != a['go_log_sha256'] or not go_verified_proof(log, proof_sha):
            missing.append('independent_go_verification')
        if (proof_sha != a['proof_sha256'] or proof['kind'] != 'native_resolution'
                or proof['sha256'] != digest({k:v for k,v in proof.items() if k!='sha256'})
                or a['sample'] != proof['candidate_report']['source']['case_id']
                or evidence['state'] != 'resolved_native_evidence_verified'
                or evidence['implementation_sha256'] != a['implementation_sha256']
                or evidence['candidate_version'] != CANDIDATE or evidence['resolution_submission']['unresolved'] != []):
            missing.append('native_resolution_invalid')
        chain = evidence['execution_chain']
        counts = [row['cumulative_requests'] for row in
                  (a, proof, evidence, evidence['resolution_model_evidence'], chain[-1])]
        if (any(type(n) is not int or not 0 < n <= 100 for n in counts) or len(set(counts)) != 1
                or sum(row['requests'] for row in chain) != counts[0]):
            missing.append('request_ledger_mismatch')
        # Go 已检查执行段顺序及继承用量；发布前再核实原件没有被替换或清除。
        manifest = Path(chain[0]['directory'])/'manifest.json'
        files = evidence['execution_artifacts']
        source = load(manifest)
        if (not isinstance(source['records'], list) or not source['records'] or source['case_id'] != a['sample']
                or str(manifest) not in files or any(file_sha256(path) != sha for path, sha in files.items())):
            missing.append('native_originals_mismatch')
    except (OSError, KeyError, ValueError, TypeError, IndexError, AttributeError):
        missing.append('native_resolution_proof')
    return {"status": "passed" if not missing and a.get("same_implementation_chain") is True else "not_passed", "missing": missing,
            "same_implementation_chain": a.get("same_implementation_chain", False)}


def check_b(queue, shadow, capacity):
    reasons = []
    rows = queue.get("rows", [])
    expected_empty = sum(row.get('records', 0) == 0 for row in rows)
    expected_nonempty = len(rows) - expected_empty
    if queue.get("version") != shadow.get("version"):
        reasons.append("shadow_version_mismatch")
    if queue.get("runtime_source_root") != shadow.get("runtime_source_root"):
        reasons.append("shadow_runtime_mismatch")
    if len(rows) < MIN_COHORT_SIZE or len({row.get('job') for row in rows}) != len(rows):
        reasons.append("cohort_size_below_minimum_or_duplicate")
    if shadow.get("source_empty_total") != expected_empty or shadow.get("source_empty_completed") != expected_empty:
        reasons.append("source_empty_cohort_incomplete")
    if shadow.get("nonempty_total") != expected_nonempty or shadow.get("nonempty_completed") != expected_nonempty:
        reasons.append("nonempty_cohort_incomplete")
    if shadow.get("technical_failed", 0) or shadow.get("technical_pending", 0) or shadow.get("unexecuted", 0):
        reasons.append("shadow_has_nonterminal_or_failed_jobs")
    if not shadow.get("model_requests"):
        reasons.append("shadow_model_requests_missing")
    if shadow.get('batch_id') != queue.get('batch_id') or not queue.get('batch_id'):
        reasons.append('batch_mismatch')
    if shadow.get('nonempty_completed') == expected_nonempty:
        from tools.zhiyongli.v116_shadow_progress import aggregate
        from tools.zhiyongli.v116_shadow_host import DEFAULT_ROOT
        try:
            runs = DEFAULT_ROOT/'linux-state/runs'
            empty, = [Path(p) for p in shadow['source_empty_roots']]
            empty_parent = empty.resolve().parent
            if (empty_parent.parent != runs.resolve() or not re.fullmatch(r'cohort\d+-v116', empty_parent.name)
                    or not empty.name.startswith('source-empty-')
                    or load(shadow['queue_path'])!=queue or shadow['variant']!='repaired-h' or
                    aggregate(shadow['queue_path'],runs,[empty],
                              variant='repaired-h')!=shadow):
                reasons.append('shadow_originals_changed')
        except (OSError,KeyError,ValueError,TypeError):
            reasons.append('shadow_originals_missing')
    if capacity.get('status') != 'passed' or verify_capacity(capacity, candidate_version=CANDIDATE,
            implementation_sha256=shadow.get('implementation_sha256'))['status'] != 'passed':
        reasons.append('capacity_evidence_incomplete')
    details = shadow.get('details', [])
    if (len(details) != len(rows) or [(r.get('job'),r.get('records')) for r in details] !=
            [(r.get('job'),r.get('records')) for r in rows] or any(
            r.get('status') not in {'technical_completed_semantic_completed','technical_completed_semantic_needs_review'}
            if r.get('records') else r.get('status')!='source_empty' for r in details)):
        reasons.append('cohort_receipts_incomplete')
    for name in REQUIRED_CAPACITY_FLAGS:
        if capacity.get(name) is not True:
            reasons.append("capacity_" + name + "_missing")
    return {"status": "passed" if not reasons else "not_passed", "reasons": reasons,
            "cohort_size": len(rows), "version": queue.get("version")}


def check_c(c):
    reasons = []
    if c.get("candidate_version") != CANDIDATE or c.get("tested_version") != CANDIDATE:
        reasons.append("candidate_version_not_bound")
    operations = c.get("operations", {})
    for name in REQUIRED_C_OPERATIONS:
        if (operations.get(name, {}).get("status") != "passed" or
                operations.get(name, {}).get('test') != POSITIVE_TEST):
            reasons.append("operation_" + name + "_not_passed")
    try:
        log = Path(c['go_test_log'])
        text = log.read_text()
        if (file_sha256(log) != c['go_test_log_sha256'] or '--- PASS: '+POSITIVE_TEST not in text
                or '--- SKIP:' in text or '--- FAIL:' in text or ' '.join(REQUIRED_C_OPERATIONS)+' pmje_unchanged' not in text
                or file_sha256(log.parent/'check') != c['test_binary_sha256']
                or load(log.parent/'registry.json')['rules'][0]['implementation_sha256'] != c['implementation_sha256']):
            reasons.append('positive_integration_not_verified')
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        reasons.append('positive_integration_proof_missing')
    if c.get("old_pmje_results_unchanged") is not True:
        reasons.append("old_pmje_results_changed_or_unproven")
    if c.get("transactional_database_verified") is not True:
        reasons.append("transactional_database_not_verified")
    if c.get("production_touched") is not False or c.get("production_import_allowed") is not False:
        reasons.append("production_boundary_violation")
    return {"status": "passed" if not reasons else "not_passed", "reasons": reasons,
            "operations": {name: operations.get(name, {}).get("status") for name in REQUIRED_C_OPERATIONS}}


def verify_release_build(d):
    artifacts = d['artifacts']
    built = load(artifacts['release_build']['path'])
    app = artifacts['application_binary']
    rebuilt = artifacts['archive_rebuild']
    if (d['release_commit'] != d['source_commit'] or d['frozen_test_differences'] != []
            or built['branch'] != 'feature-zhiyongli' or built['commit'] != d['source_commit']
            or built['version'] != d['baseline_version'] or built['built_at'] != d['build_date']
            or built['build_type'] != 'source' or digest(built['frontend_files']) != d['frontend_files_sha256']
            or built['binary_sha256'] != app['sha256'] or rebuilt['sha256'] != app['sha256']
            or Path(app['path']).samefile(rebuilt['path'])):
        raise ValueError('正式应用构建回执与归档重建不一致')


def check_d(d):
    reasons = []
    artifacts = d.get("artifacts", {})
    for name in REQUIRED_D_ARTIFACTS:
        row = artifacts.get(name)
        if not isinstance(row, dict) or not row.get("path") or not row.get("sha256"):
            reasons.append("artifact_" + name + "_missing")
            continue
        path = Path(row["path"])
        if not path.is_file():
            reasons.append("artifact_" + name + "_not_found")
        elif file_sha256(path) != row["sha256"]:
            reasons.append("artifact_" + name + "_sha256_mismatch")
    if not re.fullmatch('[0-9a-f]{40}', d.get('source_commit') or '') or d.get("source_commit") != d.get("clean_snapshot_commit"):
        reasons.append("source_commit_not_clean_snapshot")
    try:
        verify_release_build(d)
    except (OSError, ValueError, KeyError, TypeError):
        reasons.append('release_build_not_reproduced')
    try:
        receipt = load(artifacts['version_interface_receipt']['path'])
        if (receipt['source_commit'] != d['source_commit'] or receipt['binary_sha256'] != artifacts['application_binary']['sha256']
                or receipt['application_version_source'] != d['baseline_version']
                or receipt['http_path'] != '/api/v1/settings/public' or receipt['http_status'] != 200
                or receipt['response']['data']['version'] != d['baseline_version']):
            reasons.append('version_interface_mismatch')
    except (OSError, ValueError, KeyError, TypeError):
        reasons.append('version_interface_proof_missing')
    if not reasons:
        from tools.zhiyongli.v116_artifacts import verify_bundle
        try:
            verify_bundle(d)
        except (OSError, ValueError, KeyError, TypeError, tarfile.TarError, EOFError):
            reasons.append('worker_or_rollback_content_mismatch')
    if d.get("manifest_consistent") is not True:
        reasons.append("artifact_manifest_not_consistent")
    if d.get("rollback_bound_to_snapshot") is not True:
        reasons.append("rollback_not_bound_to_snapshot")
    for name in ("application_binary_built", "frontend_embedded", "worker_image_built", "version_interface_runtime_verified", "rules_bound", "config_bound"):
        if d.get(name) is not True:
            reasons.append(name + "_missing")
    return {"status": "passed" if not reasons else "not_passed", "reasons": reasons,
            "artifact_names": sorted(artifacts)}


def audit(payload):
    a = check_a(payload.get("A", {}))
    b = check_b(payload["queue"], payload.get("B", {}), payload.get("capacity", {}))
    c = check_c(payload.get("C", {}))
    d = check_d(payload.get("D", {}))
    gates = {"A": a, "B": b, "C": c, "D": d}
    queue = payload['queue']
    try:
        implementation = digest(runtime_files(queue['runtime_source_root']))
    except (OSError, KeyError, TypeError):
        implementation = None
    for name, gate in gates.items():
        value = payload.get(name, {})
        if (not implementation or queue.get('version') != CANDIDATE or
                value.get('version' if name == 'B' else 'candidate_version') != CANDIDATE or
                value.get('implementation_sha256') != implementation or
                value.get('production_touched') is not False or value.get('production_import_allowed') is not False):
            gate.setdefault('reasons', []).append('unbound_candidate_or_implementation')
            gate['status'] = 'not_passed'
    passed = all(gate["status"] == "passed" for gate in gates.values())
    return {"schema_version": 1, "audit_version": VERSION, "candidate_version": payload["queue"].get("version"),
            "state": "candidate_release_ready" if passed else "candidate_not_release_ready",
            "release_candidate": passed, "production_import_allowed": False, "production_touched": False,
            "gates": gates, "evidence": payload.get("evidence", {})}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    value = audit(load(args.input))
    args.output.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.umask(0o077)
    with args.output.open('x') as stream:
        json.dump(value, stream, ensure_ascii=False, sort_keys=True, indent=2)
    print(json.dumps({"state": value["state"], "release_candidate": value["release_candidate"], "output": str(args.output)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
