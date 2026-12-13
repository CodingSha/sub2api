"""定位本任务已核本人输入的实际对应答复；位置关联不证明内容或效果。"""
from . import candidate_protocol as protocol


def enabled(directory):
    if not (directory/protocol.MARKER).exists():
        return False
    date, revision = protocol.load(directory/protocol.MARKER)['version'].removeprefix('zhiyongli-evidence-candidate-').split('.')
    return date > '20261210' or date == '20261210' and int(revision) >= 107


def candidates(evidence, task):
    if not enabled(evidence.directory):
        return []
    requests = {}
    for fact in task['process']:
        if fact['subject'] != 'person_instruction' or fact['evidence_stage'] in {'background', 'unresolved'}:
            continue
        for ref in fact['refs']:
            row = evidence._row(ref['event_id']); header = evidence._header(row)
            if (header['requires_input_attribution'] and not header.get('context_only')
                    and not header['restricted'] and row['side'] == 'request'
                    and row['protocol_role'] == 'user' and row['kind'] == 'text'):
                requests.setdefault(row['request_row'], set()).add(evidence.reverse[row['id']])
    result = []
    for request in sorted(requests):
        for (event,) in evidence.db.execute("SELECT id FROM events WHERE active=1 AND request_row=? AND side='response' AND kind='text' AND protocol_role='assistant'", (request,)):
            if event not in evidence.allowed:
                continue
            row = evidence._row(event); header = evidence._header(row)
            if header['restricted'] or header.get('context_only') or header['requires_input_attribution']:
                continue
            result.append(dict(event_id=evidence.reverse[event], anchor_event_ids=sorted(requests[request]),
                               relation='same_request_response_to_task_person_input'))
    return sorted(result, key=lambda value: int(value['event_id'][1:]))
