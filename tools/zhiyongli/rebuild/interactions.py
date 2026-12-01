"""识别已配对的问答通道；协议tool结果仍保留原角色，不直接确认为本人。"""
import hashlib
import json
import zlib

POLICY = 'paired-ask-user-question-20261128.1'


def text(evidence, row):
    raw = zlib.decompress(evidence.db.execute('SELECT compressed FROM bodies WHERE sha256=?',
                                            (row['body_sha256'],)).fetchone()[0])
    if hashlib.sha256(raw).hexdigest() != row['body_sha256']:
        raise ValueError('问答来源正文摘要不符')
    return raw.decode()


def question_response(evidence, row):
    if (evidence.manifest.get('interaction_policy') != POLICY or row['kind'] != 'tool_result'
            or row['side'] != 'request' or not row['call_id']):
        return None
    cache = getattr(evidence, '_interaction_cache', None)
    if cache is None:
        cache = evidence._interaction_cache = {}
    if row['id'] in cache:
        return cache[row['id']]
    cache[row['id']] = None
    metadata = json.loads(row['metadata'])
    if metadata['restricted'] or metadata['truncated'] or row['chars'] > 16000:
        return None
    # 只接收同一次请求且在冻结范围内的唯一调用；相邻或同名不够。
    calls = [call for call in evidence.db.execute('''SELECT e.*,b.chars FROM events e JOIN bodies b
        ON b.sha256=e.body_sha256 WHERE e.request_row=? AND e.call_id=? AND e.kind='tool_call' AND e.active=1''',
        (row['request_row'], row['call_id'])) if call['id'] in evidence.allowed]
    if len(calls) != 1:
        return None
    call = evidence._row(calls[0]['id'])
    call_meta = json.loads(call['metadata'])
    if (call['tool_name'] != 'AskUserQuestion' or call['placement'] != 'capture_projection'
            or call_meta['restricted'] or call_meta['truncated'] or call['chars'] > 16000):
        return None
    invocation = text(evidence, call)
    reply = text(evidence, row)
    call_head = 'Tool: AskUserQuestion\nCall ID: '+row['call_id']+'\nType: function\n\n'
    reply_head = 'Call ID: '+row['call_id']+'\nType: tool_result\n\n'
    if not invocation.startswith(call_head) or not reply.startswith(reply_head):
        return None
    try:
        arguments = json.loads(invocation[len(call_head):])
        questions = arguments['questions']
        if (not isinstance(questions, list) or not 1 <= len(questions) <= 8
                or any(not isinstance(item, dict) or not isinstance(item.get('question'), str) for item in questions)):
            return None
        expected = {item['question'] for item in questions}
        if len(expected) != len(questions):
            return None
    except (ValueError, KeyError, TypeError):
        return None
    answers = []; seen = set(); position = len(reply_head)
    for line in reply[len(reply_head):].splitlines(keepends=True):
        stripped = line.strip()
        if not stripped.startswith('· ') or ' → ' not in stripped:
            return None
        question, answer = stripped[2:].split(' → ', 1)
        if question not in expected or question in seen or not answer.strip():
            return None
        seen.add(question)
        start = position+line.index(' → ')+3
        end = position+len(line.rstrip())
        answers.append(dict(span_id='A'+str(len(answers)+1), start=start, end=end, text=reply[start:end]))
        position += len(line)
    if seen != expected:
        return None
    result = dict(kind='user_question_response_candidate', tool_name='AskUserQuestion',
                  call_event_id=call['id'], answers=answers,
                  limitation='问答通道候选仍须归属确认；AI提出的问题和选项不等于本人设计。仅A编号片段是已返回的回答。')
    cache[row['id']] = result
    return result
