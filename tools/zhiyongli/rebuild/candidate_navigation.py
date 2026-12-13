"""导航页的无损关系编码；只折叠可从明确列定义还原的重复标识。"""
from copy import deepcopy
import json


VERSION = 'canonical-record-identities-and-N-coordinate-span-ids-v1'
COLUMNS = ['group_id', 'canonical_event_id', 'input_occurrences', 'context_group',
           'context_count', 'additional_occurrences_cursor', 'canonical_request_context_records',
           'source_header', 'occurrence_ref_present', 'windows']
WINDOW_COLUMNS = ['start', 'end', 'unread_middle', 'span_text_or_null']
GROUP_FIELDS = {'group_id', 'record_ids', 'input_occurrences', 'context_group', 'context_count',
                'additional_occurrences_cursor', 'canonical_request_context_records', 'source_header'}
RECORD_FIELDS = {'event_id', 'start', 'end', 'unread_middle', 'spans', 'source_group_id'}
WIRE_FIELDS = {'navigation_encoding', 'navigation_columns', 'navigation_window_columns', 'navigation_rows'}
BODY_BYTES = 88000
WIRE_BYTES = 90000


def is_page(value):
    return (value.get('scope') == 'text_navigation_with_selected_occurrences'
            and 'source_header_defaults' in value and 'groups' in value and 'records' in value)


def size(value):
    return len(json.dumps(value, ensure_ascii=False).encode())


def decode(value):
    if (value.get('navigation_encoding') != VERSION or value.get('navigation_columns') != COLUMNS
            or value.get('navigation_window_columns') != WINDOW_COLUMNS
            or 'groups' in value or 'records' in value
            or 'span_columns' in value or 'record_defaults' in value
            or not isinstance(value.get('navigation_rows'), list)):
        raise ValueError('导航关系编码声明、列定义或字段不符')
    result = deepcopy(value)
    for field in WIRE_FIELDS:result.pop(field)
    groups = []; records = []; seen = set()
    for row in value['navigation_rows']:
        if not isinstance(row, list) or len(row) != len(COLUMNS):
            raise ValueError('导航关系行的列数不符')
        key, alias, count, context, contexts, cursor, feedback, header, occurrence, windows = row
        if (not isinstance(key, str) or not key or key in seen or not isinstance(alias, str) or not alias
                or type(count) is not int or count < 1 or type(contexts) is not int or contexts < 0
                or type(feedback) is not int or feedback < 0
                or context is not None and not isinstance(context, str)
                or cursor is not None and (type(cursor) is not int or cursor < 0)
                or not isinstance(header, dict) or type(occurrence) is not bool
                or not isinstance(windows, list)):
            raise ValueError('导航关系行的标识、发生计数或来源字段无效')
        seen.add(key)
        group = dict(group_id=key, record_ids=[alias], input_occurrences=count, context_group=context,
                     context_count=contexts, additional_occurrences_cursor=cursor,
                     canonical_request_context_records=feedback, source_header=deepcopy(header))
        if occurrence:group['occurrence_ref'] = dict(event_id=alias, observation='occurrence')
        groups.append(group)
        for window in windows:
            if not isinstance(window, list) or len(window) != len(WINDOW_COLUMNS):
                raise ValueError('导航原文窗口的列数不符')
            start, end, middle, text = window
            if (type(start) is not int or type(end) is not int or start < 0 or end < start
                    or type(middle) is not bool or text is not None and not isinstance(text, str)
                    or isinstance(text, str) and len(text) != end-start):
                raise ValueError('导航原文窗口的坐标、文字或未读标记无效')
            records.append(dict(event_id=alias, start=start, end=end, unread_middle=middle,
                spans=[] if text is None else [dict(span_id=f'N{start}-{end}', start=start, end=end, text=text)],
                source_group_id=key))
    result.update(groups=groups, records=records)
    if not is_page(result):raise ValueError('导航编码缺少来源范围声明')
    return result


def encode(value):
    """严格核对还原结果，未能完整表示的字段不进入压缩，绝不静默丢弃。"""
    if not is_page(value):raise ValueError('只对完整正文导航页使用关系编码')
    result = deepcopy(value); by_group = {}
    for group in result['groups']:
        if (set(group) not in (GROUP_FIELDS, GROUP_FIELDS | {'occurrence_ref'})
                or not isinstance(group['record_ids'], list) or len(group['record_ids']) != 1
                or group['group_id'] in by_group):
            return value
        by_group[group['group_id']] = []
    for record in result['records']:
        if set(record) != RECORD_FIELDS or record['source_group_id'] not in by_group:return value
        by_group[record['source_group_id']].append(record)
    rows = []
    for group in result.pop('groups'):
        alias = group['record_ids'][0]
        if ('occurrence_ref' in group
                and group['occurrence_ref'] != dict(event_id=alias, observation='occurrence')):return value
        windows = []
        for record in by_group[group['group_id']]:
            if record['event_id'] != alias:return value
            spans = record['spans']; text = None
            if not isinstance(spans, list):return value
            if spans:
                if len(spans) != 1 or not isinstance(spans[0], dict):return value
                text = spans[0].get('text')
                if spans[0] != dict(span_id=f"N{record['start']}-{record['end']}",
                                    start=record['start'], end=record['end'], text=text):return value
            windows.append([record['start'], record['end'], record['unread_middle'], text])
        rows.append([group['group_id'], alias, group['input_occurrences'], group['context_group'],
                     group['context_count'], group['additional_occurrences_cursor'],
                     group['canonical_request_context_records'], group['source_header'],
                     'occurrence_ref' in group, windows])
    result.pop('records')
    result.update(navigation_encoding=VERSION, navigation_columns=COLUMNS,
                  navigation_window_columns=WINDOW_COLUMNS, navigation_rows=rows)
    if decode(result) != value:raise ValueError('导航关系编码不能逐字段还原原件')
    return result if size(result) < size(value) else value
