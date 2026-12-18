"""合并模型明确指定的原文窗口；不选材、不评分，不继承未交付的阅读资格。"""
import json

from .analysis import fields
from . import candidate_protocol as protocol, candidate_wire
from .timeline import digest


def enabled(directory):
    date, revision = protocol.load(directory/protocol.MARKER)['version'].removeprefix('zhiyongli-evidence-candidate-').split('.')
    return date > '20261210' or date == '20261210' and int(revision) >= 107


def request_contexts(directory, evidence, args):
    """按显式锚点合并请求首屏；页内用记录下标保持每个请求的独立边界。"""
    fields(args, ('event_ids', 'cursor'))
    ids, cursor = args['event_ids'], args['cursor']
    if (not isinstance(ids, list) or not 1 <= len(ids) <= 40
            or type(cursor) is not int or not 0 <= cursor < len(ids)
            or any(not isinstance(key, str) or key not in evidence.aliases for key in ids)
            or len(set(ids)) != len(ids)):
        raise ValueError('须指定1至40个不同的冻结记录别名及有效锚点游标')
    for key in ids:
        if evidence._header(evidence._row(key))['restricted']:
            raise ValueError('锚点来源受限，整批不交付')
    result = dict(records=[], contexts=[], next_cursor=None, scope='captured_request_batch',
                  limitation='各锚点仅交付同请求首屏。record_start含、record_end不含，均为本页下标。'
                             'request_next_cursor非空用read_task_context按request续读；跨请求用session。'
                             '关联不证明同一目标、成功或本人认可，未交付内容仍未读。')
    for index in range(cursor, len(ids)):
        page = protocol.request_context(evidence, ids[index], 0)
        records = result['records'] + page['records']
        info = dict(anchor=ids[index], record_start=len(result['records']), record_end=len(records),
                    request_next_cursor=page['next_cursor'], same_request_reply=page['same_request_reply'],
                    same_request_responses=page['same_request_responses'],
                    total_distinct_context_records=page['total_distinct_context_records'])
        candidate = dict(result, records=records, contexts=result['contexts']+[info],
                         next_cursor=index+1 if index+1 < len(ids) else None)
        measured = candidate_wire.encode(dict(candidate, delivery_context=digest(str(directory.resolve()))))
        if len(json.dumps(measured, ensure_ascii=False).encode()) > 22000:
            if not result['contexts']:
                raise ValueError('单锚点超过合读容量，请用read_task_context单独读取')
            break
        result = candidate
    return protocol.record_read(directory, evidence, 'task_context', args, result)


def read(directory, evidence, args):
    if not enabled(directory):
        raise ValueError('旧冻结候选不启用合并原文读取')
    fields(args, ('windows', 'cursor'))
    windows, cursor = args['windows'], args['cursor']
    if (not isinstance(windows, list) or not 1 <= len(windows) <= 40
            or type(cursor) is not int or not 0 <= cursor < len(windows)):
        raise ValueError('须明确指定1至40个原文窗口及有效窗口游标')
    # 先校验整批范围，末项非法时不留下前半批读取回执。
    for window in windows:
        fields(window, ('event_id', 'start', 'max_chars'))
        if (type(window['start']) is not int or window['start'] < 0
                or type(window['max_chars']) is not int or not 1 <= window['max_chars'] <= 4000):
            raise ValueError('窗口起点须非负整数，max_chars须为1至4000')
        row = evidence._row(window['event_id'])
        if window['start'] > row['chars'] or evidence._header(row)['restricted']:
            raise ValueError('原文起点越界或来源受限，整批不交付')
    result = dict(records=[], windows=[], requested_window_count=len(windows), next_cursor=None,
                  limitation='仅合并明确指定的窗口，不证明未请求的正文已读或内容成立；'
                             'next_cursor是本批窗口下标，continuation_start非空时该窗口仍有未交付原文。')
    for index in range(cursor, len(windows)):
        window = windows[index]
        wanted_end = min(evidence._row(window['event_id'])['chars'], window['start']+window['max_chars'])
        size = window['max_chars']
        while True:
            record = evidence.read(window['event_id'], window['start'], size)
            detail = dict(index=index, event_id=window['event_id'], requested_start=window['start'],
                          requested_end=wanted_end, delivered_end=record['end'],
                          continuation_start=record['end'] if record['end'] < wanted_end else None)
            candidate = dict(result, records=[*result['records'], record], windows=[*result['windows'], detail],
                             next_cursor=index+1 if index+1 < len(windows) else None)
            measured = candidate_wire.encode(dict(candidate, delivery_context=digest(str(directory.resolve()))))
            if len(json.dumps(measured, ensure_ascii=False).encode()) <= 22000:
                break
            if result['records']:
                return protocol.record_read(directory, evidence, 'task_context', dict(args, explicit_record_batch=True), result)
            if size == 1:
                raise ValueError('单个原文窗口元数据超过交付容量，保持技术待完成')
            size = max(1, size//2)
        if record['end'] < wanted_end:
            # 窗口缩短必须显式续读，不能仅因本批最后一项就声称该窗口完整。
            candidate['windows'][-1]['continuation_start'] = record['end']
        result = candidate
    return protocol.record_read(directory, evidence, 'task_context', dict(args, explicit_record_batch=True), result)
