"""生成 16 人周/月回放的资格清单，不伪造模型分数。"""

from __future__ import annotations

import json
from pathlib import Path

from .timeline import digest


VERSION = "zhiyongli-replay-readiness-20261128.1"


def build(presence_path: Path | str, preflight_path: Path | str, *, required_complete_weeks: int = 3) -> dict:
    presence = json.loads(Path(presence_path).read_text())
    preflight = json.loads(Path(preflight_path).read_text())
    if not isinstance(presence.get("users"), list) or not isinstance(preflight.get("weekly_rows_by_user"), dict):
        raise ValueError("来源周存在性或周预检格式不符")
    if type(required_complete_weeks) is not int or required_complete_weeks <= 0:
        raise ValueError("正式周门槛必须为正整数")
    rows = []
    for user in presence["users"]:
        user_id = str(user.get("user_id", ""))
        weeks = user.get("weeks")
        if not user_id or not isinstance(weeks, list):
            raise ValueError("用户周明细缺少 user_id/weeks")
        complete = user.get("complete_november_source_weeks")
        if type(complete) is not int or complete < 0:
            raise ValueError("完整周数量无效")
        week_rows = []
        for week in weeks:
            week_start = week.get("week_start")
            requests = week.get("requests")
            if not isinstance(week_start, str) or type(requests) is not int or requests < 0:
                raise ValueError("周明细缺少有效日期或请求数")
            week_rows.append({
                "week_start": week_start,
                "source_status": "observed",
                "requests": requests,
                "model_review_status": "not_started",
                "weekly_score_status": "not_generated",
                "reason": "来源存在性已记录；尚未完成事实取证、整周综合和四维资格核验。",
            })
        source_gate = complete >= required_complete_weeks
        rows.append({
            "user_id": user_id,
            "weeks": week_rows,
            "complete_november_source_weeks": complete,
            "observed_source_weeks": user.get("observed_source_weeks"),
            "source_gate": "eligible_upper_bound" if source_gate else "insufficient_source_upper_bound",
            "monthly_score_status": "not_generated",
            "monthly_rating_status": "not_generated",
            "monthly_reason": (
                "来源存在性达到至少三个完整自然周，但仍须每个正式周完成四维本人依据和综合评审。"
                if source_gate else
                "来源存在性不足三个完整自然周，保留观察报告，不生成月总分或评级。"
            ),
        })
    rows.sort(key=lambda row: row["user_id"])
    result = {
        "version": VERSION,
        "source": {
            "presence": str(Path(presence_path)),
            "preflight": str(Path(preflight_path)),
            "presence_sha256": digest(presence),
            "preflight_sha256": digest(preflight),
        },
        "scope": preflight.get("scope", {}),
        "rules": {
            "required_complete_weeks": required_complete_weeks,
            "weekly_total_requires_all_dimensions": True,
            "monthly_total_requires_formal_weeks": required_complete_weeks,
            "missing_dimensions_contribute_zero": False,
        },
        "users": rows,
        "summary": {
            "user_count": len(rows),
            "week_user_count": sum(len(row["weeks"]) for row in rows),
            "source_gate_upper_bound": sum(row["source_gate"] == "eligible_upper_bound" for row in rows),
            "below_source_gate": sum(row["source_gate"] != "eligible_upper_bound" for row in rows),
            "observed_week_count": sum(len(row["weeks"]) for row in rows),
            "model_review_completed_week_count": 0,
            "weekly_scores_generated": 0,
            "monthly_scores_generated": 0,
            "monthly_ratings_generated": 0,
        },
        "limitations": [
            "这是来源与回放资格清单，不是周分或月分报告。",
            "来源存在性不证明本人归属、四维可评、模型语义质量或最终评级资格。",
            "所有周/月模型评审仍待执行；不以请求数、来源分区或活跃度补造评分。",
        ],
    }
    result["sha256"] = digest(result)
    return result


def markdown(value: dict) -> str:
    summary = value["summary"]
    lines = [
        "# 智用力 16 人周/月回放资格清单（2026-11）",
        "",
        "状态：来源和资格上界回放；尚未生成模型评分、月总分或评级。",
        "",
        f"共 {summary['user_count']} 人、{summary['week_user_count']} 个周-用户范围；按来源存在性上界，{summary['source_gate_upper_bound']} 人达到至少 {value['rules']['required_complete_weeks']} 个完整自然周，{summary['below_source_gate']} 人不足。",
        "",
        "| 用户 | 观察周 | 完整周 | 来源资格上界 | 月总分 | 月评级 |",
        "| --- | ---: | ---: | --- | --- | --- |",
    ]
    for row in value["users"]:
        lines.append("| %s | %s | %s | %s | 未生成 | 未生成 |" % (
            row["user_id"], len(row["weeks"]), row["complete_november_source_weeks"], row["source_gate"]))
    lines.extend([
        "",
        "## 周评状态",
        "",
        "所有周范围当前均为 `model_review_status=not_started`、`weekly_score_status=not_generated`。周总分必须等四维都有可评本人依据后才生成；缺维不补零。",
        "",
        "## 月评状态",
        "",
        "达到来源门槛只代表有机会进入正式月评。每个正式周仍需完成语义评审；不足三个正式周的用户只展示观察报告，不生成月总分或评级。",
        "",
        "## 限制",
        "",
        *[f"- {note}" for note in value["limitations"]],
        "",
    ])
    return "\n".join(lines)


__all__ = ["VERSION", "build", "markdown"]
