"""从HTTP已解码正文独立还原SSE事件并核对SDK前分片；不修参数、不推断故障归属。"""
import json
from pathlib import Path

from .rebuild.inventory import file_fingerprint

VERSION = 'zhiyongli-http-body-20261209.1'


def sse_data(stream):
    """只按CR/LF分行，保留JSON内Unicode分隔符及跨行data字段。"""
    data = []
    for line in stream:
        line = line.rstrip('\r\n')
        if not line:
            if data:
                yield '\n'.join(data)
                data = []
            continue
        if line.startswith(':'):
            continue
        field, separator, value = line.partition(':')
        if value.startswith(' '):
            value = value[1:]
        if field == 'data':
            data.append(value if separator else '')
    # 不把缺少末尾空行的半个事件当作已交付事件。


def verify(directory, number):
    directory = Path(directory)
    receipt_path = directory/f'http-body-{number}.json'
    receipt = json.loads(receipt_path.read_text())
    data_path = directory/f'http-body-{number}.bin'
    fingerprint = file_fingerprint(data_path)
    if (receipt.get('version') != VERSION or receipt.get('request_number') != number
            or receipt.get('file') != data_path.name or receipt.get('status') != 200
            or receipt.get('captured_before_sse_decode') is not True
            or receipt.get('http_decoded_body_bytes') is not True
            or receipt.get('network_bytes_captured') is not False
            or receipt.get('closure') not in {'eof', 'consumer_cancelled', 'assistant_message'}
            or receipt.get('sha256') != fingerprint['sha256']
            or receipt.get('bytes') != data_path.stat().st_size
            or type(receipt.get('chunks')) is not int or receipt['chunks'] < 1):
        raise ValueError('HTTP正文取证身份、接收边界或原字节摘要不完整')
    trace_path = directory/f'provider-tool-deltas-{number}.ndjson'
    trace_receipt_path = directory/f'provider-tool-deltas-{number}.json'
    trace_receipt = json.loads(trace_receipt_path.read_text())
    if (trace_receipt.get('sha256') != file_fingerprint(trace_path)['sha256']
            or trace_receipt.get('bytes') != trace_path.stat().st_size):
        raise ValueError('HTTP对应provider分片原件摘要不符')
    count = 0
    response_id = None
    done = False
    with data_path.open(encoding='utf-8-sig', newline=None) as body, trace_path.open() as trace:
        for data in sse_data(body):
            if data.startswith('[DONE]'):
                done = True
                break
            event = json.loads(data)
            count += 1
            response_id = response_id or event.get('id')
            choices = []
            for position, choice in enumerate(event.get('choices') or []):
                calls = (choice.get('delta') or {}).get('tool_calls')
                finish = choice.get('finish_reason')
                if not isinstance(calls, list) and finish is None:
                    continue
                row = dict(position=position, index=choice.get('index'))
                if isinstance(calls, list):
                    row['tool_calls'] = calls
                if finish is not None:
                    row['finish_reason'] = finish
                choices.append(row)
            if choices:
                raw = trace.readline()
                expected = dict(event_number=count, response_id=response_id, choices=choices)
                if not raw or json.loads(raw) != expected:
                    raise ValueError('HTTP原字节解码事件与SDK前工具分片不一致')
        if trace.readline() or count != trace_receipt.get('provider_events_seen'):
            raise ValueError('HTTP原字节与SDK前工具事件存在缺失或多余')
    if not done and receipt['closure'] != 'eof':
        raise ValueError('HTTP正文未收到DONE或EOF，不能追认完整接收')
    return [data_path, receipt_path, trace_path, trace_receipt_path]
