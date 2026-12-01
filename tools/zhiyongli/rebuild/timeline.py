"""从来源索引增量还原可回查的事件；协议角色、发生时间和本人归属分开。"""
from contextlib import closing
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import resource
import sqlite3
import sys
import time
import zlib

from .inventory import save


VERSION = 'zhiyongli-timeline-20261127.1'
TEXT_TYPES = {'text', 'input_text', 'output_text'}
CALL_TYPES = {'tool_use', 'server_tool_use', 'function_call', 'custom_tool_call', 'mcp_tool_call'}
RESULT_TYPES = {'tool_result', 'function_call_output', 'custom_tool_call_output', 'mcp_tool_call_output'}


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                    separators=(',', ':')).encode()).hexdigest()


def text_value(value):
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, sort_keys=True)


def source_flag(value):
    """SQLite明确的0/1转布尔；缺失仍为未知，不把字符串等任意值当成真。"""
    if value is None or type(value) is bool:return value
    if type(value) is int and value in (0,1):return bool(value)
    raise ValueError('来源布尔标记不是明确的0/1、布尔或空值')


def complete_prefix_fields(text):
    """只恢复截断JSON中已完整闭合的顶层值，不修补尾部、不猜测缺失字段。"""
    decoder=json.JSONDecoder();position=0;result={}
    def space(index):
        while index<len(text) and text[index].isspace():index+=1
        return index
    position=space(position)
    if position>=len(text) or text[position]!='{':return result
    position+=1
    for _ in range(32):
        try:
            key,end=decoder.raw_decode(text,space(position))
            if not isinstance(key,str):break
            if key in result:return {}
            position=space(end)
            if position>=len(text) or text[position]!=':':break
            start=space(position+1);value,end=decoder.raw_decode(text,start)
        except (ValueError,RecursionError):break
        position=space(end)
        if position<len(text) and text[position] not in ',}':break
        result[key]=dict(value=value,start=start,end=end)
        if position>=len(text) or text[position]!=',':break
        position+=1
    return result


def extract(text, side,*,framing=False,truncated=False,client=None):
    """只解码已知协议合同；未知结构保留，不按关键词删人话或认领作者。"""
    result = []

    def add(value, pointer, role, kind='text', placement='unknown', call_id=None, tool_name=None,
            representation='string_value', issues=None,source_fragment=None):
        actor = 'candidate_user' if role == 'user' and kind == 'text' else (
            'assistant' if role == 'assistant' else 'tool' if kind == 'tool_result' else 'context')
        result.append(dict(pointer=pointer, protocol_role=role, kind=kind, actor_class=actor,
                           placement=placement, text=text_value(value), call_id=call_id,
                           tool_name=tool_name, representation=representation, issues=issues or [],
                           restricted=kind == 'reasoning'))
        if source_fragment is not None:result[-1]['source_fragment']=source_fragment

    def block(value, pointer, role, placement):
        if isinstance(value, str):
            add(value, pointer, role, placement=placement)
            return
        if isinstance(value, list):
            for index, item in enumerate(value):
                block(item, pointer+'/'+str(index), role, placement)
            return
        if not isinstance(value, dict):
            add(value, pointer, 'unknown', 'opaque', placement, representation='json_value',
                issues=['unsupported_content'])
            return
        kind = value.get('type')
        if kind in TEXT_TYPES and isinstance(value.get('text'), str):
            add(value['text'], pointer+'/text', role, placement=placement)
        elif kind in CALL_TYPES:
            call_id = value.get('call_id') if 'call_id' in value else value.get('id')
            add(value, pointer, 'assistant', 'tool_call', placement, call_id, value.get('name'), 'json_value')
        elif kind in RESULT_TYPES:
            call_id = value.get('tool_use_id') if 'tool_use_id' in value else value.get('call_id')
            add(value, pointer, 'tool', 'tool_result', placement, call_id, representation='json_value')
        elif kind in {'thinking', 'redacted_thinking', 'reasoning'}:
            add(value, pointer, 'assistant', 'reasoning', placement, representation='json_value')
        else:
            add(value, pointer, role, 'non_text', placement, representation='json_value',
                issues=['unsupported_content_block'])

    def message(value, pointer, placement):
        if not isinstance(value, dict):
            block(value, pointer, 'unknown', placement)
            return
        role = value.get('role', 'unknown')
        if role not in {'user', 'assistant', 'system', 'developer', 'tool'}:
            role = 'unknown'
        if value.get('type') in CALL_TYPES | RESULT_TYPES | {'reasoning'}:
            block(value, pointer, role, placement)
        elif role == 'tool':
            add(value.get('content'), pointer+'/content', role, 'tool_result', placement,
                value.get('tool_call_id'), value.get('name'),
                'string_value' if isinstance(value.get('content'), str) else 'json_value')
        else:
            if 'content' in value:
                block(value['content'], pointer+'/content', role, placement)
            if isinstance(value.get('tool_calls'), list):
                for index, call in enumerate(value['tool_calls']):
                    if isinstance(call, dict):
                        function = call.get('function', {})
                        add(call, pointer+'/tool_calls/'+str(index), 'assistant', 'tool_call',
                            placement, call.get('id'), function.get('name') if isinstance(function, dict) else None,
                            'json_value')

    try:
        body = json.loads(text)
    except ValueError:
        body = None
    if framing and side=='request':
        agent=(client or {}).get('user_agent') or ''
        marker='\n\n---\nThe message the user is writing right now, cut at the cursor:\n'
        if (agent.startswith('deepseek-harness/') and 'dsh-profile/desktop' in agent
                and text.startswith('assistant:') and marker in text):
            boundary=text.rfind(marker);start=boundary+len(marker)
            add(text[:boundary],'','unknown','context','client_draft_context',representation='text_slice',
                issues=['client_declared_unsent_draft'],source_fragment=dict(start=0,end=boundary,offset_unit='unicode_codepoints'))
            add(text[start:],'','user','draft','client_declared_unsent_draft',representation='text_slice',
                issues=['client_declared_unsent_draft'],source_fragment=dict(start=start,end=len(text),offset_unit='unicode_codepoints'))
            return result
        if body is None and truncated and text.lstrip().startswith(('{','[')):
            prefix=complete_prefix_fields(text)
            instruction=prefix.get('instructions')
            if isinstance(prefix.get('model',{}).get('value'),str) and instruction and isinstance(instruction['value'],str):
                add(instruction['value'],'/instructions','system','text','declared_framing',representation='json_prefix_string',
                    issues=['truncated_protocol_payload'],source_fragment=dict(start=instruction['start'],end=instruction['end'],
                    offset_unit='unicode_codepoints',decoding='json_string'))
            add(text,'','unknown','opaque','incomplete_capture',issues=['incomplete_structured_capture'])
            return result
    if isinstance(body, dict) and isinstance(body.get('audit_events'), list):
        for index, item in enumerate(body['audit_events']):
            pointer = '/audit_events/'+str(index)
            if not isinstance(item, dict) or not isinstance(item.get('text'), str):
                add(item, pointer, 'unknown', 'opaque', representation='json_value',
                    issues=['unsupported_audit_event'])
                continue
            kind = item.get('kind')
            role = {'user':'user', 'assistant':'assistant', 'tool_call':'assistant', 'tool_result':'tool'}.get(kind, 'unknown')
            event_kind = kind if kind in {'tool_call', 'tool_result'} else 'text' if role != 'unknown' else 'opaque'
            call_id = tool_name = None
            # 只读取采集器明确生成的工具头部，不扫描正文中的同名文字。
            if event_kind in {'tool_call', 'tool_result'}:
                header = item['text'].split('\n\n', 1)[0].splitlines()
                for line in header:
                    if line.startswith('Call ID: '):call_id = line[len('Call ID: '):]
                    if line.startswith('Tool: '):tool_name = line[len('Tool: '):]
            add(item['text'], pointer+'/text', role, event_kind, 'capture_projection', call_id, tool_name,
                issues=[] if role != 'unknown' else ['unsupported_audit_kind'])
    elif isinstance(body, dict) and (isinstance(body.get('messages'), list) or 'input' in body):
        field = 'messages' if isinstance(body.get('messages'), list) else 'input'
        values = body[field]
        if isinstance(values, str):
            add(values, '/'+field, 'user', placement='payload_tail')
        elif isinstance(values, list):
            for index, value in enumerate(values):
                message(value, '/'+field+'/'+str(index), 'payload_tail' if index == len(values)-1 else 'payload_history')
        else:
            add(values, '/'+field, 'unknown', 'opaque', representation='json_value', issues=['unsupported_input'])
        if 'instructions' in body:
            block(body['instructions'], '/instructions', 'system', 'background')
        if 'metadata' in body:
            add(body['metadata'], '/metadata', 'unknown', 'metadata', 'background', representation='json_value')
    elif isinstance(body, dict) and isinstance(body.get('message'), dict) and 'role' in body['message']:
        # 客户端转录中的user可能只承载tool_result，不能整体记为本人输入。
        message(body['message'], '/message', 'transcript_occurrence')
    elif side == 'response' and isinstance(body, dict) and isinstance(body.get('output'), list):
        for index, value in enumerate(body['output']):
            message(value, '/output/'+str(index), 'response_capture')
    elif side == 'response' and isinstance(body, dict) and isinstance(body.get('choices'), list):
        for index, choice in enumerate(body['choices']):
            if isinstance(choice, dict) and isinstance(choice.get('message'), dict):
                message(choice['message'], '/choices/'+str(index)+'/message', 'response_capture')
            else:
                add(choice, '/choices/'+str(index), 'unknown', 'opaque', representation='json_value')
    elif side == 'response' and text.lstrip().startswith(('event:', 'data:')):
        completed = []
        for index, frame in enumerate(text.replace('\r\n', '\n').split('\n\n')):
            data = '\n'.join(line[5:].lstrip(' ') for line in frame.splitlines() if line.startswith('data:'))
            if not data or data == '[DONE]':continue
            try:
                value = json.loads(data)
            except ValueError:
                continue
            if isinstance(value, dict) and value.get('type') == 'response.completed' and isinstance(value.get('response'), dict):
                completed.append((index, value['response']))
        if len(completed) == 1 and isinstance(completed[0][1].get('output'), list):
            frame, value = completed[0]
            for index, item in enumerate(value['output']):
                message(item, '/sse/'+str(frame)+'/data/response/output/'+str(index), 'response_capture')
        else:
            add(text, '', 'unknown', 'opaque_response', issues=['sse_without_unique_complete_response'])
    else:
        # 普通采集文本只能作候选；未知JSON也可能是用户粘贴的数据，保留原样待核。
        add(text, '', ('user' if side == 'request' else 'assistant') if not isinstance(body, (dict, list)) else 'unknown',
            'text' if not isinstance(body, (dict, list)) else 'opaque',
            'capture_projection' if side == 'request' else 'response_capture',
            issues=['capture_is_not_full_conversation'] if side == 'request' else [])
    if not result:
        add(text, '', 'unknown', 'opaque', issues=['empty_or_unsupported_protocol'])
    return result


SCHEMA = '''
    PRAGMA journal_mode=WAL;
    PRAGMA cache_size=-16384;
    CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS processed(request_row INTEGER PRIMARY KEY,revision TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS bodies(sha256 TEXT PRIMARY KEY,chars INTEGER,compressed BLOB NOT NULL);
    CREATE TABLE IF NOT EXISTS events(id TEXT PRIMARY KEY,request_row INTEGER,revision TEXT,
        user_id TEXT,session_id TEXT,capture_id INTEGER,request_id TEXT,captured_at TEXT,
        at_epoch REAL,side TEXT,frame_index INTEGER,position INTEGER,pointer TEXT,
        protocol_role TEXT,kind TEXT,actor_class TEXT,placement TEXT,call_id TEXT,
        tool_name TEXT,body_sha256 TEXT,frame_sha256 TEXT,metadata TEXT,active INTEGER NOT NULL);
    CREATE INDEX IF NOT EXISTS event_user_time ON events(user_id,at_epoch,request_row,position);
    CREATE INDEX IF NOT EXISTS event_session ON events(user_id,session_id,active);
    CREATE INDEX IF NOT EXISTS event_tool ON events(user_id,session_id,call_id,active);
    CREATE INDEX IF NOT EXISTS event_request ON events(request_row,active);
    CREATE TABLE IF NOT EXISTS invalidations(id INTEGER PRIMARY KEY,request_row INTEGER,
        previous_revision TEXT,current_revision TEXT,reason TEXT);
'''


def source_text(db, sha):
    row = db.execute('SELECT compressed FROM texts WHERE sha256=?', (sha,)).fetchone()
    if row is None:raise ValueError('来源正文缺失')
    raw = zlib.decompress(row[0])
    if hashlib.sha256(raw).hexdigest() != sha:raise ValueError('来源正文签名不符')
    return raw.decode('utf-8')


def build(source, database, output, *, user_id=None, limit=None):
    """每条请求原子处理，重复运行复用；修订使旧事件失效但保留历史。"""
    database.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    started = time.monotonic()
    counts = Counter()
    with closing(sqlite3.connect('file:'+str(source.resolve())+'?mode=ro', uri=True)) as src, closing(sqlite3.connect(database)) as db:
        src.row_factory = sqlite3.Row
        db.executescript(SCHEMA)
        identity = json.dumps(dict(source=str(source.resolve()), parser=VERSION), sort_keys=True)
        prior = db.execute("SELECT value FROM settings WHERE key='identity'").fetchone()
        if prior and prior[0] != identity:raise ValueError('来源路径或解析版本变化，须建立新时间线索引')
        db.execute("INSERT OR IGNORE INTO settings VALUES('identity',?)", (identity,))
        query = 'SELECT r.*,c.sha256 AS capture_sha,c.metadata AS capture_meta FROM requests r JOIN captures c ON c.id=r.capture_id'
        args = ()
        if user_id is not None:query += ' WHERE r.user_id=?';args = (user_id,)
        query += ' ORDER BY r.id'
        if limit is not None:
            if type(limit) is not int or limit < 1:raise ValueError('条数上限非法')
            query += ' LIMIT ?';args += (limit,)
        for row in src.execute(query, args):
            responses = [dict(r) for r in src.execute('SELECT * FROM responses WHERE capture_id=? AND request_id=? ORDER BY entry_index',
                                                      (row['capture_id'], row['request_id']))]
            paired = set(json.loads(row['response_indices']))
            responses = [r for r in responses if r['entry_index'] in paired]
            revision = digest(dict(version=VERSION, request=dict(row), responses=responses))
            previous = db.execute('SELECT revision FROM processed WHERE request_row=?', (row['id'],)).fetchone()
            counts['scanned_requests'] += 1
            if previous and previous[0] == revision:
                counts['reused_requests'] += 1
                continue
            db.execute('SAVEPOINT request_parse')
            try:
                if previous:
                    db.execute('UPDATE events SET active=0 WHERE request_row=?', (row['id'],))
                    db.execute('INSERT INTO invalidations(request_row,previous_revision,current_revision,reason) VALUES(?,?,?,?)',
                               (row['id'], previous[0], revision, 'source_revision'))
                    counts['revised_requests'] += 1
                meta = json.loads(row['capture_meta'])
                frames = [('request', row['request_index'], row['content_sha256'], row['truncated'], json.loads(row['problems']))]
                for response in responses:
                    detail = json.loads(response['metadata'])
                    truncated = detail.get('truncated', meta['response_truncated'])
                    frames.append(('response', response['entry_index'], response['content_sha256'], truncated, []))
                for side, frame_index, sha, truncated, problems in frames:
                    if sha is None:continue
                    for position, event in enumerate(extract(source_text(src, sha), side)):
                        raw = event.pop('text').encode()
                        body_sha = hashlib.sha256(raw).hexdigest()
                        db.execute('INSERT OR IGNORE INTO bodies VALUES(?,?,?)', (body_sha, len(raw.decode()), zlib.compress(raw, 1)))
                        key = digest([row['id'], revision, side, frame_index, position, event['pointer']])
                        event.update(attribution='unconfirmed', occurred_at=None, timestamp_basis='audit_capture',
                                     truncated=truncated, source_problems=problems,
                                     session_basis='captured_unverified' if row['session_id'] else 'missing')
                        values = (key, row['id'], revision, row['user_id'], row['session_id'], row['capture_id'],
                                  row['request_id'], row['at'], row['at_epoch'], side, frame_index, position,
                                  event['pointer'], event['protocol_role'], event['kind'], event['actor_class'],
                                  event['placement'], event['call_id'], event['tool_name'], body_sha, sha,
                                  json.dumps(event, ensure_ascii=False), 1)
                        db.execute('INSERT INTO events VALUES('+','.join('?' for _ in values)+
                                   ') ON CONFLICT(id) DO UPDATE SET active=1', values)
                        counts['events_written'] += 1
                db.execute('INSERT OR REPLACE INTO processed VALUES(?,?)', (row['id'], revision))
                db.execute('RELEASE request_parse')
                counts['processed_requests'] += 1
            except Exception:
                db.execute('ROLLBACK TO request_parse')
                db.execute('RELEASE request_parse')
                db.commit()
                raise
            if counts['processed_requests'] % 250 == 0:
                db.commit()
            if counts['scanned_requests'] % 10000 == 0:
                print(json.dumps(dict(counters=dict(counts))), flush=True)
        db.commit()
        total = dict(db.execute('SELECT kind,count(*) FROM events WHERE active=1 GROUP BY kind'))
        db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    result = dict(version=VERSION, complete=True, counters=dict(counts), active_events_by_kind=total,
                  elapsed_seconds=round(time.monotonic()-started, 3),
                  maximum_rss_bytes=rss if sys.platform == 'darwin' else rss*1024,
                  database_bytes=database.stat().st_size, semantic_attribution_complete=False)
    save(output, result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--database', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--user-id')
    parser.add_argument('--limit', type=int)
    args = parser.parse_args()
    print(json.dumps(build(args.source, args.database, args.output, user_id=args.user_id, limit=args.limit)))


if __name__ == '__main__':main()
