"""对来源覆盖和月度资格门槛做可复跑审查；不把来源数量当作任务或成绩。"""
import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path


VERSION = "zhiyongli-rule-audit-20261128.1"


def _positive_int(value, label):
    if type(value) is not int or value < 0:
        raise ValueError(label + "必须是非负整数")
    return value


def audit_presence(value, *, required_complete_weeks=3):
    if not isinstance(value, dict) or not isinstance(value.get("users"), list):
        raise ValueError("来源周存在性格式不符")
    if type(required_complete_weeks) is not int or required_complete_weeks <= 0:
        raise ValueError("正式周门槛必须是正整数")
    rows = []
    for user in value["users"]:
        user_id = str(user.get("user_id", ""))
        if not user_id:
            raise ValueError("来源周存在性缺少用户编号")
        complete = _positive_int(user.get("complete_november_source_weeks"), "完整周数量")
        observed = _positive_int(user.get("observed_source_weeks"), "观察周数量")
        if complete > observed:
            raise ValueError("完整周数量不能超过观察周数量")
        weeks = user.get("weeks")
        if not isinstance(weeks, list) or len(weeks) != observed:
            raise ValueError("观察周数量与周明细不一致")
        rows.append({
            "user_id": user_id,
            "complete_november_source_weeks": complete,
            "observed_source_weeks": observed,
            "meets_formal_week_gate": complete >= required_complete_weeks,
            "requests": sum(_positive_int(row.get("requests"), "周请求数") for row in weeks),
        })
    counts = Counter(row["complete_november_source_weeks"] for row in rows)
    eligible = sum(row["meets_formal_week_gate"] for row in rows)
    return {
        "required_complete_weeks": required_complete_weeks,
        "users": sorted(rows, key=lambda row: row["user_id"]),
        "user_count": len(rows),
        "complete_week_distribution": {str(key): counts[key] for key in sorted(counts)},
        "source_coverage_upper_bound": {
            "users_meeting_gate": eligible,
            "users_below_gate": len(rows) - eligible,
            "share_meeting_gate": eligible / len(rows) if rows else 0,
            "interpretation": "仅为来源存在性上界；不证明四维均有依据，也不证明本人能力或评分资格。",
        },
    }


def audit_partitions(value):
    if not isinstance(value, dict) or not isinstance(value.get("partitions"), list):
        raise ValueError("来源分区格式不符")
    limits = value.get("limits") or {}
    for key in ("max_candidate_inputs", "max_candidate_chars", "max_requests"):
        if type(limits.get(key)) is not int or limits[key] <= 0:
            raise ValueError("来源分区缺少有效容量边界：" + key)
    grouped = defaultdict(lambda: {"partitions": 0, "requests": 0, "candidate_inputs": 0,
                                   "candidate_chars": 0, "oversized_partitions": 0})
    for partition in value["partitions"]:
        user_id = str(partition.get("user_id", ""))
        week_start = str(partition.get("week_start", ""))
        if not user_id or not week_start:
            raise ValueError("来源分区缺少用户或周期")
        requests = partition.get("requests")
        if not isinstance(requests, list):
            raise ValueError("来源分区请求明细格式不符")
        key = (user_id, week_start)
        row = grouped[key]
        row["partitions"] += 1
        row["requests"] += len(requests)
        row["candidate_inputs"] += _positive_int(partition.get("candidate_inputs"), "候选输入数")
        row["candidate_chars"] += _positive_int(partition.get("candidate_chars"), "候选字符数")
        row["oversized_partitions"] += int(bool(partition.get("oversized_input")))
    rows = [dict(user_id=key[0], week_start=key[1], **value) for key, value in grouped.items()]
    rows.sort(key=lambda row: (-row["candidate_chars"], row["user_id"], row["week_start"]))
    return {
        "partition_count": len(value["partitions"]),
        "week_user_count": len(rows),
        "limits": limits,
        "week_users": rows,
        "top_by_candidate_chars": rows[:10],
        "interpretation": "来源分区用于有界取证和容量规划，不是任务、评分次数或本人行为。",
    }


def build(presence_path, partitions_path, *, required_complete_weeks=3):
    presence = json.loads(Path(presence_path).read_text())
    partitions = json.loads(Path(partitions_path).read_text())
    coverage = audit_presence(presence, required_complete_weeks=required_complete_weeks)
    load = audit_partitions(partitions)
    return {
        "version": VERSION,
        "source": {"presence": str(Path(presence_path)), "partitions": str(Path(partitions_path))},
        "coverage": coverage,
        "load": load,
        "rule_review": [
            {
                "rule": "四维均有可评本人依据才生成周总分",
                "judgment": "保留为候选规则",
                "reason": "来源存在性不能证明任何维度已有本人依据；缺维补零会把观察不足变成低分。",
            },
            {
                "rule": "至少三个正式周才生成月总分和评级",
                "judgment": "原门槛暂留作比较基线，合理性尚待验证",
                "reason": "本批来源存在性上界为 %d/%d 人满足门槛；该比例仅揭示门槛影响，不能证明三个正式周的必要性。须比较整月各维实际依据和跨期稳定性；不满足者显示观察报告，不补零或降档。"
                % (coverage["source_coverage_upper_bound"]["users_meeting_gate"], coverage["user_count"]),
            },
            {
                "rule": "来源分区不计为任务或评分次数",
                "judgment": "必须保留",
                "reason": "本批有 %d 个分区，最大周用户来源规模为 %d 个分区；分区数量受采集和容量边界影响。"
                % (load["partition_count"], load["top_by_candidate_chars"][0]["partitions"] if load["top_by_candidate_chars"] else 0),
            },
        ],
        "limitations": [
            "本审查没有调用评审模型，不能替代四维语义质量和评分公平性验证。",
            "完整周数量按来源时间存在性计算，不能证明该周四维均可评，也不能证明来源属于本人。",
            "候选字符和分区规模只用于容量规划，不能直接推导评审请求数或最终耗时。",
        ],
    }


def markdown(value):
    coverage = value["coverage"]
    bound = coverage["source_coverage_upper_bound"]
    lines = [
        "# 智用力规则合理性审查（2026-11-28）",
        "",
        "状态：研究审查，不修改生产规则、历史成绩或正式评级。",
        "",
        "## 结论",
        "",
        f"按来源存在性上界，{bound['users_meeting_gate']}/{coverage['user_count']} 人具备至少 {coverage['required_complete_weeks']} 个完整自然周，{bound['users_below_gate']} 人不足。这个结果只决定是否有机会满足月度测量门槛，不代表用户能力、活跃度或评分高低。",
        "",
        "周评继续要求 PMJE 四维都有可评本人依据才形成总分；缺维显示观察不足，不能补零、转移权重或自动降档。月度不足正式周的用户保留来源覆盖、可评维度和未满足资格原因，不能生成月总分和评级。",
        "",
        "## 来源覆盖上界",
        "",
        "| 完整自然周数 | 人数 |",
        "| ---: | ---: |",
    ]
    for key, count in coverage["complete_week_distribution"].items():
        lines.append(f"| {key} | {count} |")
    lines.extend([
        "",
        "## 规则审查决定",
        "",
        "| 规则 | 当前判断 | 原因 |",
        "| --- | --- | --- |",
    ])
    for row in value["rule_review"]:
        lines.append(f"| {row['rule']} | {row['judgment']} | {row['reason']} |")
    lines.extend([
        "",
        "## 容量提示",
        "",
        f"来源预检包含 {value['load']['partition_count']} 个分区、{value['load']['week_user_count']} 个周-用户范围。分区是有界取证单元，不是任务或评分次数。最大周-用户范围为 {value['load']['top_by_candidate_chars'][0]['user_id']} / {value['load']['top_by_candidate_chars'][0]['week_start']}，共有 {value['load']['top_by_candidate_chars'][0]['partitions']} 个分区、{value['load']['top_by_candidate_chars'][0]['candidate_chars']} 个候选字符；这只用于排队和容量规划，不能直接换算最终模型耗时。" if value['load']['top_by_candidate_chars'] else "没有可用的来源分区容量数据。",
        "",
        "## 尚未证明",
        "",
        *[f"- {note}" for note in value["limitations"]],
    ])
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--presence", type=Path, required=True)
    parser.add_argument("--partitions", type=Path, required=True)
    parser.add_argument("--json-output", type=Path, required=True)
    parser.add_argument("--markdown-output", type=Path, required=True)
    args = parser.parse_args()
    value = build(args.presence, args.partitions)
    args.json_output.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")
    args.markdown_output.write_text(markdown(value))
    print(json.dumps({"version": VERSION, "users": value["coverage"]["user_count"],
                      "formal_week_gate_upper_bound": value["coverage"]["source_coverage_upper_bound"]},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
