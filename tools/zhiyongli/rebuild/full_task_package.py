"""为完整周期建立可分页、可核验的 Pi 任务分析包。

任务包保留周期内全部来源记录，只按请求边界拆成多个 Pi 可读取分片。
分片不是任务；所有分片事实完成后，再由 task_groups 合并连续目标。
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from .evidence import Evidence
from .inventory import save
from .source_sharding import plan as plan_source_shards, read_plan
from .timeline import digest


VERSION = "zhiyongli-full-task-package-20261129.1"


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def prepare(scope, output, *, max_chars=80_000, max_inputs=16):
    """冻结完整任务包；已有目录不能隐式覆盖。"""
    scope = Path(scope).resolve()
    output = Path(output).resolve()
    if output.exists():
        raise ValueError("完整任务包已存在，不能隐式覆盖")
    evidence = Evidence(scope)
    try:
        if not evidence.manifest.get("period"):
            raise ValueError("完整任务包必须绑定明确周期")
        output.mkdir(parents=True, exist_ok=False, mode=0o700)
        shard_root = output / "input-shards-v2"
        plan = plan_source_shards(scope, shard_root, max_chars=max_chars,
                                  max_groups=max_inputs, capacity_basis="candidate_inputs")
        plan_path = shard_root / "shard-plan.json"
        parent_ids = set(evidence.allowed)
        seen = set()
        shards = []
        for row in plan["shards"]:
            shard = Path(row["directory"])
            shard_manifest = json.loads((shard / "manifest.json").read_text())
            ids = {item["event_id"] for item in shard_manifest["records"]}
            if not ids or ids & seen or not ids <= parent_ids:
                raise ValueError("完整任务包分片越界或重叠")
            seen |= ids
            metadata = dict(row, source_manifest_sha256=_sha(shard / "manifest.json"),
                            parent_case_id=evidence.manifest["case_id"],
                            parent_records=len(evidence.allowed),
                            parent_candidate_inputs=None)
            save(shard / "task-package-shard.json", metadata)
            shards.append(metadata)
        if seen != parent_ids:
            raise ValueError("完整任务包没有覆盖周期内全部来源记录")
        candidate_inputs = sum(int(row.get("candidate_inputs", 0)) for row in shards)
        value = dict(
            version=VERSION,
            case_id=evidence.manifest["case_id"],
            period=evidence.manifest["period"],
            source_manifest_sha256=_sha(scope / "manifest.json"),
            source_records=len(parent_ids),
            candidate_inputs=candidate_inputs,
            shard_plan=str(plan_path),
            shard_plan_sha256=plan["sha256"],
            limits=dict(max_chars=max_chars, max_inputs=max_inputs),
            coverage=dict(records=len(seen), shards=len(shards),
                          all_records=True, all_requests=True,
                          limitation="全量来源按请求边界分片；分片不等于任务，连续目标由Pi事实结果和任务归并阶段恢复。"),
            shards=shards,
        )
        value["sha256"] = digest(value)
        save(output / "task-package.json", value)
        save(output / "task-package-sha.json", dict(sha256=value["sha256"]))
        return value
    finally:
        evidence.close()


def read(directory):
    directory = Path(directory)
    value = json.loads((directory / "task-package.json").read_text())
    expected = json.loads((directory / "task-package-sha.json").read_text())["sha256"]
    if value.get("sha256") != expected or digest({key: item for key, item in value.items() if key != "sha256"}) != expected:
        raise ValueError("完整任务包摘要不符")
    plan = read_plan(Path(value["shard_plan"]))
    if plan["sha256"] != value["shard_plan_sha256"]:
        raise ValueError("完整任务包分片计划摘要不符")
    return value


__all__ = ["VERSION", "prepare", "read"]
