"""串行派发 v116 同版影子队列；不覆盖既有回执，不连接生产。"""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path


def load(path):
    return json.loads(Path(path).read_text())


def source_identity(manifest):
    # 搬迁时间线会改变 case_id，按原人、周期和逐条来源识别同一批数据。
    period = manifest['period']
    fields = [manifest['user_id'], period['start'], period['end'], manifest['records']]
    return hashlib.sha256(json.dumps(fields, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def prior_jobs(runs, rows):
    prior = set()
    ids = {r['source_case_id']: str(r['job']) for r in rows if r.get('source_case_id')}
    by_size = {}
    for row in rows:
        if row.get('records') and row.get('frozen_source'):
            by_size.setdefault(row['records'], []).append(row)
    for directory in runs.glob('*v116*'):
        if not directory.is_dir() or directory.name.startswith('cohort107-'):
            continue
        if directory.name.startswith('job-'):
            prior.add(directory.name.split('-')[1])
        for manifest in directory.rglob('manifest.json'):
            if not (manifest.parent/'run-state.json').exists() and not (manifest.parent/'execution-budget.json').exists():
                continue
            previous = load(manifest)
            if previous['case_id'] in ids:
                prior.add(ids[previous['case_id']])
                continue
            for row in by_size.get(len(previous['records']), []):
                job = str(row['job'])
                if job not in prior and source_identity(previous) == source_identity(load(Path(row['frozen_source'])/'manifest.json')):
                    prior.add(job)
    return prior


def save(path, value):
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = target.with_name("." + target.name + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n")
    os.chmod(temporary, 0o600)
    os.replace(temporary, target)


def dispatch(queue_path, root, repo, *, max_jobs=None, jobs=None, dry_run=False, variant="repaired-h"):
    queue = load(queue_path)
    if len(queue.get("rows", [])) != 107:
        raise ValueError("当前队列不是107人队列")
    requested = {str(job) for job in jobs} if jobs else None
    selected = []
    prior = []
    seen = prior_jobs(Path(root)/'linux-state/runs', queue['rows'])
    for row in queue["rows"]:
        job = str(row["job"])
        if row.get("records", 0) == 0 or (requested is not None and job not in requested):
            continue
        output = Path(root) / "linux-state/runs" / ("job-" + job + "-v116-" + variant)
        if output.exists():
            continue
        if job in seen:
            prior.append(job)
            continue
        selected.append(job)
    if max_jobs is not None:
        selected = selected[:max_jobs]
    results = []
    host = Path(repo) / "tools/zhiyongli/v116_shadow_host.py"
    for job in selected:
        row = {"job": job, "started_at": time.time(), "production_touched": False}
        command = [sys.executable, "-B", str(host), job, "--queue", str(Path(queue_path).resolve()), "--variant", variant,
                   "--root", str(Path(root).resolve()), "--repo", str(Path(repo).resolve()), '--resolve-conflicts']
        if dry_run:
            row.update(state="planned", command=command)
        else:
            completed = subprocess.run(command, cwd=repo, text=True, capture_output=True)
            row.update(state="completed" if completed.returncode == 0 else "failed",
                       returncode=completed.returncode, stdout=completed.stdout[-4000:], stderr=completed.stderr[-4000:])
        row["finished_at"] = time.time()
        results.append(row)
        if not dry_run and row["state"] == "failed":
            break
    return {
        "schema_version": 1,
        "version": queue["version"],
        "queue": str(Path(queue_path).resolve()),
        "selected": len(selected),
        "prior_jobs_require_reconciliation": prior,
        "results": results,
        "production_touched": False,
        "production_import_allowed": False,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--queue", type=Path, required=True)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--job", action="append")
    parser.add_argument("--variant", default="repaired-h", choices=("repaired-b", "repaired-c", "repaired-d", "repaired-e", "repaired-f", "repaired-g", "repaired-h"))
    parser.add_argument("--max-jobs", type=int)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error('不覆盖已有派发记录')
    value = dispatch(args.queue, args.root, args.repo, max_jobs=args.max_jobs, jobs=args.job, dry_run=args.dry_run, variant=args.variant)
    save(args.output, value)
    if any(row['state']=='failed' for row in value['results']):
        raise SystemExit(1)
    print(json.dumps({"selected": value["selected"], "output": str(args.output)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
