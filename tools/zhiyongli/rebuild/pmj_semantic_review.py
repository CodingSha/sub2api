"""只复核已明确标出的行为归属疑点，不重判其他观察。"""
import json
import sys
from pathlib import Path

from .efficiency import load
from .inventory import save
from .pmj_review import packet as source_packet, packet_was_sent
from .pmj_scores import aggregate, rubric
from .timeline import digest


def packet(directory):
    targets = []
    for target in load(directory / 'audit-input.json')['targets']:
        parent = Path(target['directory'])
        original = source_packet(parent)
        key = (target['task_id'], target['facet_code'])
        check = next(row for row in original['checks'] if (row['task_id'], row['facet_code']) == key)
        current = next(row for row in load(parent / 'observations.json')['observations']
                       if (row['task_id'], row['facet_code']) == key)
        cases = [row for row in original['cases'] if row['id'] in check['case_ids']]
        refs = {ref for case in cases for ref in case['refs']}
        task = next(row for row in original['tasks'] if row['id'] == target['task_id'])
        targets.append(dict(report_id=target['report_id'], check=check, current=current,
                            task=task, cases=cases, sources={ref: original['sources'][ref] for ref in refs}))
    return dict(targets=targets, rubric=rubric())


def finish(directory, args):
    value = packet(directory)
    if not packet_was_sent(directory, value):
        raise ValueError('复核材料未进入实际模型请求')
    expected = {(row['report_id'], row['check']['task_id'], row['check']['facet_code']) for row in value['targets']}
    seen = set()
    for row in args['observations']:
        key = (row['report_id'], row['task_id'], row['facet_code'])
        if key not in expected or key in seen:
            raise ValueError('只能复核清单中的观察，且不得重复')
        seen.add(key)
        aggregate([{name: field for name, field in row.items() if name != 'report_id'}])
    if seen != expected:
        raise ValueError('复核清单须全部明确处置')
    save(directory / 'corrections.json', args)
    save(directory / 'submitted.json', dict(packet_sha256=digest(value), corrections_sha256=digest(args)))
    save(directory / 'validation.json', dict(candidate_sha256=digest(load(directory / 'submitted.json'))))
    return dict(saved=True, observations=len(seen))


if __name__ == '__main__':
    directory = Path(sys.argv[1])
    request = json.load(sys.stdin)
    value = packet(directory) if request['operation'] == 'packet' else finish(directory, request['args'])
    print(json.dumps(value, ensure_ascii=False))
