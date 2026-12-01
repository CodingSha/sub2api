"""复用相同请求载荷的外层用途候选；每次出现、本人归属与评分仍各自保留。"""
import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3

from .evidence import Evidence, freeze_records
from .execution import audit
from .inventory import save
from .navigation import VERSION as NAVIGATION_VERSION, group_sources
from .projection import identity, open_timeline
from .routing import VERSION as ROUTING_VERSION, packet, prepare, validate_items
from .timeline import digest


VERSION = 'zhiyongli-purpose-reuse-20261129.1'
REUSABLE = {'automation_control', 'assessment_payload'}


def navigation(path):
    value = json.loads(Path(path).read_text())
    if value.get('version') != NAVIGATION_VERSION or value.get('sha256') != digest({
            key: item for key, item in value.items() if key not in {'sha256', 'elapsed_seconds'}}):
        raise ValueError('来源导航版本或摘要不符')
    with closing(open_timeline(Path(value['timeline']))) as db:
        if digest(identity(db)) != value['timeline_identity_sha256']:
            raise ValueError('导航时间线身份已经变化')
    return value


def prepare_batch(navigation_path, output, group_ids, *, declaration_cases=()):
    """一组相同文本只取一个代表进入用途阶段，不把其他出现标为已阅读。"""
    value = navigation(navigation_path)
    groups = {row['group_id']: row for row in value['purpose_groups']}
    if not 1 <= len(group_ids) <= 8 or len(set(group_ids)) != len(group_ids):
        raise ValueError('用途代表批次须为1至8个不同导航组')
    selected = [groups[key] for key in group_ids]
    if len({row['user_id'] for row in selected}) != 1:
        raise ValueError('用途代表批次不能跨人')
    event_ids = [row['members'][0]['event_id'] for row in selected]
    freeze_records(Path(value['timeline']), output, selected[0]['user_id'], event_ids)
    result = prepare(output, declaration_cases=declaration_cases)
    save(output/'navigation-parent.json', dict(version=VERSION,
         navigation=str(Path(navigation_path).resolve()), navigation_sha256=value['sha256'],
         group_ids=group_ids, representative_event_ids=event_ids,
         case_id=result['case_id'], packet_sha256=digest(result)))
    return result


def _candidate_groups(value, directory):
    candidate = json.loads((directory/'submitted.json').read_text())
    if candidate.get('version') != ROUTING_VERSION or candidate.get('scope') != 'input':
        raise ValueError('只接受当前合同的输入用途候选，旧判断不能自动升级')
    ledger = audit(directory)
    if not ledger['ready_for_semantic_review'] or ledger['known_failures']:
        raise ValueError('用途父阶段未完整结束或存在未知、失败回执')
    for request in ledger['requests']:
        sent = json.loads((directory/request['request_file']).read_text())
        payload = sent['payload'] if ledger['runtime'] == 'pi' else sent
        efforts = [payload.get('reasoning_effort'), (payload.get('reasoning') or {}).get('effort')] \
            if ledger['runtime'] == 'pi' else [payload.get('reasoningEffort')]
        present = [effort for effort in efforts if effort is not None]
        if not present or any(effort != 'high' for effort in present):
            raise ValueError('用途父阶段实际请求未统一使用high')
    contract = packet(directory)
    if candidate['packet_sha256'] != digest(contract) or candidate['case_id'] != contract['case_id']:
        raise ValueError('用途候选与冻结阅读合同不符')
    groups = {member['event_id']: group for group in value['purpose_groups'] for member in group['members']}
    evidence = Evidence(directory)
    try:
        if evidence.manifest['timeline'] != value['timeline']:
            raise ValueError('用途候选与导航不属于同一时间线')
        # 重放程序校验和真实曝光证明；不重新调用模型、不补造对其他出现的读取。
        validate_items(contract, evidence, [{key: row[key] for key in ('input_id', 'purpose', 'reason', 'refs')}
                       for row in candidate['items']], complete=True)
        result = []
        for item in candidate['items']:
            row = evidence._row(item['input_id'])
            group = groups.get(row['id'])
            if group is None:
                raise ValueError('用途代表不在来源导航中')
            rows = [dict(row)] + [dict(evidence._row(alias)) for alias in evidence.aliases
                    if evidence._row(alias)['request_row'] == row['request_row']
                    and evidence._row(alias)['protocol_role'] in {'system', 'developer'}]
            actual, _ = group_sources(sorted(rows, key=lambda entry: entry['position']),
                                      value['timeline_identity_sha256'])
            if len(actual) != 1 or actual[0]['group_id'] != group['group_id']:
                raise ValueError('用途代表的正文、声明或来源形态与导航组不符')
            result.append(dict(group_id=group['group_id'], representative_event_id=row['id'],
                 frame_sha256=row['frame_sha256'], purpose=item['purpose'],
                 parent_directory=str(directory.resolve()), parent_candidate_sha256=digest(candidate),
                 parent_execution_sha256=digest(ledger), refs=item['refs'],
                 parent_model_requests=ledger['cumulative_requests']))
        return result
    finally:
        evidence.close()


def annotate(navigation_path, directories, output=None):
    """只给完全相同的已采集请求载荷附用途提示，不据此排除来源或产生评分。"""
    if output is not None and output.exists():
        raise ValueError('用途复用结果已存在，变更须另存版本')
    value = navigation(navigation_path)
    labels = {}
    for directory in directories:
        for item in _candidate_groups(value, Path(directory)):
            key = (item['group_id'], item['frame_sha256'])
            if key in labels and labels[key]['purpose'] != item['purpose']:
                raise ValueError('相同来源用途候选存在分歧，不能自动选择')
            labels.setdefault(key, item)
    annotations = []
    with closing(open_timeline(Path(value['timeline']))) as db:
        db.row_factory = sqlite3.Row
        for group in value['purpose_groups']:
            parents = [item for (group_id, _), item in labels.items() if group_id == group['group_id']]
            if not parents:
                continue
            members = group['members']
            for start in range(0, len(members), 400):
                selected = members[start:start+400]
                rows = {row['id']: row for row in db.execute(
                    'SELECT * FROM events WHERE id IN ('+','.join('?' for _ in selected)+')',
                    [member['event_id'] for member in selected])}
                for member in selected:
                    row = rows.get(member['event_id'])
                    if row is None or not row['active'] or row['user_id'] != group['user_id'] or row['side'] != 'request' \
                            or row['body_sha256'] != group['body_sha256'] or row['revision'] != member['revision']:
                        raise ValueError('导航出现记录已经失效或修订，不能复用旧用途')
                    parent = labels.get((group['group_id'], row['frame_sha256']))
                    if parent is None or parent['purpose'] not in REUSABLE:
                        continue
                    annotations.append(dict(event_id=row['id'], revision=row['revision'], user_id=row['user_id'],
                        group_id=group['group_id'], parent=parent,
                        representative=row['id'] == parent['representative_event_id'],
                        purpose_reviewed_directly=row['id'] == parent['representative_event_id'],
                        attribution='unconfirmed', can_exclude_from_scoring=False))
    result = dict(version=VERSION, scope='text_purpose_navigation_only',
        navigation=str(Path(navigation_path).resolve()), navigation_sha256=value['sha256'],
        parent_directories=[str(Path(directory).resolve()) for directory in directories],
        new_model_requests=0, annotations=annotations,
        summary=dict(source_input_occurrences=value['input_occurrences'],
            purpose_hint_occurrences=len(annotations),
            inherited_hint_occurrences=sum(not row['representative'] for row in annotations),
            remaining_without_hint=value['input_occurrences']-len(annotations)),
        limitation='只沿用完全相同已采集请求载荷的文本用途候选。每次出现仍保留；未声称逐次阅读、全文理解或真人发起。采集缺口不消失，不确定/混合/业务用途不跨出现继承，提示不能直接排除来源、认定本人、合并任务或生成分数。')
    result['sha256'] = digest(result)
    if output is not None:
        save(output, result)
    return result


def verify(path):
    """使用前核对来源与所有父阶段；父判断改变后不能继续沿用旧提示。"""
    value = json.loads(Path(path).read_text())
    if value.get('version') != VERSION or value.get('sha256') != digest({
            key: item for key, item in value.items() if key != 'sha256'}):
        raise ValueError('用途复用版本或摘要不符')
    current = annotate(Path(value['navigation']), value['parent_directories'])
    if current != value:
        raise ValueError('用途复用的来源或父判断已变化')
    return value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--navigation', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--group-ids', nargs='+')
    parser.add_argument('--declaration-cases', type=Path, nargs='*', default=[])
    parser.add_argument('--candidates', type=Path, nargs='+')
    args = parser.parse_args()
    if bool(args.group_ids) == bool(args.candidates):
        parser.error('须且只能准备代表批次或绑定已完成候选')
    if args.group_ids:
        result = prepare_batch(args.navigation, args.output, args.group_ids, declaration_cases=args.declaration_cases)
        print(json.dumps(dict(case_id=result['case_id'], targets=len(result['targets']))))
    else:
        result = annotate(args.navigation, args.candidates, args.output)
        print(json.dumps(result['summary']))


if __name__ == '__main__':
    main()
