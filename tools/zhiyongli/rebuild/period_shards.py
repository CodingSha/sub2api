"""把多个周期事实分片装配成有界的整周综合输入。

分片的分项判断只代表各自观察窗口，不能直接相加或平均成周分。本模块只
负责校验来源身份、去重主归并装配综合材料，输出显式 data_pending 的候选；
最终四维判断仍须由周期合同在综合阶段完成。
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Iterable

from .inventory import save
from .synthesis_source import bind_sources
from .timeline import digest


VERSION = "zhiyongli-period-shard-synthesis-20261128.2"
SUPPORTED_PERIOD_PREFIX = "zhiyongli-period-review-"
DIMENSIONS = ("P", "M", "J", "E")


def _read_candidate(value: Path | str) -> tuple[str, dict]:
    path = Path(value)
    if path.is_dir():
        path = path / "submitted.json"
    if not path.exists():
        raise ValueError(f"分片候选不存在: {path}")
    try:
        candidate = json.loads(path.read_text())
    except json.JSONDecodeError as error:
        raise ValueError(f"分片候选不是有效 JSON: {path}") from error
    if not isinstance(candidate, dict) or not isinstance(candidate.get("version"), str):
        raise ValueError(f"分片候选结构无效: {path}")
    if not candidate["version"].startswith(SUPPORTED_PERIOD_PREFIX):
        raise ValueError(f"不支持的周期候选版本: {candidate.get('version')}")
    if not isinstance(candidate.get("period"), dict):
        raise ValueError(f"分片缺少周期范围: {path}")
    if not isinstance(candidate.get("items"), list) or not isinstance(candidate.get("behaviors"), list):
        raise ValueError(f"分片缺少 items/behaviors: {path}")
    return path.parent.name, candidate


def _item_codes(candidate: dict) -> set[str]:
    codes = set()
    for row in candidate["items"]:
        code = row.get("item_code")
        if not isinstance(code, str) or not re.fullmatch(r"[PMJE][1-9][0-9]*", code) or code in codes:
            raise ValueError("分片含有重复或非法分项编号")
        codes.add(code)
    return codes


def _behavior_key(row: dict, proofs: dict, namespace: str) -> tuple:
    task_id = row.get("task_id")
    item_code = row.get("item_code")
    behavior = row.get("behavior")
    if not all(isinstance(value, str) for value in (task_id, item_code, behavior)):
        raise ValueError("分片行为缺少 task_id/item_code/behavior")
    # task_id只在分片内有效；相同文字不证明跨分片为同一决定。
    refs = row.get('support', [])
    resolved = [proofs.get(digest(ref)) for ref in refs]
    if not refs or any(not proof or 'quote' not in proof for proof in resolved):
        return namespace, row['id']
    pointers = sorted((proof['event_id'], proof['body_sha256'], proof['start'], proof['end']) for proof in resolved)
    return item_code, " ".join(behavior.split()), tuple(pointers)


def _period_identity(period: dict) -> dict:
    """分片可带本地 shard_id，但周起止和规则范围必须一致。"""
    return {key: value for key, value in period.items() if key != "shard_id"}


def _copy_item(row: dict, shard_id: str) -> dict:
    """保留分片判断作为观察，不把它提升为整周判断。"""
    return {
        "shard_id": shard_id,
        "item_code": row["item_code"],
        "state": row.get("state"),
        "candidate_score": row.get("score"),
        "necessary_gap": row.get("necessary_gap"),
        "blocking": row.get("blocking"),
        "summary": row.get("summary", ""),
        "band_reason": row.get("band_reason", ""),
        "adjacent_band_reason": row.get("adjacent_band_reason"),
        "behavior_ids": list(row.get("behavior_ids", [])),
        "linked_items": list(row.get("linked_items", [])),
        "limitations": list(row.get("limitations", [])),
    }


def build_synthesis_packet(
    shards: Iterable[Path | str],
    *,
    parent_scope: Path | str,
    shard_plan: Path | str,
    source_complete: bool,
    output: Path | str | None = None,
) -> dict:
    """装配分片综合包；不计算周总分。

    ``source_complete`` 是整周来源是否封口的事实声明。任何分片处于
    data_pending/needs_review，综合包都会保留阻断状态，不能绕过周评资格。
    """
    if type(source_complete) is not bool:
        raise ValueError("source_complete 必须是布尔值")
    entries = list(shards)
    if not entries:
        raise ValueError("至少需要一个周期分片")

    loaded = [_read_candidate(path) for path in entries]
    binding, bound_sources, citation_proofs = bind_sources(
        entries, parent_scope, shard_plan, source_complete=source_complete)
    _, first = loaded[0]
    period_identity = _period_identity(first["period"])
    period = dict(period_identity)
    rule_id = first.get("rule_id")
    rule_sha256 = first.get("rule_sha256")
    source_case_ids = []
    expected = _item_codes(first)
    if not expected:
        raise ValueError("分片没有可识别的 PMJE 分项")

    observations = {code: [] for code in sorted(expected)}
    behaviors = []
    behavior_signatures: dict[tuple, str] = {}
    duplicate_ids: list[str] = []
    limitations: list[str] = []
    source_rows = []
    blocking = not source_complete

    for index, (candidate_id, candidate) in enumerate(loaded, 1):
        shard_id = f"s{index}:{candidate_id}"
        if digest(candidate) != bound_sources[index-1]['candidate_sha256']:
            raise ValueError('来源绑定期间分片候选发生变化')
        if _period_identity(candidate.get("period", {})) != period_identity:
            raise ValueError("所有分片必须属于同一评审周期")
        if candidate.get("rule_id") != rule_id or candidate.get("rule_sha256") != rule_sha256:
            raise ValueError("所有分片必须使用同一冻结规则")
        if isinstance(candidate.get("case_id"), str) and candidate["case_id"]:
            source_case_ids.append(candidate["case_id"])
        codes = _item_codes(candidate)
        if codes != expected:
            raise ValueError(f"分片分项集合不一致: {shard_id}")
        calc = candidate.get("calculation") or {}
        if calc.get("status") in {"data_pending", "needs_review"}:
            blocking = True
        if any(row.get("blocking") for row in candidate["items"]):
            blocking = True
        if candidate.get("limitations"):
            limitations.extend(f"{shard_id}: {note}" for note in candidate["limitations"])
        for row in candidate["items"]:
            observations[row["item_code"]].append(_copy_item(row, shard_id))
        for row in candidate["behaviors"]:
            original_id = row.get("id")
            if not isinstance(original_id, str) or not original_id:
                raise ValueError(f"{shard_id} 含有无效行为 ID")
            key = _behavior_key(row, citation_proofs[index-1], shard_id)
            behavior_id = f"{shard_id}:{original_id}"
            duplicate_of = behavior_signatures.get(key)
            if duplicate_of is not None:
                duplicate_ids.append(behavior_id)
            else:
                behavior_signatures[key] = behavior_id
            behaviors.append({
                "id": behavior_id,
                "source_shard": shard_id,
                "original_id": original_id,
                "duplicate_of": duplicate_of,
                "task_id": row["task_id"],
                "item_code": row["item_code"],
                "fact_ids": list(row.get("fact_ids", [])),
                "effect": row.get("effect"),
                "behavior": row["behavior"],
                "reason": row.get("reason"),
                "responsibility": row.get("responsibility"),
                "evidence_stage": row.get("evidence_stage"),
                "limitations": list(row.get("limitations", [])),
            })
        source_rows.append({
            **bound_sources[index-1],
            "shard_id": shard_id,
            "source_case_id": candidate.get("case_id"),
            "candidate_version": candidate["version"],
            "candidate_sha256": digest(candidate),
            "publication": candidate.get("publication"),
            "calculation_status": calc.get("status"),
            "items": len(candidate["items"]),
            "behaviors": len(candidate["behaviors"]),
        })

    if duplicate_ids:
        limitations.append("存在跨分片相同目标/相同行为，综合阶段必须只保留一个主归并，其余只能进入 linked_items。")
    limitations.append("分片分项分数仅作为观察输入，未直接相加或平均；必须完成整周综合判断后才可算四维与总分。")
    if blocking:
        limitations.append("来源未封口或至少一个分片存在技术/语义待处理，综合结果保留 data_pending，不能发布周总分。")

    case_id = digest({"period": period, "source_case_ids": sorted(set(source_case_ids))})
    packet = {
        "version": VERSION,
        "case_id": case_id,
        "period": period,
        "rule_id": rule_id,
        "rule_sha256": rule_sha256,
        "status": "data_pending",
        "publication": "research_candidate",
        "requires_full_period_synthesis": True,
        "calculation": {
            "status": "data_pending",
            "exact": None,
            "score": None,
            "rating": None,
            "dimensions": [
                {"code": code, "exact": None, "score": None, "scored_items": 0, "necessary_gap": False}
                for code in DIMENSIONS
            ],
        },
        "coverage": {
            "shard_count": len(source_rows),
            "source_complete": source_complete,
            "blocking": blocking,
            "duplicate_behavior_count": len(duplicate_ids),
            "behavior_count": len(behaviors),
            "planned_shards": binding['planned_shards'],
            "missing_shard_ids": binding['missing_shard_ids'],
            "frozen_records": binding['frozen_records'],
            "candidate_records": binding['candidate_records'],
            "unprocessed_records": binding['unprocessed_records'],
        },
        "source_binding": binding,
        "sources": source_rows,
        "observations": observations,
        "behaviors": behaviors,
        "limitations": limitations,
    }
    packet["sha256"] = digest(packet)
    if output is not None:
        save(Path(output), packet)
    return packet


def validate_synthesis_packet(packet: dict) -> None:
    """阻断把综合包伪装成已评分周期。"""
    if packet.get("version") != VERSION:
        raise ValueError("综合包版本不符")
    if packet.get('sha256') != digest({key:value for key,value in packet.items() if key!='sha256'}):
        raise ValueError('综合包签名不符')
    if packet.get("status") != "data_pending" or packet.get("publication") != "research_candidate":
        raise ValueError("分片综合包必须保留 data_pending/research_candidate")
    if packet.get("requires_full_period_synthesis") is not True:
        raise ValueError("综合包缺少整周综合门禁")
    calculation = packet.get("calculation") or {}
    if calculation.get("status") != "data_pending" or any(calculation.get(key) is not None for key in ('score','exact','rating')):
        raise ValueError("综合包不能携带整周数值")
    if any(row.get("score") is not None or row.get('exact') is not None for row in calculation.get("dimensions", [])):
        raise ValueError("综合包维度不能携带整周分数")
    if not isinstance(packet.get("sources"), list) or not packet["sources"]:
        raise ValueError("综合包缺少分片来源")
    if not isinstance(packet.get("observations"), dict) or not isinstance(packet.get("behaviors"), list):
        raise ValueError("综合包缺少分片观察材料")
    binding = packet.get('source_binding') or {}
    sources = packet['sources']
    if (not binding.get('user_id') or binding.get('period') != packet['period']
            or binding.get('submitted_shards') != len(sources)
            or len({row.get('source_shard_id') for row in sources}) != len(sources)
            or any(row.get('user_id') != binding['user_id'] for row in sources)
            or packet['coverage'].get('missing_shard_ids') != binding.get('missing_shard_ids')):
        raise ValueError('综合包人员、来源计划或覆盖绑定不符')


__all__ = ["VERSION", "build_synthesis_packet", "validate_synthesis_packet"]


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-complete", action="store_true")
    parser.add_argument("--parent-scope", type=Path, required=True)
    parser.add_argument("--shard-plan", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("shards", nargs="+", type=Path)
    args = parser.parse_args()
    result = build_synthesis_packet(args.shards, parent_scope=args.parent_scope, shard_plan=args.shard_plan,
                                    source_complete=args.source_complete, output=args.output)
    print(json.dumps({
        "version": result["version"],
        "status": result["status"],
        "output": str(args.output),
        "shards": result["coverage"]["shard_count"],
        "behaviors": result["coverage"]["behavior_count"],
        "score": result["calculation"]["score"],
    }, ensure_ascii=False))
