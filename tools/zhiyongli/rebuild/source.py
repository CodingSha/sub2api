"""直接读取本次24列原始导出，保留协议正文，不继承问卷清洗与下标配对。"""
import argparse
import base64
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re

from .inventory import timestamp


VERSION = 'zhiyongli-original-source-20261127.2'
HEADER = re.compile(rb'^\d+\t[^\t\r\n]{1,128}\t')
FIELDS = ('id', 'request_id', 'session_id', 'request_count', 'session_scope', 'user_id',
          'user_email', 'api_key_id', 'api_key_name', 'group_id', 'group_name', 'platform',
          'endpoint', 'method', 'model', 'status_code', 'request_body_b64', 'response_body_b64',
          'request_truncated', 'response_truncated', 'duration_ms', 'ip_address', 'user_agent', 'created_at')


@dataclass
class Capture:
    source: str
    offset: int
    length: int
    sha256: str
    metadata: dict
    request_body: str
    response_body: str


def decode_body(value):
    # COPY的换行表示只在base64字段内解码，不对员工正文作替换。
    encoded = re.sub(rb'[\r\n ]', b'', value.replace(b'\\n', b'').replace(b'\\r', b''))
    return base64.b64decode(encoded, validate=True).decode('utf-8') if encoded else ''


def parse_capture(raw, source, offset):
    columns = raw.replace(b'\x08', b'').rstrip(b'\r\n').split(b'\t')
    if len(columns) != len(FIELDS):
        raise ValueError('原始导出列数不是24，不能猜测字段位置：' + str(offset))
    values = dict(zip(FIELDS, columns))
    metadata = {}
    for key, value in values.items():
        if key.endswith('_body_b64'):
            continue
        metadata[key] = value.decode('utf-8') if value not in (b'', b'\\N') else None
    for flag in ('request_truncated', 'response_truncated'):
        if metadata[flag] not in {'t', 'f'}:
            raise ValueError('原始截断标记缺失或非法：' + flag)
        metadata[flag] = metadata[flag] == 't'
    if not metadata['user_id'] or not metadata['request_id'] or timestamp(metadata['created_at']) is None:
        raise ValueError('原始身份、请求ID或时间缺失，不能补造')
    if not metadata['request_count'] or not metadata['request_count'].isdigit():
        raise ValueError('原始聚合计数缺失或非法')
    return Capture(str(Path(source).resolve()), offset, len(raw), hashlib.sha256(raw).hexdigest(),
                   metadata, decode_body(values['request_body_b64']), decode_body(values['response_body_b64']))


def captures(path):
    """只保留单条审计行，禁止整个人或整月装入内存。"""
    pieces = []
    start = position = 0
    with Path(path).open('rb') as stream:
        for line in stream:
            # request_id存在真实的自定义业务ID，不能只接受UUID/十六进制。
            # 十六列元数据之后才开始base64正文，页尾的少量字段不构成记录头。
            if HEADER.match(line) and len(line.split(b'\t',16)) == 17:
                if pieces:
                    yield parse_capture(b''.join(pieces), path, start)
                pieces = [line]
                start = position
            elif pieces:
                pieces.append(line)
            elif line.strip():
                raise ValueError('原始导出首条记录之前存在未知内容')
            position += len(line)
        if pieces:
            yield parse_capture(b''.join(pieces), path, start)


def entries(text):
    """只有已知聚合封装才展开；直接协议对象和JSON标量原样保留。"""
    if not text:
        return [], False
    try:
        value = json.loads(text)
    except ValueError:
        value = None
    aggregate = isinstance(value, list) and bool(value) and all(
        isinstance(row, dict) and {'request_id', 'created_at', 'content'} <= set(row) for row in value)
    if aggregate:
        return value, True
    return [dict(content=text)], False


def requests(capture):
    """有ID的聚合只按ID配对；单次HTTP采集可用审计行证明配对，不按下标。"""
    meta = capture.metadata
    queries, request_aggregate = entries(capture.request_body)
    responses, response_aggregate = entries(capture.response_body)
    if not queries:
        queries = [dict(content=None)]
    by_id = {}
    for index, response in enumerate(responses):
        if response.get('request_id'):
            by_id.setdefault(response['request_id'], []).append(index)
    for index, request in enumerate(queries):
        rid = request.get('request_id') if request_aggregate else meta['request_id']
        if not rid:
            raise ValueError('聚合条目缺请求ID，不能通过编号补造配对')
        paired = by_id.get(rid, [])
        basis = 'request_id' if paired else 'unmatched'
        if not paired and not request_aggregate and not response_aggregate and int(meta['request_count']) == 1 and responses:
            paired = [0]
            basis = 'single_http_capture'
        at = request.get('created_at') if request_aggregate else meta['created_at']
        content = request.get('content')
        if content is not None and not isinstance(content, str):
            raise ValueError('聚合正文不是字符串，保留原件待核，不猜测改写')
        problems = []
        if timestamp(at) is None:
            problems.append('request_time_unresolved')
        if request_aggregate and int(meta['request_count']) != len(queries):
            problems.append('aggregate_count_mismatch')
        if int(meta['request_count']) > 1 and not request_aggregate:
            problems.append('aggregate_layout_unresolved')
        # 老聚合行的总截断标记不能静默扩散到全部子项，也不能默认每项完整。
        truncated = request.get('truncated') if request_aggregate else meta['request_truncated']
        if request_aggregate and meta['request_truncated'] and 'truncated' not in request:
            problems.append('aggregate_truncation_location_unknown')
        yield dict(user_id=meta['user_id'], request_id=rid, session_id=meta['session_id'],
                   at=at, timestamp_basis='audit_capture', request_index=index,
                   request_content=content, request_truncated=truncated,
                   response_indices=paired, response_match=basis,
                   responses=[responses[i] for i in paired], problems=problems,
                   source=dict(file=capture.source, offset=capture.offset, length=capture.length,
                               sha256=capture.sha256, audit_id=meta['id']))


def build_index(original, database, output, *, resume=False):
    """所有调用统一使用流式实现；原文单capture回读仍保留。"""
    from .stream_source import build_index as stream_index
    return stream_index(original, database, output, resume=resume)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--original',type=Path,required=True)
    parser.add_argument('--database',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--resume',action='store_true')
    args=parser.parse_args()
    from .stream_source import build_index as stream_index
    stream_index(args.original,args.database,args.output,resume=args.resume)


if __name__=='__main__':
    main()
