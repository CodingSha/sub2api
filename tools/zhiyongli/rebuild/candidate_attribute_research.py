"""隔离的逐属性研究队列；不接入正式评分，判断必须绑定实际模型请求中的原文。"""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys

from .analysis import fields, text
from .candidate_source_context import heading_windows
from .inventory import save
from .timeline import digest


STAGED = 'attribute-research-staged.json'
FULL_SOURCE_CONTRACT = 'attribute-research-full-source-20261209.1'


def inputs(directory):
    packet = json.loads((directory/'input.json').read_text())
    if (packet.get('research_only') is not True or packet.get('production_import_allowed') is not False
            or packet.get('score_changes_allowed') is not False
            or packet.get('sha256') != digest({k: v for k, v in packet.items() if k != 'sha256'})):
        raise ValueError('只接受摘要完整且禁止评分和生产导入的研究包')
    if packet.get('source_delivery_contract') not in {None, FULL_SOURCE_CONTRACT}:
        raise ValueError('未登记的研究来源交付合同')
    ids = [row['id'] for row in packet['attributes']]
    if (not ids or len(ids) != len(set(ids)) or type(packet['batch_size']) is not int
            or not 1 <= packet['batch_size'] <= 8):
        raise ValueError('属性编号或研究批量参数无效')
    sources = {}
    for source in packet['sources']:
        if source['event_id'] in sources:
            raise ValueError('原文记录编号重复')
        cursor = 0
        span_ids = set()
        for span in source['spans']:
            if (span['start'] != cursor or span['end'] != cursor+len(span['text'])
                    or not span['span_id'] or span['span_id'] in span_ids):
                raise ValueError('研究原文窗口不连续')
            span_ids.add(span['span_id'])
            cursor = span['end']
        body = ''.join(span['text'] for span in source['spans'])
        if hashlib.sha256(body.encode()).hexdigest() != source['body_sha256']:
            raise ValueError('研究原文摘要不符')
        sources[source['event_id']] = source
    return packet, sources


def staged(directory, packet):
    path = directory/STAGED
    value = json.loads(path.read_text()) if path.exists() else dict(input_sha256=packet['sha256'], findings={})
    if value['input_sha256'] != packet['sha256'] or not set(value['findings']) <= {r['id'] for r in packet['attributes']}:
        raise ValueError('研究检查点不属于本次冻结属性清单')
    return value


def next_batch(directory, packet):
    stored = staged(directory, packet)['findings']
    pending = [row for row in packet['attributes'] if row['id'] not in stored]
    result = dict(attributes=pending[:packet['batch_size']], completed=len(stored), total=len(packet['attributes']),
                  complete=not pending, limitation='批量仅控制请求容量；全部属性保留，完成数不表示语义正确。')
    if packet.get('source_delivery_contract') == FULL_SOURCE_CONTRACT:
        pages = material_pages(packet)
        result['source_delivery'] = dict(contract=FULL_SOURCE_CONTRACT, total_pages=len(pages),
                                         required_pages=list(range(len(pages))),
                                         limitation='每次新上下文先交付全部冻结来源，再保存判断；原文已交付不证明理解正确。')
    return result


def material_pages(packet):
    """按完整原文窗口顺序分页；不按待核属性选源或删去不利材料。"""
    upper_bound = sum(len(source['spans']) for source in packet['sources'])
    pages = []
    records = []
    for source in packet['sources']:
        for span in source['spans']:
            proposed = deepcopy(records)
            if not proposed or proposed[-1]['event_id'] != source['event_id']:
                proposed.append(dict(event_id=source['event_id'], body_sha256=source['body_sha256'], spans=[]))
            proposed[-1]['spans'].append(span)
            envelope = dict(records=proposed, page=upper_bound, total_pages=upper_bound,
                            source_delivery_contract=FULL_SOURCE_CONTRACT)
            if len(json.dumps(envelope, ensure_ascii=False).encode()) > 22000:
                if not records:
                    raise ValueError('单一冻结来源窗口超出交付容量，须另建有原件关系的窗口修订')
                pages.append(records)
                records = [dict(event_id=source['event_id'], body_sha256=source['body_sha256'], spans=[span])]
                envelope['records'] = records
                if len(json.dumps(envelope, ensure_ascii=False).encode()) > 22000:
                    raise ValueError('单一冻结来源窗口超出交付容量，须另建有原件关系的窗口修订')
            else:
                records = proposed
    if records:
        pages.append(records)
    return [dict(records=rows, page=index, total_pages=len(pages), source_delivery_contract=FULL_SOURCE_CONTRACT)
            for index, rows in enumerate(pages)]


def material_records(source, start, end):
    body = ''.join(row['text'] for row in source['spans'])
    wanted = [dict(start=start, end=end), *heading_windows(body, start, end)]
    spans = [row for row in source['spans']
             if any(row['start'] < window['end'] and row['end'] > window['start'] for window in wanted)]
    return dict(event_id=source['event_id'], body_sha256=source['body_sha256'], spans=spans)


def search(packet, sources, args):
    fields(args, ('terms', 'cursor'))
    terms, cursor = args['terms'], args['cursor']
    if (not isinstance(terms, list) or not 1 <= len(terms) <= 5 or type(cursor) is not int or cursor < 0):
        raise ValueError('须提供逐字检索词及有效游标')
    for term in terms:
        text(term, 80)
    matches = []
    for source in sources.values():
        body = ''.join(row['text'] for row in source['spans'])
        for term in terms:
            start = body.find(term)
            while start >= 0:
                matches.append(dict(event_id=source['event_id'], term=term, start=start, end=start+len(term)))
                start = body.find(term, start+1)
    matches.sort(key=lambda row: (row['event_id'], row['start'], row['end'], row['term']))
    if cursor > len(matches):
        raise ValueError('检索游标越界')
    result = dict(matches=[], records=[], total_matches=len(matches), next_cursor=None,
                  limitation='仅逐字命中与原文标题上下文；未命中不证明事实不存在，命中不证明支持或已核全部来源。')
    records = {}
    index = cursor
    for match in matches[cursor:]:
        record = material_records(sources[match['event_id']], match['start'], match['end'])
        proposed = dict(records)
        proposed[digest(record)] = record
        candidate = dict(result, matches=result['matches']+[match], records=list(proposed.values()),
                         next_cursor=index+1 if index+1 < len(matches) else None)
        if len(json.dumps(candidate, ensure_ascii=False).encode()) > 22000:
            if not result['matches']:
                raise ValueError('单一原文命中超出交付容量')
            break
        records = proposed
        result = candidate
        index += 1
        if len(result['matches']) == 8:
            break
    result['next_cursor'] = index if index < len(matches) else None
    return result


def delivered_material(directory, packet, sources):
    """读取当前请求实发的工具正文；服务端生成了读取结果不等于模型已经收到。"""
    state = json.loads((directory/'run-state.json').read_text())
    number = state['requests']
    payload = json.loads((directory/f'request-{number}.json').read_text())['payload']
    seen = set()
    covered = set()
    targets = set()
    actual_targets = {row['id']: row for row in packet['attributes']}
    for message in payload['messages']:
        if message.get('role') != 'tool' or not isinstance(message.get('content'), str):
            continue
        try:
            result = json.loads(message['content'])
        except ValueError:
            continue
        if not isinstance(result, dict):
            continue
        batch = result.get('next_batch', result)
        if isinstance(batch, dict):
            for row in batch.get('attributes', []):
                if isinstance(row, dict) and actual_targets.get(row.get('id')) == row:
                    targets.add(row['id'])
        for record in result.get('records', []):
            source = sources.get(record.get('event_id'))
            if source is None or record.get('body_sha256') != source['body_sha256']:
                continue
            actual = {span['span_id']: span for span in source['spans']}
            for span in record.get('spans', []):
                if isinstance(span, dict) and actual.get(span.get('span_id')) == span:
                    covered.add((source['event_id'], span['span_id']))
                    if span['text'].strip():
                        seen.add((source['event_id'], span['span_id']))
    required = {(source['event_id'], span['span_id']) for source in sources.values() for span in source['spans']}
    return number, seen, targets, sorted(required-covered)


def save_findings(directory, packet, sources, args):
    fields(args, ('findings',))
    rows = args['findings']
    if not isinstance(rows, list) or not 1 <= len(rows) <= packet['batch_size']:
        raise ValueError('本次提交数量超过研究批量合同')
    stored = staged(directory, packet)
    allowed = {row['id']: row for row in next_batch(directory, packet)['attributes']}
    number, delivered, targets, missing = delivered_material(directory, packet, sources)
    incoming = {}
    for row in rows:
        fields(row, ('attribute_id', 'verdict', 'scope_relation', 'source_statement', 'source_refs', 'counterexample', 'reason'))
        key = row['attribute_id']
        if key in incoming:
            raise ValueError('属性重复提交')
        old = stored['findings'].get(key)
        if old:
            if old['arguments'] != row:
                raise ValueError('研究判断已经保存，不覆盖旧意见')
            incoming[key] = old
            continue
        if key not in allowed:
            raise ValueError('只能处置当前冻结批次的属性')
        if key not in targets:
            raise ValueError('待核属性尚未进入本次实际模型请求，先读取当前批次')
        if packet.get('source_delivery_contract') == FULL_SOURCE_CONTRACT and missing:
            raise ValueError('全部来源原文尚未进入当前实际模型请求；先read_material_page交付全部页面，'
                             '不能以检索首屏代表完整来源；未交付窗口数='+str(len(missing)))
        if row['verdict'] not in {'supported', 'not_entailed', 'uncertain', 'not_factual'}:
            raise ValueError('研究关系状态无效')
        if row['scope_relation'] not in {'matched', 'mismatched', 'unresolved'}:
            raise ValueError('对象范围状态无效')
        text(row['reason'], 1000)
        for field in ('source_statement', 'counterexample'):
            if row[field] is not None:
                text(row[field], 1000)
        if not isinstance(row['source_refs'], list) or len(row['source_refs']) > 3:
            raise ValueError('来源引用数量无效')
        for ref in row['source_refs']:
            fields(ref, ('event_id', 'span_id'))
            if (ref['event_id'], ref['span_id']) not in delivered:
                raise ValueError('来源原文尚未进入本次实际模型请求；先检索或读取，再明确提交引用')
        if row['verdict'] == 'supported' and (row['scope_relation'] != 'matched' or not row['source_refs']
                                              or row['source_statement'] is None or row['counterexample'] is not None):
            raise ValueError('认可须有匹配对象、实际来源及已排除的反例，不能覆盖范围未知')
        if row['verdict'] == 'not_entailed' and row['counterexample'] is None:
            raise ValueError('未蕴含须给出来源可成立而该属性不成立的具体情形，不当成事实为假')
        if row['verdict'] == 'not_factual' and allowed[key]['purpose'] == 'claim':
            raise ValueError('事实命题不能仅因位于标题或表格而当成结构文字排除')
        incoming[key] = dict(arguments=deepcopy(row), judgment_directory=str(directory.resolve()),
                             request=number, arguments_sha256=digest(row))
    stored['findings'].update(incoming)
    save(directory/STAGED, stored)
    return dict(saved=list(incoming), next_batch=next_batch(directory, packet))


def dispatch(directory, operation, args):
    directory = Path(directory)
    packet, sources = inputs(directory)
    if (directory/'submitted.json').exists():
        raise ValueError('研究已封存，不重新执行或改写')
    if operation == 'next':
        fields(args, ())
        return next_batch(directory, packet)
    if operation == 'search':
        return search(packet, sources, args)
    if operation == 'source_page':
        fields(args, ('page',))
        if packet.get('source_delivery_contract') != FULL_SOURCE_CONTRACT:
            raise ValueError('旧研究输入未启用完整来源交付合同，不重新解释旧试验')
        pages = material_pages(packet)
        if type(args['page']) is not int or not 0 <= args['page'] < len(pages):
            raise ValueError('研究来源页码无效')
        return pages[args['page']]
    if operation == 'read':
        fields(args, ('event_id', 'start', 'max_chars'))
        source = sources.get(args['event_id'])
        if source is None or type(args['start']) is not int or type(args['max_chars']) is not int or not 1 <= args['max_chars'] <= 4000:
            raise ValueError('只能读取本研究来源和有效窗口')
        total = sum(len(span['text']) for span in source['spans'])
        if not 0 <= args['start'] < total:
            raise ValueError('读取窗口越界')
        result = dict(records=[material_records(source, args['start'], min(total, args['start']+args['max_chars']))])
        if len(json.dumps(result, ensure_ascii=False).encode()) > 22000:
            raise ValueError('读取窗口超过交付容量，请缩小窗口')
        return result
    if operation == 'save':
        return save_findings(directory, packet, sources, args)
    if operation != 'finish':
        raise ValueError('未知研究操作')
    fields(args, ('limitations',))
    if not isinstance(args['limitations'], list):
        raise ValueError('研究限制须显式提交为列表')
    if not next_batch(directory, packet)['complete']:
        raise ValueError('全部冻结属性尚未处置，不能提交')
    for limitation in args['limitations']:
        text(limitation, 700)
    result = dict(status='attribute_research_submitted', research_only=True, source_input_sha256=packet['sha256'],
                  findings=staged(directory, packet)['findings'], limitations=args['limitations'],
                  score_changes_allowed=False, production_import_allowed=False, semantic_correctness_verified=False)
    save(directory/'submitted.json', result)
    return dict(state=result['status'], completed=len(result['findings']), production_import_allowed=False)


if __name__ == '__main__':
    request = json.load(sys.stdin)
    print(json.dumps(dispatch(Path(sys.argv[1]), request['operation'], request['args']), ensure_ascii=False))
