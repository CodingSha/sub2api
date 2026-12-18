"""从队列进度和 A-D 回执构建 v116 gate 输入；不改变任何执行状态。"""

import argparse
import json
import os
from pathlib import Path


def load(path):
    return json.loads(Path(path).read_text())


def save(path, value):
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = target.with_name("." + target.name + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n")
    os.chmod(temporary, 0o600)
    os.replace(temporary, target)


def build(queue_path, shadow_path, c_path, d_path, *, a_path=None, capacity_path=None):
    queue = load(queue_path)
    shadow = load(shadow_path)
    c = load(c_path)
    d = load(d_path)
    version = queue.get("version")
    mismatches = []
    for name, value in (("shadow", shadow), ("c", c), ("d", d)):
        candidate_version = value.get("version") or value.get("candidate_version")
        if candidate_version and candidate_version != version:
            mismatches.append(name + "_version_mismatch")
    if shadow.get("runtime_source_root") != queue.get("runtime_source_root"):
        mismatches.append("shadow_runtime_mismatch")
    if d.get("source_commit") != d.get("clean_snapshot_commit"):
        mismatches.append("d_not_clean_snapshot")
    if mismatches:
        raise ValueError(";".join(mismatches))
    capacity = load(capacity_path) if capacity_path else {
        "candidate_version": version,
        "end_to_end_verified": False,
        "full_incremental_verified": False,
        "go_or_database_verified": False,
        "source": "not_provided",
    }
    if capacity.get("candidate_version") not in (None, version):
        raise ValueError("capacity_version_mismatch")
    payload = {
        "queue": queue,
        "A": load(a_path) if a_path else {},
        "B": shadow,
        "capacity": capacity,
        "C": c,
        "D": d,
        "evidence": {
            "queue": str(Path(queue_path).resolve()),
            "shadow_progress": str(Path(shadow_path).resolve()),
            "a_receipt": str(Path(a_path).resolve()) if a_path else None,
            "capacity_receipt": str(Path(capacity_path).resolve()) if capacity_path else None,
            "c_receipt": str(Path(c_path).resolve()),
            "d_manifest": str(Path(d_path).resolve()),
            "production_touched": False,
            "production_import_allowed": False,
        },
    }
    return payload


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--queue", type=Path, required=True)
    parser.add_argument("--shadow-progress", type=Path, required=True)
    parser.add_argument("--c-receipt", type=Path, required=True)
    parser.add_argument("--d-manifest", type=Path, required=True)
    parser.add_argument("--a-receipt", type=Path)
    parser.add_argument("--capacity-receipt", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    value = build(args.queue, args.shadow_progress, args.c_receipt, args.d_manifest,
                  a_path=args.a_receipt, capacity_path=args.capacity_receipt)
    save(args.output, value)
    print(json.dumps({"candidate_version": value["queue"]["version"], "output": str(args.output)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
