"""全量周期任务导航：所有记录保留，候选输入全文检索，原文按需读取。"""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import re
import zlib

from .evidence import Evidence
from .inventory import save
from .sampling import control_navigation_hint
from .timeline import digest

VERSION='zhiyongli-task-index-20261129.1'


def agent_envelope(body):
    """明确的框架消息封套来自Agent；封套内指令不能变成当前用户本人行为。"""
    return bool(re.match(r'^Agent session-[0-9a-fA-F-]{36} sent a message:',body.lstrip())
        or body.lstrip().startswith(('Team message from ','<teammate-message')))


def build(scope):
    scope=Path(scope);target=scope/'task-index.sqlite'
    evidence=Evidence(scope)
    try:
        if target.exists():
            with closing(sqlite3.connect(target)) as db:
                stamp=db.execute('SELECT value FROM settings WHERE key="case_id"').fetchone()
                ready=db.execute('SELECT value FROM settings WHERE key="ready"').fetchone()
                if not stamp or stamp[0]!=evidence.manifest['case_id'] or not ready:
                    raise ValueError('任务索引未封口或对应不同来源，不能复用')
            return json.loads((scope/'task-index.json').read_text())
        building=scope/'task-index.building.sqlite'
        for suffix in ('','-wal','-shm'):(Path(str(building)+suffix)).unlink(missing_ok=True)
        with closing(sqlite3.connect(building)) as db:
            db.executescript('''
                PRAGMA journal_mode=WAL;
                CREATE TABLE settings(key TEXT PRIMARY KEY,value TEXT);
                CREATE TABLE records(alias TEXT PRIMARY KEY,event_id TEXT,request_row INTEGER,
                    session_id TEXT,at_epoch REAL,kind TEXT,candidate INTEGER,document INTEGER);
                CREATE INDEX by_request ON records(request_row);
                CREATE INDEX by_session ON records(session_id,at_epoch);
                CREATE INDEX by_time ON records(at_epoch);
                CREATE TABLE documents(id INTEGER PRIMARY KEY,signature TEXT UNIQUE,alias TEXT,
                    chars INTEGER,control_hint INTEGER,preview TEXT,occurrences INTEGER DEFAULT 1);
                CREATE VIRTUAL TABLE search USING fts5(body,tokenize='trigram',detail=none,columnsize=0);
            ''')
            db.execute('INSERT INTO settings VALUES("case_id",?)',(evidence.manifest['case_id'],))
            documents={};inputs=0
            for alias,event_id in evidence.aliases.items():
                row=evidence._row(alias);header=evidence._header(row)
                candidate=header['requires_input_attribution'] and not header['restricted']
                doc_id=None
                if candidate:
                    inputs+=1
                    # 相同正文只合并导航展示，所有出现及其独立上下文仍可读取，不合并本人行为。
                    signature=digest([row['body_sha256'],row['protocol_role'],row['kind'],row['placement']])
                    doc_id=documents.get(signature)
                    if doc_id is None:
                        body=zlib.decompress(evidence.db.execute('SELECT compressed FROM bodies WHERE sha256=?',
                            (row['body_sha256'],)).fetchone()[0]).decode()
                        preview=body[:700] if len(body)<1400 else body[:500]+'\n…\n'+body[-200:]
                        cursor=db.execute('INSERT INTO documents(signature,alias,chars,control_hint,preview) VALUES(?,?,?,?,?)',
                            (signature,alias,row['chars'],int(control_navigation_hint(body)),preview))
                        doc_id=cursor.lastrowid;documents[signature]=doc_id
                        db.execute('INSERT INTO search(rowid,body) VALUES(?,?)',(doc_id,body))
                    else:db.execute('UPDATE documents SET occurrences=occurrences+1 WHERE id=?',(doc_id,))
                db.execute('INSERT INTO records VALUES(?,?,?,?,?,?,?,?)',
                    (alias,event_id,row['request_row'],row['session_id'],row['at_epoch'],row['kind'],int(candidate),doc_id))
            db.execute('INSERT INTO settings VALUES("ready","1")');db.commit()
            counts=dict(source_records=len(evidence.allowed),candidate_inputs=inputs,unique_input_texts=len(documents),
                control_hint_texts=db.execute('SELECT count(*) FROM documents WHERE control_hint=1').fetchone()[0])
            db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
        value=dict(version=VERSION,case_id=evidence.manifest['case_id'],**counts,
            full_text_search='all_candidate_input_texts',
            limitation='导航合并相同正文以减少重复阅读，不据此合并任务、行为或本人归属；AI与工具原文可按请求/会话/时间邻接补读。')
        save(scope/'task-index.json',value);building.replace(target);return value
    finally:evidence.close()


def page(evidence,cursor=0,limit=12,terms=None):
    if type(cursor) is not int or cursor<0 or type(limit) is not int or not 1<=limit<=16:
        raise ValueError('任务目录分页参数无效')
    with closing(sqlite3.connect(evidence.directory/'task-index.sqlite')) as db:
        db.row_factory=sqlite3.Row;params=[];where=''
        if terms is not None:
            if not isinstance(terms,list) or not 1<=len(terms)<=5 or any(not isinstance(t,str) or not 2<=len(t)<=80 for t in terms):
                raise ValueError('检索须提供1至5个、每个2至80字的具体检索词')
            where='WHERE d.id IN (SELECT rowid FROM search WHERE '+ ' OR '.join('body LIKE ?' for _ in terms)+')'
            params=['%'+term.replace('\\','\\\\').replace('%','\\%').replace('_','\\_')+'%' for term in terms]
            # LIKE用于中文两字和路径片段，搜索输入始终通过参数绑定。
            where=where.replace('body LIKE ?','body LIKE ? ESCAPE \'\\\'')
        total=db.execute('SELECT count(*) FROM documents d '+where,params).fetchone()[0]
        rows=db.execute('SELECT d.*,(SELECT kind FROM records WHERE alias=d.alias) AS source_kind FROM documents d '+where+
            ' ORDER BY control_hint,(SELECT kind!="text" FROM records WHERE alias=d.alias),id LIMIT ? OFFSET ?',[*params,limit,cursor]).fetchall()
        result=[]
        for row in rows:
            aliases=[r[0] for r in db.execute('SELECT alias FROM records WHERE document=? ORDER BY at_epoch LIMIT 6',(row['id'],))]
            result.append(dict(input_id=row['alias'],chars=row['chars'],control_hint=bool(row['control_hint']),
                source_kind=row['source_kind'],preview=row['preview'][:160],occurrences=row['occurrences'],occurrence_ids=aliases))
    return dict(records=[],candidates=result,total=total,cursor=cursor,
        next_cursor=cursor+len(result) if cursor+len(result)<total else None,
        limitation='仅为来源导航，不是事实引文。control_hint只提示可能的自动控制，不能直接排除或认定本人。应打开完整过程后判断。')


def context(evidence,event_id,cursor=0,*,max_pieces=6,max_bytes=10000,compact=False,stable_order=False):
    row=evidence._row(event_id)
    with closing(sqlite3.connect(evidence.directory/'task-index.sqlite')) as db:
        db.row_factory=sqlite3.Row
        if row['session_id'] is not None:
            rows=db.execute('SELECT alias,at_epoch,request_row FROM records WHERE session_id=? ORDER BY at_epoch,rowid',
                (row['session_id'],)).fetchall()
            relation='same_session_navigation'
        else:
            rows=db.execute('SELECT alias,at_epoch,request_row FROM records WHERE at_epoch BETWEEN ? AND ? ORDER BY at_epoch,rowid',
                (row['at_epoch']-900,row['at_epoch']+900)).fetchall()
            relation='time_neighbours_unconfirmed'
        # 当前请求一定交付；周边仅是待Pi确认的线索，不能按时间直接合并目标。
        if stable_order and row['session_id'] is not None:
            # v116会话页采用固定时序；当前请求仍由候选入口另行交付，不能移动整页游标。
            pass
        elif not cursor:
            own=db.execute('SELECT alias,at_epoch,request_row FROM records WHERE request_row=? ORDER BY rowid',
                (row['request_row'],)).fetchall()
            others=[r for r in rows if r['request_row']!=row['request_row']]
            rows=[*own,*others]
        else:
            own=db.execute('SELECT alias,at_epoch,request_row FROM records WHERE request_row=? ORDER BY rowid',
                (row['request_row'],)).fetchall()
            rows=[*own,*[r for r in rows if r['request_row']!=row['request_row']]]
    selected=[];seen=set();canonical_anchor=None
    # 重复正文可复用导航，不将不同原文和不同反馈删除。
    for record in rows:
        source=evidence._row(record['alias'])
        if stable_order and canonical_anchor is None and not json.loads(source['metadata'])['restricted']:
            canonical_anchor=record['alias']
        signature=(source['body_sha256'],source['protocol_role'],source['kind'])
        if signature not in seen:selected.append(record['alias']);seen.add(signature)
    pieces=[];index=cursor
    while index<len(selected) and (max_pieces is None or len(pieces)<max_pieces):
        source=evidence._row(selected[index]);index+=1
        if json.loads(source['metadata'])['restricted']:continue
        group=evidence.edges(selected[index-1],350)
        pending=[dict(record,relation=relation,unread_middle=group['unread_middle']) for record in group['records']]
        measured=dict(records=[*pieces,*pending])
        if compact:
            from .candidate_wire import encode
            measured=encode(measured)
        if len(json.dumps(measured,ensure_ascii=False).encode())>max_bytes:
            index-=1;break
        pieces.extend(pending)
    result=dict(records=pieces,next_cursor=index if index<len(selected) else None,
        total_distinct_context_records=len(selected),anchor=evidence.reverse[row['id']],
        limitation='同请求、同会话和时间邻近关系均不自动证明同一任务；长文仅显示首尾，中间可用read_record补读。')
    if stable_order:
        identity=dict(case_id=evidence.manifest['case_id'],relation=relation,records=selected)
        if row['session_id'] is None:identity['anchor']=evidence.reverse[row['id']]
        result['session_navigation']=dict(
            id=digest(identity),
            canonical_anchor=canonical_anchor if row['session_id'] is not None else evidence.reverse[row['id']],
            anchor_independent=row['session_id'] is not None,cursor=cursor)
    return result
