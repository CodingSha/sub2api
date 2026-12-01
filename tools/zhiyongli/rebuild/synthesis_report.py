"""将多个分片阅读报告装配为可展示的整周待完成报告。

这里仅合并过程与引用，不把分片分项分数提升为整周分数。整周报告保持
``data_pending``，由后续周期综合阶段重新登记唯一主归并和四维判断。
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Iterable

from .period_shards import VERSION as SHARD_VERSION, validate_synthesis_packet
from .timeline import digest


VERSION = "zhiyongli-process-report-20261128.2"
DIMENSION_NAMES = {"P": "提示词质量", "M": "任务驾驭度", "J": "判断核验", "E": "使用效率"}


def _period_identity(period: dict) -> dict:
    """综合报告去掉分片本地编号后比较核心周期范围。"""
    return {key: value for key, value in period.items() if key != "shard_id"}


def _remap_behavior(behavior, task_map, fact_map, citation_map, shard_id):
    result = dict(behavior)
    result["id"] = f"{shard_id}:{behavior['id']}"
    if behavior.get("task_id") in task_map:
        result["task_id"] = task_map[behavior["task_id"]]
    def fact_id(value):
        return fact_map.get(f"{behavior.get('task_id')}:{value}", fact_map.get(value, f"{shard_id}:{value}"))
    for field in ("fact_ids", "context_fact_ids", "counter_fact_ids"):
        if field in result and result[field] is not None:
            result[field] = [fact_id(fact) for fact in result[field]]
    if 'focuses' in result:
        result['focuses']=[dict(focus,fact_id=fact_id(focus['fact_id'])) for focus in result['focuses']]
    for field in ("support", "counter"):
        if field in result and result[field] is not None:
            result[field] = [citation_map.get(ref, f"{shard_id}:{ref}") for ref in result[field]]
    if result.get("responsibility"):
        result["responsibility"] = dict(result["responsibility"])
        result["responsibility"]["refs"] = [citation_map.get(ref, f"{shard_id}:{ref}") for ref in result["responsibility"].get("refs", [])]
        if 'fact_ids' in result['responsibility']:
            result['responsibility']['fact_ids'] = [fact_id(fact) for fact in result['responsibility']['fact_ids']]
    result["source_shard"] = shard_id
    return result


def _remap_tasks(tasks, citations, shard_id):
    task_map = {task["id"]: f"{shard_id}:{task['id']}" for task in tasks}
    fact_map = dict(task_map)
    counts = Counter(fact.get('id') for task in tasks for fact in task.get('process', []))
    for task in tasks:
        fact_map[f"{task['id']}:outcome"]=f"{task_map[task['id']]}:outcome"
        for fact in task.get("process", []):
            if fact.get("id"):
                old = fact['id']
                qualified = old if old.startswith(task['id']+':') else f"{task['id']}:{old}"
                new = f"{shard_id}:{qualified}"
                fact_map[f"{task['id']}:{old}"] = new
                if counts[old] == 1:
                    fact_map[old] = new
    citation_map = {key: f"{shard_id}:{key}" for key in citations}
    result = []
    for task in tasks:
        row = dict(task)
        row["id"] = task_map[task["id"]]
        row["goal_refs"] = [citation_map.get(ref, f"{shard_id}:{ref}") for ref in task.get("goal_refs", [])]
        row["outcome_refs"] = [citation_map.get(ref, f"{shard_id}:{ref}") for ref in task.get("outcome_refs", [])]
        process = []
        for fact in task.get("process", []):
            fact = dict(fact)
            old_fact = fact.get("id")
            if old_fact:
                fact["id"] = fact_map[f"{task['id']}:{old_fact}"]
            fact["refs"] = [citation_map.get(ref, f"{shard_id}:{ref}") for ref in fact.get("refs", [])]
            process.append(fact)
        row["process"] = process
        result.append(row)
    # 只改引用编号；原句、上下文和来源证明中的相同文字不得被替换。
    remapped_citations = {f"{shard_id}:{key}": dict(value,id=f"{shard_id}:{key}") for key, value in citations.items()}
    return result, remapped_citations, task_map, fact_map, citation_map


def merge_reports(reports: Iterable[dict], synthesis_packet: dict) -> dict:
    """合并分片报告为页面可读的整周候选，整周算分始终为空。"""
    validate_synthesis_packet(synthesis_packet)
    reports = list(reports)
    if not reports:
        raise ValueError("至少需要一个分片阅读报告")
    sources = synthesis_packet['sources']
    binding = synthesis_packet['source_binding']
    keyed = {}
    for report in reports:
        source = report.get('source') or {}
        key = (source.get('case_id'), source.get('candidate_sha256'))
        if key in keyed:
            raise ValueError('阅读报告候选重复')
        if (str(source.get('user_id')) != binding['user_id']
                or report.get('model') != 'deepseek-v4.1-flash-local'
                or report.get('sha256') != digest({k:v for k,v in report.items() if k!='sha256'})):
            raise ValueError('阅读报告人员、模型或签名与综合来源不符')
        keyed[key] = report
    if set(keyed) != {(row['source_case_id'],row['candidate_sha256']) for row in sources}:
        raise ValueError('阅读报告未与综合包全部候选逐份对应')
    reports = [keyed[(row['source_case_id'],row['candidate_sha256'])] for row in sources]
    first = reports[0]
    period = first.get("period")
    rule = first.get("rule")
    if not isinstance(period, dict) or not isinstance(rule, dict):
        raise ValueError("分片报告缺少周期或规则")
    if (rule.get("rule_id") != synthesis_packet.get("rule_id")
            or rule.get('sha256') != synthesis_packet.get('rule_sha256')
            or _period_identity(period) != _period_identity(synthesis_packet['period'])):
        raise ValueError("分片报告与综合包规则不一致")
    period_identity = _period_identity(period)
    period = dict(period_identity)
    tasks = []
    citations = {}
    assessments = {item["item_code"]: [] for item in rule.get("items", [])}
    source_rows = []
    quality_issues = []
    fact_constraints = {}
    limitations = list(synthesis_packet.get("limitations", []))
    for index, report in enumerate(reports, 1):
        expected = sources[index-1]
        if (_period_identity(report.get("period", {})) != period_identity
                or report.get("rule", {}) != rule
                or report['source'].get('implementation_manifest_sha256') != expected['implementation_manifest_sha256']):
            raise ValueError("所有分片报告必须属于同一周期和规则")
        shard_id = expected['shard_id']
        remapped, remapped_citations, task_map, fact_map, citation_map = _remap_tasks(
            report.get("tasks", []), report.get("citations", {}), shard_id)
        tasks.extend(remapped)
        citations.update(remapped_citations)
        for issue in report.get('quality_issues',[]):
            if issue['task_id'] not in task_map:raise ValueError('字段复查问题未对应本分片任务')
            quality_issues.append(dict(issue,task_id=task_map[issue['task_id']]))
        for fact_id,constraint in report.get('fact_constraints',{}).items():
            if fact_id not in fact_map:raise ValueError('事实复查约束未对应本分片事实')
            fact_constraints[fact_map[fact_id]]=constraint
        for item in report.get("items", []):
            for behavior in item.get("assessments", []):
                assessments.setdefault(item["item_code"], []).append(
                    _remap_behavior(behavior, task_map, fact_map, citation_map, shard_id))
        source_rows.append({
            "shard_id": shard_id,
            "source": report.get("source", {}),
            "calculation_status": report.get("calculation", {}).get("status"),
            "items": len(report.get("items", [])),
            "tasks": len(report.get("tasks", [])),
        })
        limitations.extend(report.get("limitations", []))

    items = []
    for definition in rule.get("items", []):
        code = definition["item_code"]
        rows = assessments.get(code, [])
        items.append({
            "item_code": code,
            "name": definition.get("name", code),
            "criterion": definition.get("criterion", ""),
            "state": "data_pending",
            "score": None,
            "summary": f"已装配 {len(rows)} 条分片观察，等待整周综合判断。",
            "band_reason": "分片分项结果只作为观察输入，不能直接相加或平均为整周分数。",
            "adjacent_band_reason": None,
            "assessments": rows,
            "linked_items": [],
            "limitations": ["整周主归、去重和四维判断尚未完成。"],
            "blocking": True,
            "necessary_gap": False,
        })
    calculation = {
        "status": "data_pending",
        "exact": None,
        "score": None,
        "rating": None,
        "dimensions": [
            {"code": code, "exact": None, "score": None, "scored_items": 0, "necessary_gap": False}
            for code in DIMENSION_NAMES
        ],
    }
    result = {
        "version": VERSION,
        "status": "research_candidate",
        "model": "deepseek-v4.1-flash-local",
        "period": period,
        "summary": "本期已完成分片过程装配，整周综合评审待完成；分片结果不直接合并为周分。",
        "calculation": calculation,
        "rule": rule,
        "items": items,
        "tasks": tasks,
        "citations": citations,
        "coverage": {
            "source_complete": synthesis_packet["coverage"]["source_complete"],
            "all_facts_ready": False,
            "frozen_records": binding['frozen_records'],
            "fact_records": binding['candidate_records'],
            "unprocessed_records": binding['unprocessed_records'],
            "planned_shards": binding['planned_shards'],
            "missing_shard_ids": binding['missing_shard_ids'],
            "shard_count": synthesis_packet["coverage"]["shard_count"],
            "duplicate_behavior_count": synthesis_packet["coverage"]["duplicate_behavior_count"],
        },
        "limitations": list(dict.fromkeys(limitations)),
        "semantic_validation": "not_independently_verified",
        "source": {"user_id": binding['user_id'], "case_id": binding['parent_case_id'],
                   "candidate_sha256": digest(synthesis_packet),
                   "implementation_manifest_sha256": first.get("source", {}).get("implementation_manifest_sha256", "")},
        "dimension_names": DIMENSION_NAMES,
        "synthesis": {"version": SHARD_VERSION, "sources": source_rows,
                       "source_plan_sha256": binding['source_plan_sha256'],
                       "requires_full_period_synthesis": True},
    }
    if quality_issues:result['quality_issues']=quality_issues
    if fact_constraints:result['fact_constraints']=fact_constraints
    result["sha256"] = digest(result)
    return result


def build_from_files(report_paths: Iterable[Path | str], synthesis_path: Path | str) -> dict:
    reports = [json.loads(Path(path).read_text()) for path in report_paths]
    packet = json.loads(Path(synthesis_path).read_text())
    return merge_reports(reports, packet)


__all__ = ["VERSION", "merge_reports", "build_from_files"]
