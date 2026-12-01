"""将周期分片逐份绑定到人员、冻结来源计划和已收齐的真实请求回执。"""

import hashlib
import json
from pathlib import Path

from .execution import audit
from .source_sharding import read_plan
from .timeline import digest


def read(path):
    return json.loads(Path(path).read_text())


def records(manifest):
    rows = manifest.get('records', [])
    result = {row['event_id']: row for row in rows}
    if not rows or len(result) != len(rows):
        raise ValueError('冻结来源为空或事件重复')
    return result


def same_scope(left, right):
    return (str(left.get('user_id')) == str(right.get('user_id'))
            and left.get('timeline') == right.get('timeline')
            and left.get('interaction_policy') == right.get('interaction_policy')
            and left.get('period') == right.get('period'))


def bind_sources(shards, parent_scope, shard_plan, *, source_complete):
    """未完成分片保留在覆盖清单中；不能用提交成功的子集宣称来源封口。"""
    parent_path = Path(parent_scope).resolve() / 'manifest.json'
    parent = read(parent_path)
    if not parent.get('user_id') or not parent.get('period') or not parent.get('timeline'):
        raise ValueError('综合范围缺少人员、周期或时间线')
    planned = read_plan(shard_plan)
    plan_parent_path = Path(planned['parent_scope']) / 'manifest.json'
    plan_parent = read(plan_parent_path)
    if (hashlib.sha256(plan_parent_path.read_bytes()).hexdigest() != planned['source_sha256']
            or plan_parent['case_id'] != planned['parent_case_id']
            or not same_scope(parent, plan_parent) or records(parent) != records(plan_parent)):
        raise ValueError('分片计划不属于当前人员或冻结周期来源')
    expected = records(parent)
    plan_rows = {}
    covered = {}
    for row in planned['shards']:
        directory = str(Path(row['directory']).resolve())
        manifest = read(Path(directory) / 'manifest.json')
        subset = records(manifest)
        if directory in plan_rows or covered.keys() & subset.keys():
            raise ValueError('分片计划含重复目录或重复来源')
        # 事实分片没有周期字段；其完整事件修订必须逐条来自父周期。
        if (str(manifest.get('user_id')) != str(parent['user_id'])
                or manifest.get('timeline') != parent['timeline']
                or manifest.get('interaction_policy') != parent.get('interaction_policy')
                or any(expected.get(key) != value for key, value in subset.items())
                or row['records'] != len(subset)):
            raise ValueError('事实分片来源越界或记录数不符')
        plan_rows[directory] = (row, manifest)
        covered.update(subset)
    if covered != expected:
        raise ValueError('分片计划没有完整覆盖冻结周期')

    selected = set()
    sources = []
    proofs = []
    selected_records = 0
    for path in shards:
        directory = Path(path).resolve()
        if directory.is_file():
            directory = directory.parent
        metadata = read(directory / 'period-shard.json')
        fact_directory = str(Path(metadata['fact_scope']).resolve())
        if fact_directory not in plan_rows or fact_directory in selected:
            raise ValueError('周期分片不在完整计划中或被重复提交')
        selected.add(fact_directory)
        row, fact = plan_rows[fact_directory]
        manifest = read(directory / 'manifest.json')
        declared_parent = read(Path(metadata['parent_scope']) / 'manifest.json')
        if (not same_scope(manifest, parent) or records(manifest) != records(fact)
                or not same_scope(declared_parent, parent) or records(declared_parent) != expected
                or metadata.get('case_id') != manifest['case_id']):
            raise ValueError('周期分片与父范围或事实分片来源不符')
        ledger = audit(directory)
        if not ledger['ready_for_semantic_review'] or ledger['known_failures']:
            raise ValueError('周期分片缺少完整执行终态或业务提交')
        candidate = read(directory / 'submitted.json')
        packet = read(directory / 'period-packet.json')
        if (candidate.get('case_id') != manifest['case_id']
                or candidate.get('period') != parent['period']
                or candidate.get('packet_sha256') != digest(packet)
                or read(directory / 'period-packet-sha.json').get('sha256') != digest(packet)
                or packet.get('case_id') != manifest['case_id']
                or candidate.get('rule_sha256') != packet.get('rubric', {}).get('sha256')
                or candidate.get('rule_id') != packet.get('rubric', {}).get('rule_id')
                or read(directory / 'validation.json').get('candidate_sha256') != digest(candidate)):
            raise ValueError('周期分片候选、校验或冻结材料的签名绑定不符')
        sources.append(dict(source_shard_id=row['shard_id'], user_id=str(parent['user_id']),
                            case_id=manifest['case_id'], candidate_sha256=digest(candidate),
                            period_packet_sha256=digest(packet), execution_ledger_sha256=digest(ledger),
                            implementation_manifest_sha256=ledger['implementation_manifest_sha256'],
                            record_count=len(manifest['records'])))
        proofs.append(read(directory / 'citations.json'))
        selected_records += len(manifest['records'])
    missing = [row['shard_id'] for directory, (row, _) in plan_rows.items() if directory not in selected]
    if source_complete and missing:
        raise ValueError('分片计划尚未齐备，不能宣称整周来源封口')
    return dict(user_id=str(parent['user_id']), parent_case_id=parent['case_id'],
                timeline=parent['timeline'], period=parent['period'],
                parent_manifest_sha256=hashlib.sha256(parent_path.read_bytes()).hexdigest(),
                source_plan_sha256=planned['sha256'], planned_shards=len(plan_rows),
                submitted_shards=len(sources), missing_shard_ids=missing,
                frozen_records=len(expected), candidate_records=selected_records,
                unprocessed_records=len(expected)-selected_records), sources, proofs
