"""定位冻结来源中的逐字引文；保留全部出现，不推断支持、范围或模型已读。"""
from bisect import bisect_left, bisect_right
import hashlib


def locate(sources, refs):
    by_id = {}
    for source in sources:
        alias = source['event_id']
        if not isinstance(alias, str) or not alias.strip() or alias in by_id:
            raise ValueError('冻结来源编号重复')
        by_id[alias] = source
    grouped = {}
    for index, ref in enumerate(refs):
        if (not isinstance(ref, dict) or set(ref) != {'event_id', 'quote'}
                or not isinstance(ref['event_id'], str) or ref['event_id'] not in by_id
                or not isinstance(ref['quote'], str)
                or not ref['quote'].strip()):
            raise ValueError('引文须逐字定位到本次冻结来源')
        grouped.setdefault(ref['event_id'], []).append((index, ref['quote']))
    results = [None] * len(refs)
    for alias, entries in grouped.items():
        source = by_id[alias]
        cursor = 0
        identities = set()
        for span in source['spans']:
            if (type(span['start']) is not int or type(span['end']) is not int
                    or span['start'] != cursor or not isinstance(span['text'], str)
                    or span['end'] != cursor + len(span['text']) or span['end'] <= cursor
                    or not isinstance(span['span_id'], str) or not span['span_id'].strip()
                    or span['span_id'] in identities):
                raise ValueError('来源片段须连续覆盖完整原文且编号唯一')
            identities.add(span['span_id'])
            cursor = span['end']
        body = ''.join(span['text'] for span in source['spans'])
        if hashlib.sha256(body.encode()).hexdigest() != source['body_sha256']:
            raise ValueError('冻结来源原文摘要不符')
        starts = [span['start'] for span in source['spans']]
        ends = [span['end'] for span in source['spans']]
        for index, quote in entries:
            matches = []
            start = body.find(quote)
            while start >= 0:
                end = start + len(quote)
                lo, hi = bisect_right(ends, start), bisect_left(starts, end)
                matches.append(dict(start=start, end=end,
                                    span_ids=[span['span_id'] for span in source['spans'][lo:hi]]))
                start = body.find(quote, start + 1)
            if not matches:
                raise ValueError('引文未逐字出现在冻结来源')
            results[index] = dict(event_id=alias, quote=quote, body_sha256=source['body_sha256'],
                                  matches=matches, unique_location=len(matches) == 1,
                                  offset_unit='unicode_codepoints', semantic_support_verified=False,
                                  model_exposure_verified=False)
    return results
