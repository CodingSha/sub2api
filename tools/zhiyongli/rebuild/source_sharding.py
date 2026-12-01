"""把冻结周范围按请求边界拆成有界事实来源分片。

分片只改变模型阅读窗口，不改变来源身份、事件顺序或任务次数。一个请求
不会被拆到两个分片；同一会话可以跨分片，后续事实/周期层必须保留这一限制。
"""

from __future__ import annotations

from collections import OrderedDict
import hashlib
import json
from pathlib import Path
import re

from .evidence import Evidence, freeze_records
from .inventory import save
from .timeline import digest


LEGACY_VERSION = "zhiyongli-source-sharding-20261129.1"
VERSION = "zhiyongli-source-sharding-20261129.2"


def pack_groups(groups, *, max_chars=80_000, max_groups=16):
    """按请求顺序装箱；单个请求过大时独占分片并保留超限标记。"""
    if type(max_chars) is not int or max_chars <= 0 or type(max_groups) is not int or max_groups <= 0:
        raise ValueError("分片容量须为正整数")
    result = []
    current = []
    chars = 0
    for group in groups:
        if current and (len(current) >= max_groups or chars + group["chars"] > max_chars):
            result.append(dict(groups=current, chars=chars, oversized=False))
            current = []
            chars = 0
        current.append(group)
        chars += group["chars"]
        if group["chars"] > max_chars:
            result.append(dict(groups=current, chars=chars, oversized=True))
            current = []
            chars = 0
    if current:
        result.append(dict(groups=current, chars=chars, oversized=False))
    return result


def pack_inputs(groups, *, max_chars=80_000, max_inputs=16):
    """候选输入决定阅读批次；保留其后全部AI/工具上下文，不因工具正文长而独立拆片。"""
    if type(max_chars) is not int or max_chars <= 0 or type(max_inputs) is not int or max_inputs <= 0:
        raise ValueError('候选输入容量须为正整数')
    result = []; current = []; chars = inputs = total_chars = 0
    for group in groups:
        count = group['candidate_inputs']; size = group['candidate_chars']
        separated=current and group.get('segment') != current[-1].get('segment')
        if current and (separated or count and inputs and (inputs+count > max_inputs or chars+size > max_chars)):
            result.append(dict(groups=current,chars=total_chars,candidate_chars=chars,candidate_inputs=inputs,
                               oversized=chars>max_chars or inputs>max_inputs))
            current = []; chars = inputs = total_chars = 0
        current.append(group); chars += size; inputs += count; total_chars += group['chars']
    if current:
        result.append(dict(groups=current,chars=total_chars,candidate_chars=chars,candidate_inputs=inputs,
                           oversized=chars>max_chars or inputs>max_inputs))
    return result


def active_plan(scope):
    """已登记的新计划优先；旧计划及旧执行目录保留，不从半成品目录推断新计划。"""
    scope = Path(scope)
    pointer = scope/'active-source-plan.json'
    if pointer.exists():
        value = json.loads(pointer.read_text())
        if value.get('version') != VERSION or value.get('path') != 'input-shards-v2/shard-plan.json':
            raise ValueError('活动来源计划指针不符')
        path = scope/value['path']
        if read_plan(path)['sha256'] != value.get('sha256'):
            raise ValueError('活动来源计划摘要不符')
        return path
    legacy = scope/'shards-v1/shard-plan.json'
    return legacy if legacy.exists() else None


def plan(scope, output, *, max_chars=80_000, max_groups=16, capacity_basis='all_records', inherited=()):
    """为一个已冻结周范围建立不可覆盖的来源分片计划。"""
    scope = Path(scope).resolve()
    output = Path(output).resolve()
    if output.exists():
        raise ValueError("分片目录已存在，不能隐式覆盖或重发")
    if capacity_basis not in {'all_records','candidate_inputs'} or inherited and capacity_basis != 'candidate_inputs':
        raise ValueError('容量口径或旧分片继承方式未登记')
    evidence = Evidence(scope)
    try:
        inherited_rows = []; inherited_records = set(); inherited_requests = set()
        for entry in inherited:
            if (not re.fullmatch(r's[0-9]+',str(entry.get('shard_id','')))
                    or any(row['shard_id']==entry['shard_id'] for row in inherited_rows)):
                raise ValueError('继承分片编号非法或重复')
            parent = Path(entry['directory']); original = Evidence(parent)
            try:
                ids = set(original.allowed)
                if (original.manifest['timeline'] != evidence.manifest['timeline']
                        or str(original.manifest['user_id']) != str(evidence.manifest['user_id'])
                        or original.manifest.get('interaction_policy') != evidence.manifest.get('interaction_policy')
                        or not ids <= set(evidence.allowed) or ids & inherited_records
                        or any(original.allowed[key] != evidence.allowed[key] for key in ids)):
                    raise ValueError('继承分片越界、重叠或来源合同不符')
                inherited_records |= ids
                inherited_requests |= {original._row(key)['request_row'] for key in ids}
                inherited_rows.append(dict(entry,directory=str(parent.resolve()),inherited=True))
            finally:
                original.close()
        grouped = OrderedDict(); segment=0; after_inherited=False
        for alias, event_id in evidence.aliases.items():
            row = evidence._row(alias)
            if event_id in inherited_records:
                after_inherited=True
                continue
            if after_inherited:segment+=1;after_inherited=False
            if row['request_row'] in inherited_requests:
                raise ValueError('继承分片仅覆盖部分请求，不能跨新旧计划拆开同请求')
            # 请求边界比会话边界更小，仍保留同一会话提示，供事实层记录限制。
            key = row["request_row"]
            group = grouped.setdefault(key, dict(request_row=key, event_ids=[], chars=0,candidate_chars=0,candidate_inputs=0,segment=segment,
                                                 session_id=row["session_id"]))
            group["event_ids"].append(event_id)
            group["chars"] += int(row["chars"] or 0)
            if capacity_basis == 'candidate_inputs' and evidence._header(row)['requires_input_attribution']:
                group['candidate_chars'] += int(row['chars'] or 0)
                group['candidate_inputs'] += 1
        groups = list(grouped.values())
        boxes = pack_inputs(groups,max_chars=max_chars,max_inputs=max_groups) if capacity_basis == 'candidate_inputs' \
            else pack_groups(groups, max_chars=max_chars, max_groups=max_groups)
        output.mkdir(parents=True, exist_ok=False, mode=0o700)
        shards = inherited_rows
        version = VERSION if capacity_basis == 'candidate_inputs' else LEGACY_VERSION
        next_index = max([int(row['shard_id'][1:]) for row in shards]+[0])
        manifest = evidence.manifest
        for index, box in enumerate(boxes, next_index+1):
            target = output / ("s%03d" % index)
            event_ids = [event_id for group in box["groups"] for event_id in group["event_ids"]]
            frozen = freeze_records(Path(manifest["timeline"]), target, str(manifest["user_id"]), event_ids,
                                    interaction_policy=manifest.get('interaction_policy'))
            save(target / "source-shard.json", dict(
                version=version, shard_id="s%03d" % index, parent_scope=str(scope),
                parent_case_id=manifest["case_id"], parent_records=len(manifest["records"]),
                request_rows=[group["request_row"] for group in box["groups"]],
                session_ids=sorted({str(group["session_id"]) for group in box["groups"] if group["session_id"]}),
                records=len(frozen["records"]), chars=box["chars"], oversized=box["oversized"],
                capacity_basis=capacity_basis,
                limitation="请求边界分片；同一会话可能跨分片，分片不等于任务或行为。"))
            shards.append(dict(shard_id="s%03d" % index, directory=str(target),
                               request_rows=[group["request_row"] for group in box["groups"]],
                               records=len(frozen["records"]), chars=box["chars"],
                               oversized=box["oversized"]))
            if capacity_basis == 'candidate_inputs':
                shards[-1].update(candidate_chars=box['candidate_chars'],candidate_inputs=box['candidate_inputs'])
        order={row['event_id']:index for index,row in enumerate(manifest['records'])}
        shards.sort(key=lambda row:min(order[item['event_id']] for item in
                    json.loads((Path(row['directory'])/'manifest.json').read_text())['records']))
        value = dict(version=version, parent_scope=str(scope), parent_case_id=manifest["case_id"],
                     source_sha256=hashlib.sha256((scope / "manifest.json").read_bytes()).hexdigest(),
                     limits=dict(max_chars=max_chars, max_groups=max_groups), capacity_basis=capacity_basis,shards=shards,
                     limitation="按请求边界装箱；同一会话可以跨分片，必须在事实和周期候选中保留连续性限制，不能把分片数当任务数。")
        value["sha256"] = digest(value)
        save(output / "shard-plan.json", value)
        return value
    finally:
        evidence.close()


def read_plan(path):
    value = json.loads(Path(path).read_text())
    if value.get("version") not in {LEGACY_VERSION,VERSION} or digest({key: val for key, val in value.items() if key != "sha256"}) != value.get("sha256"):
        raise ValueError("来源分片计划签名不符")
    return value


__all__ = ["VERSION", "pack_groups", "pack_inputs", "plan", "read_plan", "active_plan"]
