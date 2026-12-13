"""候选专用的记录内定位；交付逐字原文，不推断型号、归属或质量。"""
import hashlib
import json
import re
import zlib

from . import candidate_wire
from .analysis import fields


def search(evidence, args):
    fields(args, ('event_id', 'terms', 'cursor'))
    terms, cursor = args['terms'], args['cursor']
    if (not isinstance(terms, list) or not 1 <= len(terms) <= 5
            or any(not isinstance(term, str) or not term.strip() or not 1 <= len(term) <= 80 for term in terms)
            or type(cursor) is not int or cursor < 0):
        raise ValueError('记录内检索须含1至5个1至80字的词及非负字符游标')
    row = evidence._row(args['event_id'])
    if json.loads(row['metadata'])['restricted']:
        raise ValueError('内部推理内容不作为评审依据')
    raw = zlib.decompress(evidence.db.execute('SELECT compressed FROM bodies WHERE sha256=?',
                                            (row['body_sha256'],)).fetchone()[0])
    if hashlib.sha256(raw).hexdigest() != row['body_sha256']:
        raise ValueError('检索原文摘要不符')
    text = raw.decode()
    if cursor > len(text):
        raise ValueError('记录内检索游标越界')
    # 前瞻保留重叠出现；游标为尚未交付命中的原文字符位置，不是记录序号。
    pattern = re.compile('(?=('+'|'.join(re.escape(term) for term in sorted(terms, key=len, reverse=True))+'))', re.IGNORECASE)
    hits = pattern.finditer(text, cursor)
    hit = next(hits, None)
    result = dict(records=[], next_cursor=None, offset_unit='unicode_codepoints',
                  limitation='仅覆盖本记录实际命中窗口；行首上下文不证明适用型号或事实正确。未交付部分仍未读，未命中不证明事实不存在。')
    windows = 0
    while hit is not None:
        piece = evidence.read(row['id'], max(0, hit.start()-160), 1000)
        piece['search_hit'] = dict(start=hit.start(), end=hit.end(1), text=hit.group(1))
        additions = []
        line_start = text.rfind('\n', 0, hit.start())+1
        # 长行的产品/对象名称可能远在命中之前；另交付有限行首，不把整行冒充已读。
        prefix_end = min(line_start+160, piece['start'])
        if line_start < piece['start'] and not any(item['start'] <= line_start and prefix_end <= item['end'] for item in result['records']):
            prefix = evidence.read(row['id'], line_start, prefix_end-line_start)
            additions.append(dict(prefix, search_line_context=True))
        additions.append(piece)
        from .candidate_source_context import heading_windows
        if row['kind']=='tool_result':
            for window in heading_windows(text,hit.start(),hit.end(1)):
                if not any(item['start']<=window['start'] and window['end']<=item['end'] for item in result['records']+additions):
                    additions.append(dict(evidence.read(row['id'],window['start'],window['end']-window['start']),search_heading_context=True))
        candidate = dict(result, records=result['records']+additions)
        if len(json.dumps(candidate_wire.encode(candidate), ensure_ascii=False).encode()) > 22000:
            if not windows:
                raise ValueError('单个检索窗口超过交付容量，须定向缩小原文读取')
            result['next_cursor'] = hit.start()
            break
        result = candidate
        windows += 1
        hit = next((other for other in hits if other.end(1) > piece['end']), None)
        if windows == 4:
            result['next_cursor'] = hit.start() if hit is not None else None
            break
    return result


def dispatch(directory, evidence, args):
    from .candidate_protocol import record_read
    return record_read(directory, evidence, 'candidate_record_search', args, search(evidence, args))
