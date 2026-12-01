"""把已完成事实分片装配成周期分片输入；周期分片不生成正式周分。"""

from __future__ import annotations

import copy
import json
from pathlib import Path

from .inventory import save
from .timeline import digest


VERSION = "zhiyongli-period-shard-20261129.1"


def prepare_scope(parent_period_scope, fact_scope, output):
    """用事实分片的记录建立带完整周期边界的周期分片冻结范围。"""
    parent = json.loads((Path(parent_period_scope) / "manifest.json").read_text())
    fact = json.loads((Path(fact_scope) / "manifest.json").read_text())
    if parent.get("timeline") != fact.get("timeline") or str(parent.get("user_id")) != str(fact.get("user_id")):
        raise ValueError("周期与事实分片来源身份不符")
    if parent.get('interaction_policy') != fact.get('interaction_policy'):
        raise ValueError('周期与事实分片的人机问答来源合同不一致')
    parent_records={digest(row) for row in parent.get('records',[])}
    fact_records=[digest(row) for row in fact.get('records',[])]
    if (not parent.get('period') or not fact_records or len(set(fact_records))!=len(fact_records)
            or not set(fact_records)<=parent_records
            or fact.get('period') is not None and fact['period']!=parent['period']):
        raise ValueError('事实分片不属于父周期的冻结来源或包含重复事件')
    target = Path(output)
    if target.exists():
        raise ValueError("周期分片目录已存在，不能隐式覆盖")
    manifest = copy.deepcopy(parent)
    manifest["records"] = copy.deepcopy(fact["records"])
    manifest["session_id"] = None
    manifest["limitation"] = "周期分片只覆盖本事实分片的冻结请求；source_complete=false，不代表整周来源封口。"
    manifest["case_id"] = digest({key: value for key, value in manifest.items() if key != "case_id"})
    target.mkdir(parents=True, exist_ok=False, mode=0o700)
    save(target / "manifest.json", manifest)
    save(target / "period-shard.json", dict(version=VERSION, parent_scope=str(Path(parent_period_scope).resolve()),
                                              fact_scope=str(Path(fact_scope).resolve()),
                                              case_id=manifest["case_id"], fact_records=len(manifest["records"]),
                                              source_complete=False,
                                              limitation="周期分片观察材料；不能直接算周分或月分。"))
    return manifest


__all__ = ["VERSION", "prepare_scope"]
