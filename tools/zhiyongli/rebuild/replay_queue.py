"""把来源分区压缩成周-用户评审队列，不执行模型、不生成评分。"""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

from .timeline import digest


VERSION = "zhiyongli-replay-queue-20261128.1"


def build(partitions_path: Path | str, preflight_path: Path | str) -> dict:
    partitions = json.loads(Path(partitions_path).read_text())
    preflight = json.loads(Path(preflight_path).read_text())
    if not isinstance(partitions.get("partitions"), list):
        raise ValueError("来源分区格式不符")
    grouped = defaultdict(lambda: dict(partition_count=0, requests=0, candidate_inputs=0,
                                       candidate_chars=0, oversized_partitions=0,
                                       no_session_partitions=0))
    for partition in partitions["partitions"]:
        key = (str(partition.get("user_id")), str(partition.get("week_start")))
        if key[0] in {"None", ""} or key[1] in {"None", ""}:
            raise ValueError("来源分区缺少用户或周")
        row = grouped[key]
        row["partition_count"] += 1
        row["requests"] += len(partition.get("requests", []))
        row["candidate_inputs"] += int(partition.get("candidate_inputs", 0))
        row["candidate_chars"] += int(partition.get("candidate_chars", 0))
        row["oversized_partitions"] += int(bool(partition.get("oversized_input")))
        row["no_session_partitions"] += int(partition.get("session_id") is None)
    rows = []
    for (user_id, week_start), metrics in grouped.items():
        rows.append({
            "queue_id": digest([partitions.get("sha256"), user_id, week_start]),
            "user_id": user_id,
            "week_start": week_start,
            "state": "planned",
            "fact_phase": "not_started",
            "period_phase": "not_started",
            "weekly_score_status": "not_generated",
            "monthly_score_status": "not_generated",
            "priority": "long_tail" if metrics["candidate_chars"] >= 10_000_000 or metrics["partition_count"] >= 500 else "standard",
            **metrics,
            "limitation": "队列项由来源分区聚合而来，不是任务、行为或评分次数。",
        })
    rows.sort(key=lambda row: (-row["candidate_chars"], row["user_id"], row["week_start"]))
    for index, row in enumerate(rows, 1):
        row["rank"] = index
    expected = sum(preflight.get("weekly_rows_by_user", {}).values())
    if expected and expected != len(rows):
        raise ValueError(f"队列周-用户数量与预检不符: {len(rows)} != {expected}")
    result = {
        "version": VERSION,
        "source": {"partitions": str(Path(partitions_path)), "preflight": str(Path(preflight_path)),
                   "partitions_sha256": digest(partitions), "preflight_sha256": digest(preflight)},
        "scope": partitions.get("scope_kind"),
        "limits": partitions.get("limits", {}),
        "queue": rows,
        "summary": {
            "queue_count": len(rows),
            "partition_count": len(partitions["partitions"]),
            "long_tail_count": sum(row["priority"] == "long_tail" for row in rows),
            "planned_count": len(rows),
            "fact_completed_count": 0,
            "period_completed_count": 0,
            "weekly_scores_generated": 0,
            "monthly_scores_generated": 0,
        },
        "limitations": [
            "队列只完成来源分区聚合和容量排序，没有调用评审模型。",
            "所有事实、周期和周/月评分状态均未开始，不得把队列状态当作评审结果。",
        ],
    }
    result["sha256"] = digest(result)
    return result


def markdown(value: dict) -> str:
    summary = value["summary"]
    lines = [
        "# 智用力周评回放队列（2026-11）",
        "",
        f"共 {summary['queue_count']} 个周-用户队列项、{summary['partition_count']} 个来源分区；长尾优先项 {summary['long_tail_count']} 个。队列尚未执行模型。",
        "",
        "| 排名 | 用户 | 周开始 | 分区 | 请求 | 候选字符 | 优先级 | 事实阶段 | 周期阶段 |",
        "| ---: | --- | --- | ---: | ---: | ---: | --- | --- | --- |",
    ]
    for row in value["queue"][:100]:
        lines.append("| %s | %s | %s | %s | %s | %s | %s | %s | %s |" % (
            row["rank"], row["user_id"], row["week_start"], row["partition_count"], row["requests"],
            row["candidate_chars"], row["priority"], row["fact_phase"], row["period_phase"]))
    if len(value["queue"]) > 100:
        lines.extend(["", f"仅展示前 100 项；完整队列保存在 JSON，共 {len(value['queue'])} 项。"])
    lines.extend(["", "限制：", *[f"- {note}" for note in value["limitations"]], ""])
    return "\n".join(lines)


__all__ = ["VERSION", "build", "markdown"]
