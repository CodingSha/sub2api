"""校验 v116 最大周、最大月和完整增量的真实容量回执。"""

import argparse
from datetime import datetime, timedelta
import hashlib
import json
import os
from pathlib import Path
import sys

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))


SCOPES = ("maximum_week", "maximum_month", "full_incremental")
LIMITS = dict(NanoCpus=1000000000,Memory=2147483648,MemorySwap=2147483648,PidsLimit=48,ReadonlyRootfs=True,User='1000:1000')


def delivery_deadline(scope, started_at):
    """同一窗口用于派发和验收；普通夜间许可不能替代周月封口。"""
    from tools.zhiyongli.rebuild.execution_window import allowed_at
    from tools.zhiyongli.rebuild.worktime import TZ, deadline, ready_at
    moment = datetime.fromtimestamp(started_at, TZ)
    day = moment.date()
    if scope == 'maximum_week':
        start = day - timedelta(days=day.weekday())
        end = start + timedelta(days=7)
        # 节假日可令上一周的交付延续到周二以后，整周休息时再向前找。
        if moment < deadline(start):
            while True:
                start, end = start - timedelta(days=7), start
                if ready_at(start, end) is not None:
                    break
    elif scope in ('maximum_month', 'full_incremental'):
        end = day.replace(day=1)
        start = (end - timedelta(days=1)).replace(day=1)
        if moment >= deadline(end):
            start = end
            end = (start.replace(day=28) + timedelta(days=4)).replace(day=1)
    else:
        raise ValueError('容量范围未登记')
    ready, due = ready_at(start, end), deadline(end)
    if not ready or not ready <= moment < due or not allowed_at(moment):
        raise ValueError(f'不在容量交付及模型执行窗口：{ready} 至 {due}')
    return due.timestamp()


def go_verified_proof(log, proof_sha256):
    # 测试名称相同不代表核验的是同一份非空报告。
    markers = [line.split()[-1] for line in log.splitlines() if b'verified_proof_sha256=' in line]
    return (markers == [b'verified_proof_sha256=' + proof_sha256.encode('ascii')]
            and log.count(b'--- PASS: TestReviewedFormalPythonFixture (') == 1
            and b'PASS' in log.splitlines() and b'--- SKIP:' not in log and b'FAIL' not in log)


def verify_jobs(receipt,scope,implementation):
    expected = ({'2209':73871,'2144':12195} if scope=='maximum_week' else
                {'202611000010':217476,'202611000063':53857})
    jobs = receipt['jobs']
    if set(jobs)!=set(expected) or set(receipt['cumulative_requests_by_job'])!=set(expected):
        return False
    intervals = []
    for key, records in expected.items():
        job = jobs[key]
        def original(name):
            raw = Path(job[name]).read_bytes()
            if hashlib.sha256(raw).hexdigest()!=job[name+'_sha256']:
                raise ValueError('容量原件已变更')
            return raw
        host = json.loads(original('host'))
        context = json.loads(original('context'))
        proof = json.loads(original('proof'))
        log = original('go_log')
        native = proof['resolved_evidence' if proof['kind']=='native_resolution' else 'native_evidence']
        if (job['records']!=records or context['job']!=key or job['source_case_id']!=context['source_case_id']
                or proof['candidate_report']['source']['case_id']!=job['source_case_id']
                or native['implementation_sha256']!=implementation or host['exit_code']!=0
                or host['limits']!=LIMITS or host['container_state']['OOMKilled'] is not False
                or job['deadline'] != delivery_deadline(scope, host['started_at'])
                or not host['started_at'] < host['finished_at'] <= job['deadline']
                or proof['cumulative_requests']!=receipt['cumulative_requests_by_job'][key]
                or not go_verified_proof(log, job['proof_sha256'])):
            return False
        intervals.append((host['started_at'],host['finished_at']))
        if scope=='full_incremental':
            replay = context['incremental']
            days = replay['days']
            if (len({r['day'] for r in days})!=21 or sum(r['added'] for r in days)!=records
                    or replay['records']!=records or replay['case_id']!=job['source_case_id']):
                return False
    return sorted(intervals)[0][1] <= sorted(intervals)[1][0]


def load(path):
    return json.loads(Path(path).read_text())


def save(path, value):
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = target.with_name("." + target.name + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n")
    os.chmod(temporary, 0o600)
    os.replace(temporary, target)


def verified_scope(row, scope, version, implementation):
    try:
        data = Path(row['receipt']).read_bytes()
        if hashlib.sha256(data).hexdigest() != row['receipt_sha256']:
            return False
        receipt = json.loads(data)
        counts = receipt['cumulative_requests_by_job']
        return (receipt['scope'] == scope and receipt['candidate_version'] == version
                and receipt['implementation_sha256'] == implementation
                and receipt['status'] == 'passed' and receipt['end_to_end'] is True
                and receipt['production_touched'] is False and receipt['production_import_allowed'] is False
                and receipt['go_or_database_verified'] is True and receipt['deadline_met'] is True
                and receipt['resource_limits_verified'] is True and isinstance(counts, dict)
                and all(type(n) is int and 0 <= n <= 100 for n in counts.values())
                and sum(counts.values()) == row['real_model_requests'] > 0
                and verify_jobs(receipt,scope,implementation))
    except (OSError, ValueError, KeyError, TypeError, OverflowError):
        return False


def verify(manifest, *, candidate_version, implementation_sha256):
    reasons = []
    if manifest.get("candidate_version") != candidate_version:
        reasons.append("candidate_version_mismatch")
    if manifest.get("implementation_sha256") != implementation_sha256:
        reasons.append("implementation_mismatch")
    scopes = manifest.get("scopes", {})
    flags = {}
    for scope in SCOPES:
        row = scopes.get(scope, {})
        ok = (
            row.get("status") == "passed"
            and row.get("candidate_version") == candidate_version
            and row.get("implementation_sha256") == implementation_sha256
            and row.get("end_to_end") is True
            and type(row.get("real_model_requests")) is int
            and row["real_model_requests"] > 0
            and row.get("production_touched") is False
            and row.get("production_import_allowed") is False
            and verified_scope(row, scope, candidate_version, implementation_sha256)
        )
        flags[scope] = ok
        if not ok:
            reasons.append(scope + "_not_real_end_to_end_passed")
    go_or_database = manifest.get("go_or_database_verified") is True
    if not go_or_database:
        reasons.append("go_or_database_verification_missing")
    return {
        "schema_version": 1,
        "candidate_version": candidate_version,
        "implementation_sha256": implementation_sha256,
        "maximum_week_verified": flags["maximum_week"],
        "maximum_month_verified": flags["maximum_month"],
        "full_incremental_verified": flags["full_incremental"],
        "end_to_end_verified": all(flags.values()),
        "go_or_database_verified": go_or_database,
        "status": "passed" if not reasons else "not_passed",
        "reasons": reasons,
        "source": manifest.get("source"),
        "scopes": scopes,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--candidate-version", required=True)
    parser.add_argument("--implementation-sha256", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = verify(load(args.input), candidate_version=args.candidate_version,
                    implementation_sha256=args.implementation_sha256)
    save(args.output, result)
    print(json.dumps({"status": result["status"], "output": str(args.output)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
