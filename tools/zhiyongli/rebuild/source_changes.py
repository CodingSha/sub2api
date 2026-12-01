"""用来源语义定位新增与修订；内部导入编号变化不等于新行为。"""
from collections import Counter
from contextlib import closing
import json
from pathlib import Path
import sqlite3

from .evidence import Evidence
from .execution import audit
from .timeline import digest


def signature(row):
    # 这四项仅是本次导入的定位信息；其余正文、时间、主体及解释全部参与比较。
    return digest({key: row[key] for key in row.keys() if key not in {'id', 'request_row', 'revision', 'capture_id'}})


def read(evidence, cursor=0):
    if type(cursor) is not int or cursor < 0:
        raise ValueError('来源变化分页位置无效')
    plan = evidence.directory / 'prior-task-memory.json'
    for parent in json.loads(plan.read_text()) if plan.exists() else []:
        directory = Path(parent['directory'])
        candidate = json.loads((directory / 'submitted.json').read_text())
        if digest(candidate) != parent['candidate_sha256']:
            raise ValueError('来源变化父候选摘要不符')
        original = Evidence(directory)
        try:
            ignored = {'case_id', 'timeline', 'source_complete', 'records'}
            if ({key: value for key, value in original.manifest.items() if key not in ignored}
                    != {key: value for key, value in evidence.manifest.items() if key not in ignored}):
                continue
            if not audit(directory)['ready_for_semantic_review']:
                raise ValueError('来源变化父执行未完成')
            remaining = Counter(signature(original._row(key)) for key in original.allowed)
            changed = []
            for key in evidence.allowed:
                stamp = signature(evidence._row(key))
                if remaining[stamp]:
                    remaining[stamp] -= 1
                else:
                    changed.append(evidence.reverse[key])
            return page(evidence, changed, sum(remaining.values()), parent['candidate_sha256'], cursor)
        finally:
            original.close()
    return dict(available=False, records=[], candidates=[], contexts=[], next_cursor=None,
                limitation='没有同人同周期的完整准备来源，使用全量目录及检索；不能据此认定无新增。')


def page(evidence, changed, removed, parent_sha, cursor):
    with closing(sqlite3.connect(evidence.directory / 'task-index.sqlite')) as db:
        db.row_factory = sqlite3.Row
        document_ids = {}
        contexts = {}
        requests = set()
        for alias in changed:
            row = evidence._row(alias)
            requests.add(row['request_row'])
            key = ('session', row['session_id']) if row['session_id'] is not None else ('request', row['request_row'])
            contexts[key] = alias
            record = db.execute('SELECT document FROM records WHERE alias=? AND candidate=1', (alias,)).fetchone()
            if record and record['document'] is not None:
                document_ids.setdefault(record['document'], []).append(alias)
        candidates = []
        for identity, aliases in list(document_ids.items())[cursor:cursor + 12]:
            row = db.execute('SELECT preview,chars FROM documents WHERE id=?', (identity,)).fetchone()
            candidates.append(dict(input_id=aliases[0], preview=row['preview'][:160], chars=row['chars'],
                                   occurrence_ids=aliases[:6], occurrences=len(aliases)))
    # 新增内容可能只有AI/工具反馈，因此另列请求入口，不能只看新增用户正文。
    anchors = list(contexts.values())
    total = max(len(document_ids), len(anchors))
    return dict(available=True, parent_candidate_sha256=parent_sha, records=[],
                added_or_revised_records=len(changed), removed_or_revised_records=removed,
                candidate_texts=len(document_ids), changed_requests=len(requests), changed_contexts=len(anchors), candidates=candidates,
                contexts=[evidence._view_header(evidence._row(alias)) for alias in anchors[cursor:cursor + 12]],
                next_cursor=cursor + 12 if cursor + 12 < total else None,
                limitation='只提供变化导航，不是事实引文或行为归属；包含AI/工具新增反馈。全量来源仍可检索，旧判断不在本工具中复用。')
