"""聚合 v116 同版影子回执；只读，不启动作业、不写生产。"""

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.zhiyongli.reviewed_formal import implementation_files, EMPTY_FILES
from tools.zhiyongli.release_gate_v116 import MIN_COHORT_SIZE, digest, file_sha256
from tools.zhiyongli.v116_shadow_cohort import prior_jobs

TERMINAL_ACCEPTANCE = {"sampled_separate_session_model_agreement", "needs_review"}
FAILED_ACCEPTANCE = {
    "failed",
    "technical_pending",
    "output_limit",
    "context_budget_exhausted",
}


def load(path):
    return json.loads(Path(path).read_text())


def save(path, value):
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = target.with_name("." + target.name + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n")
    os.chmod(temporary, 0o600)
    os.replace(temporary, target)


def _acceptance(path, version):
    try:
        value = load(path)
    except (OSError, json.JSONDecodeError):
        return None, "invalid_acceptance"
    if value.get("version") != version:
        return value, "version_mismatch"
    if value.get("production_touched") is not False or value.get("production_import_allowed") is not False:
        return value, "production_boundary_violation"
    return value, None


def _run_states(directory):
    result = {}
    for path in sorted(Path(directory).glob("*/run-state.json")):
        try:
            state = load(path)
        except (OSError, json.JSONDecodeError):
            continue
        phase = state.get("phase")
        if phase not in {"candidate_assessment", "candidate_independent_review", "candidate_adjudication"}:
            continue
        result.setdefault(phase, []).append((path, state))
    return result


def _runtime_context(directory, version, runtime_source_root):
    path = Path(directory) / "shadow-job-context.json"
    try:
        value = load(path)
    except (OSError, json.JSONDecodeError):
        return None, "runtime_context_missing"
    if value.get("version") != version:
        return value, "runtime_context_version_mismatch"
    if value.get("runtime_source_root") != runtime_source_root:
        return value, "runtime_context_mismatch"
    if value.get("production_touched") is not False or value.get("production_import_allowed") is not False:
        return value, "runtime_context_production_boundary_violation"
    return value, None


def _run_candidates(runs_root, job, variant):
    """返回同一候选实现的主目录及内部保留后缀目录。"""
    base = Path(runs_root)
    prefix = base / ("job-" + str(job) + "-v116-" + variant)
    candidates = [prefix] if prefix.exists() else []
    for path in sorted(base.glob(prefix.name + "[0-9]*")):
        if path.is_dir() and path not in candidates:
            candidates.append(path)
    return candidates


def _technical_status(directory, acceptance):
    phases = _run_states(directory)
    missing = [phase for phase in ("candidate_assessment", "candidate_independent_review") if phase not in phases]
    incomplete = []
    for phase, rows in phases.items():
        if not any(state.get("state") == "completed" for _, state in rows):
            incomplete.append(phase)
    if acceptance.get("state") in FAILED_ACCEPTANCE:
        return "technical_failed", ["acceptance_" + acceptance["state"]]
    if acceptance.get("state") not in TERMINAL_ACCEPTANCE:
        return "technical_pending", ["acceptance_not_terminal"]
    if missing:
        return "technical_failed", ["missing_phase_" + phase for phase in missing]
    if incomplete:
        return "technical_failed", ["phase_not_completed_" + phase for phase in incomplete]
    if 'candidate_adjudication' in phases and not (directory/'resolution-result.json').is_file():
        return 'technical_failed', ['missing_resolution_receipt']
    if acceptance.get("state") == "needs_review":
        return "technical_completed_semantic_needs_review", list(acceptance.get("conflicts", []))
    return "technical_completed_semantic_completed", []


def _resolution_state(directory, acceptance, used):
    from tools.zhiyongli.rebuild import candidate_resolution

    result = load(directory/'resolution-result.json')
    final = Path(result['directory']).resolve()
    if final.parent != directory.resolve() or acceptance['state'] != 'needs_review':
        raise ValueError('裁定与当前作业或复核状态不符')
    state = load(final/'run-state.json')
    total = result['cumulative_requests']
    if (state['phase'] != 'candidate_adjudication' or state['state'] != 'completed'
            or type(total) is not int or not acceptance['cumulative_requests'] < total <= 100
            or total != used or state['cumulative_requests'] != total):
        raise ValueError('裁定未完成或累计预算不符')
    packet = candidate_resolution.inputs(final)
    submission = load(final/'submitted.json')
    findings = submission['findings']
    pending = [row['target_id'] for row in findings if row['verdict'] != 'determined']
    status = 'resolution_unresolved' if pending else 'resolution_proposal_complete'
    if (not packet['reservation'] or packet['inherited_requests'] != acceptance['cumulative_requests']
            or packet['conflicts'] != acceptance['conflicts'] or not packet['conflicts']
            or packet['report_sha256'] != acceptance['candidate_report_sha256']
            or packet['review_sha256'] != acceptance['review_sha256']
            or submission['packet_sha256'] != packet['sha256']
            or submission['review_sha256'] != packet['review_sha256']
            or submission['parent_report_sha256'] != packet['report_sha256']
            or submission['production_import_allowed'] is not False
            or any(row['verdict'] not in {'determined','unresolved','requires_fact_revision'} for row in findings)
            or submission['status'] != status or submission['unresolved'] != pending
            or sorted(row['target_id'] for row in findings) != sorted(t['id'] for t in packet['targets'])
            or load(final/'validation.json') != dict(candidate_sha256=digest(submission))):
        raise ValueError('裁定提交未绑定原复核及完整分歧目标')
    return status


def _usage(directory, row, files):
    # 仅统计本次目录树的实际分段，不把每段继承的累计数重复相加。
    segments = []
    for path in directory.rglob('run-state.json'):
        state = load(path)
        if not str(state.get('phase', '')).startswith('candidate_'):
            continue
        before, sent, total = (state.get(k) for k in ('resume_requests', 'requests', 'cumulative_requests'))
        if (not all(type(n) is int and n >= 0 for n in (before, sent, total))
                or before + sent != total or total > 100 or state.get('request_limit') != 100
                or file_sha256(path.parent/'manifest.json') != row['source_manifest_sha256']
                or any(not (path.parent/f'request-{n}.json').is_file() for n in range(1, sent+1))):
            raise ValueError('执行段来源或请求账簿不符')
        current = load(path.parent/'implementation-manifest.json')['files'] == files
        segments.append((before, total, current))
    used = 0
    for before, total, _ in sorted(segments):
        if before != used:
            raise ValueError('执行段账簿不连续或重叠')
        used = total
    if not segments:
        raise ValueError('缺少执行段')
    return used, all(current for _, _, current in segments)


def aggregate(queue_path, runs_root, source_empty_roots=(), *, variant="repaired-d"):
    queue = load(queue_path)
    version = queue.get("version")
    rows = queue.get("rows", [])
    if len(rows) < MIN_COHORT_SIZE:
        raise ValueError(f"当前队列少于{MIN_COHORT_SIZE}人")
    if len({row.get("job") for row in rows}) != len(rows):
        raise ValueError("队列作业编号重复")

    empty_roots = [Path(root).resolve() for root in source_empty_roots]
    runtime_source_root = queue["runtime_source_root"]
    files = implementation_files(runtime_source_root)
    empty_files = {name:files[name] for name in EMPTY_FILES}
    seen = prior_jobs(Path(runs_root), rows)
    details = []
    for row in rows:
        job = str(row["job"])
        if row.get("records", 0) == 0:
            matches = [root / job / "acceptance.json" for root in empty_roots]
            match = next((path for path in matches if path.is_file()), None)
            if match is None:
                details.append({"job": job, "records": 0, "status": "unexecuted", "reason": "source_empty_receipt_missing"})
                continue
            acceptance, error = _acceptance(match, version)
            if error:
                details.append({"job": job, "records": 0, "status": "technical_failed", "reason": error, "acceptance": str(match)})
            elif (acceptance.get("state") == "source_empty" and acceptance.get("cumulative_requests") == 0
                  and file_sha256(match.parent/'assessment/manifest.json') == row['source_manifest_sha256']
                  and load(match.parent/'assessment/implementation-manifest.json') == dict(mode='source_empty',files=empty_files)):
                details.append({"job": job, "records": 0, "status": "source_empty", "requests": 0, "acceptance": str(match)})
            else:
                details.append({"job": job, "records": 0, "status": "technical_failed", "reason": "invalid_source_empty_receipt", "acceptance": str(match)})
            continue

        candidates = _run_candidates(runs_root, job, variant)
        if not candidates:
            details.append(dict(job=job, records=row['records'], status='unexecuted',
                                prior_execution_detected=job in seen))
            continue
        directory = None
        used = 0
        last_reason = 'execution_snapshot_mismatch'
        for candidate in candidates:
            try:
                candidate_used, same = _usage(candidate, row, files)
            except (OSError, KeyError, ValueError, TypeError):
                last_reason = 'execution_ledger_unverified'
                continue
            used = candidate_used
            if same:
                directory = candidate
                break
        if directory is None:
            details.append(dict(job=job, records=row['records'], status='technical_failed',
                                reason=last_reason, other_snapshot_requests=used))
            continue
        acceptance_path = directory / "acceptance.json"
        if not acceptance_path.is_file():
            details.append(dict(job=job, records=row['records'], status='technical_pending', requests=used))
            continue
        acceptance, error = _acceptance(acceptance_path, version)
        if error:
            details.append({"job": job, "records": row.get("records"), "status": "technical_failed", "reason": error, "acceptance": str(acceptance_path), "requests": used})
            continue
        context, context_error = _runtime_context(directory, version, runtime_source_root)
        if not context_error and (context.get('batch_id') != queue['batch_id'] or any(
                context.get(key) != row[key] for key in ('job','source_case_id','shadow_job_id','source_manifest_sha256'))):
            context_error = 'shadow_identity_mismatch'
        if not context_error and acceptance.get('state') in TERMINAL_ACCEPTANCE:
            requests = acceptance.get('cumulative_requests')
            if type(requests) is not int or not 0 < requests <= 100:
                context_error = 'invalid_request_budget'
            for path in directory.glob('*/run-state.json'):
                if (load(path.parent/'implementation-manifest.json')['files'] != files or
                        file_sha256(path.parent/'manifest.json') != row['source_manifest_sha256']):
                    context_error = 'execution_snapshot_mismatch'
        if context_error:
            details.append({"job": job, "records": row.get("records"), "status": "technical_failed", "reason": context_error,
                            "requests":used, "acceptance": str(acceptance_path), "runtime_context": str(directory / "shadow-job-context.json")})
            continue
        status, reasons = _technical_status(directory, acceptance)
        resolution = {}
        if (directory/'resolution-result.json').exists():
            try:
                # 只标记裁定提案，原复核分歧和正式双验结果不能由此覆盖。
                resolution['resolution_state'] = _resolution_state(directory, acceptance, used)
            except (OSError, KeyError, ValueError, TypeError, IndexError, AttributeError, RuntimeError):
                status, reasons = 'technical_failed', ['invalid_resolution_receipt']
        elif acceptance.get('cumulative_requests') != used:
            status, reasons = 'technical_failed', ['acceptance_ledger_mismatch']
        details.append({
            "job": job,
            "records": row.get("records"),
            "status": status,
            "semantic_state": acceptance.get("state"),
            **resolution,
            "requests": used,
            "reasons": reasons,
            "acceptance": str(acceptance_path),
        })

    counts = {name: sum(item["status"] == name for item in details) for name in (
        "source_empty", "technical_completed_semantic_completed", "technical_completed_semantic_needs_review",
        "technical_failed", "technical_pending", "unexecuted")}
    nonempty = [item for item in details if item["records"]]
    completed = [item for item in nonempty if item["status"].startswith("technical_completed_")]
    return {
        "schema_version": 1,
        "version": version,
        "batch_id": queue.get("batch_id"),
        "runtime_source_root": queue.get("runtime_source_root"),
        "variant": variant,
        "implementation_sha256": digest(files),
        "queue_sha256": file_sha256(queue_path),
        "runtime_repair": queue.get("repair"),
        "queue_path": str(Path(queue_path).resolve()),
        "source_empty_roots": [str(root) for root in empty_roots],
        "rows": len(rows),
        "source_empty_total": sum(row.get("records", 0) == 0 for row in rows),
        "source_empty_completed": counts["source_empty"],
        "nonempty_total": len(nonempty),
        "nonempty_completed": len(completed),
        "technical_completed": len(completed),
        "semantic_completed": counts["technical_completed_semantic_completed"],
        "needs_review": counts["technical_completed_semantic_needs_review"],
        "technical_failed": counts["technical_failed"],
        "technical_pending": counts["technical_pending"],
        "unexecuted": counts["unexecuted"],
        "unexecuted_with_prior_history": [item['job'] for item in nonempty if item.get('prior_execution_detected')],
        "model_requests": sum(item.get("requests") or 0 for item in details),
        "other_snapshot_requests": sum(item.get('other_snapshot_requests', 0) for item in details),
        "unverified_ledgers": sum(item.get('reason') == 'execution_ledger_unverified' for item in details),
        "production_touched": False,
        "production_import_allowed": False,
        "details": details,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--queue", type=Path, required=True)
    parser.add_argument("--runs-root", type=Path, required=True)
    parser.add_argument("--source-empty-root", type=Path, action="append", default=[])
    parser.add_argument("--variant", default="repaired-h", choices=("repaired-b", "repaired-c", "repaired-d", "repaired-e", "repaired-f", "repaired-g", "repaired-h", "repaired-h2", "repaired-h3"))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = aggregate(args.queue, args.runs_root, args.source_empty_root, variant=args.variant)
    save(args.output, result)
    print(json.dumps({key: result[key] for key in (
        "rows", "source_empty_completed", "nonempty_total", "nonempty_completed", "needs_review",
        "technical_failed", "unexecuted", "model_requests", "other_snapshot_requests", "unverified_ledgers")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
