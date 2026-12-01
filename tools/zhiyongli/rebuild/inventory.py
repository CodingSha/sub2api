"""流式盘点既有导出，不把导出成功、协议角色或空字段当成评审事实。"""
import argparse
from collections import Counter
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import time


VERSION = 'zhiyongli-source-inventory-20261127.2'
ISO_TIME = re.compile(r'^(\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d)(?:\.(\d{1,9}))?(Z|[+-]\d\d(?::?\d\d)?)$')


def timestamp(value):
    """只接受带时区的时间，避免把本机时区补成来源事实。"""
    if not isinstance(value, str) or not value:
        return None
    match = ISO_TIME.fullmatch(value)
    if not match:
        return None
    base, fraction, offset = match.groups()
    # Go的纳秒和PG的可变小数位均为有效来源；Python3.9只接受三/六位。
    # 仅将比较副本投影到微秒精度，原始时间字符串不改写、不补时区。
    if fraction:
        base += '.' + fraction[:6].ljust(6, '0')
    if offset == 'Z':
        offset = '+00:00'
    elif len(offset) == 3:
        offset += ':00'
    elif len(offset) == 5:
        offset = offset[:3] + ':' + offset[3:]
    try:
        result = datetime.fromisoformat(base + offset)
    except ValueError:
        return None
    return result if result.utcoffset() is not None else None


def content_shape(value):
    if value is None:
        return 'missing'
    if not isinstance(value, str):
        return 'non_string:' + type(value).__name__
    if not value.strip():
        return 'empty'
    try:
        body = json.loads(value)
    except ValueError:
        return 'text'
    if isinstance(body, dict):
        for field in ('audit_events', 'messages', 'input', 'contents'):
            if field in body:
                return 'json:' + field
        return 'json:other_object'
    return 'json:' + type(body).__name__


def inspect_record(row, counters, starts, ends):
    """只统计来源结构；不解释内容质量、不认定本人、不修改输入。"""
    counters['records'] += 1
    if not isinstance(row, dict):
        counters['invalid_record'] += 1
        return None
    request = row.get('request')
    if not isinstance(request, dict):
        counters['invalid_request_object'] += 1
        request = {}
    counters['request_shape:' + content_shape(request.get('content'))] += 1
    responses = row.get('responses')
    if not isinstance(responses, list):
        counters['invalid_response_array'] += 1
        responses = []
    counters['response_entries'] += len(responses)
    counters['response_match:' + str(row.get('response_match'))] += 1
    if not responses:
        counters['no_response'] += 1
    for field in ('request_truncated', 'response_truncated',
                  'aggregate_request_truncated', 'aggregate_response_truncated'):
        if row.get(field) is True:
            counters[field] += 1
        elif row.get(field) not in (True, False, None):
            counters['invalid_flag:' + field] += 1
    for response in responses:
        if not isinstance(response, dict):
            counters['invalid_response_object'] += 1
            continue
        counters['response_shape:' + content_shape(response.get('content'))] += 1
        status = response.get('status_code')
        if status is not None:
            counters['http_status:' + str(status)] += 1
    if not row.get('session_id'):
        counters['missing_session'] += 1
    if not row.get('request_id'):
        counters['missing_request_id'] += 1
    source = row.get('source')
    if not isinstance(source, dict) or not all(source.get(key) for key in (
            'source_slice', 'request_body_sha256', 'response_body_sha256')):
        counters['source_locator_incomplete'] += 1
    at = timestamp(row.get('request_at'))
    if at is None:
        counters['request_time_missing_or_invalid'] += 1
    elif starts is not None and ends is not None and not starts <= at < ends:
        counters['request_time_outside_manifest'] += 1
    return at


def inspect_file(path):
    path = Path(path)
    declared = json.loads(path.with_name('summary.json').read_text())
    starts, ends = timestamp(declared.get('scan_from')), timestamp(declared.get('scan_to'))
    counters = Counter()
    signature = hashlib.sha256()
    minimum = maximum = previous = None
    longest = byte_count = 0
    seen = set()
    started = time.monotonic()
    for_number = 0
    with path.open('rb') as stream:
        for for_number, raw in enumerate(stream, 1):
            signature.update(raw)
            byte_count += len(raw)
            longest = max(longest, len(raw))
            try:
                row = json.loads(raw)
            except (ValueError, UnicodeError):
                counters['invalid_json'] += 1
                continue
            at = inspect_record(row, counters, starts, ends)
            if isinstance(row, dict):
                identity = (str(row.get('user_id')), row.get('session_id'), row.get('request_id'))
                if row.get('request_id'):
                    if identity in seen:
                        counters['duplicate_request_identity'] += 1
                    seen.add(identity)
                if row.get('account') != path.parent.name:
                    counters['account_directory_mismatch'] += 1
            if at is not None:
                minimum = min(minimum, at) if minimum else at
                maximum = max(maximum, at) if maximum else at
                if previous and at < previous:
                    counters['request_time_order_reversal'] += 1
                previous = at
    return dict(account=path.parent.name, path=str(path.resolve()), bytes=byte_count,
                sha256=signature.hexdigest(), physical_lines=for_number, maximum_line_bytes=longest,
                declared_records=declared.get('records'), declared_count_matches=(
                    declared.get('records') == counters['records']),
                declared_range=dict(start=declared.get('scan_from'), end=declared.get('scan_to')),
                observed_request_range=dict(start=minimum.isoformat() if minimum else None,
                                            end=maximum.isoformat() if maximum else None),
                counters=dict(sorted(counters.items())), elapsed_seconds=round(time.monotonic()-started, 3))


def file_fingerprint(path):
    signature = hashlib.sha256()
    size = 0
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024*1024), b''):
            size += len(block)
            signature.update(block)
    return dict(file=path.name, bytes=size, sha256=signature.hexdigest())


def save(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent,
                                     prefix=path.name+'.', delete=False) as stream:
        temporary = Path(stream.name)
        try:
            json.dump(value, stream, ensure_ascii=False, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        except BaseException:
            temporary.unlink(missing_ok=True)
            raise
    temporary.replace(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--normalized', type=Path, required=True)
    parser.add_argument('--original', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    files = sorted(args.normalized.glob('*/requests.jsonl'))
    if not files:
        parser.error('没有找到逐人 requests.jsonl')
    result = dict(version=VERSION, normalized=[], original=[], complete=False,
                  validation_scope='只核文件完整性与结构，不证明来源全采、语义归属或评分正确。')
    for path in files:
        item = inspect_file(path)
        result['normalized'].append(item)
        save(args.output, result)
        print(json.dumps(dict(stage='normalized', account=item['account'],
                              records=item['counters'].get('records'), seconds=item['elapsed_seconds']),
                         ensure_ascii=False), flush=True)
    for path in sorted(args.original.rglob('*.tsv')):
        result['original'].append(file_fingerprint(path))
        save(args.output, result)
        print(json.dumps(dict(stage='original', file=path.name), ensure_ascii=False), flush=True)
    counts = Counter()
    for item in result['normalized']:
        counts.update(item['counters'])
    result.update(complete=True, users=len(files), counters=dict(sorted(counts.items())),
                  normalized_bytes=sum(item['bytes'] for item in result['normalized']),
                  original_bytes=sum(item['bytes'] for item in result['original']))
    save(args.output, result)
    print(json.dumps(dict(stage='complete', users=result['users'], records=counts['records'],
                          output=str(args.output)), ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
