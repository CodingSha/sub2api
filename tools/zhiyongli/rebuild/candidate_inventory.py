"""程序盘点全量来源；重复正文只合并导航，不合并发生、任务或本人行为。"""
from collections import Counter, defaultdict

from .timeline import digest


VERSION='zhiyongli-source-routing-20261206.4'


def build(evidence):
    index=evidence.directory/'task-index.sqlite'
    from contextlib import closing
    import json
    import sqlite3
    # 按已冻结ID点查，避免对共享投影视图JOIN导致扫描整个历史库。
    # 索引在构建后即冻结；immutable避免macOS对残留空WAL/SHM误判为不可打开的只读库。
    with closing(sqlite3.connect(index.resolve().as_uri()+'?immutable=1',uri=True)) as db:
        db.row_factory=sqlite3.Row
        navigation=db.execute('SELECT * FROM records ORDER BY rowid').fetchall()
    if {row['event_id'] for row in navigation}!=set(evidence.allowed):
        raise ValueError('全量导航索引与冻结来源不一致')
    rows=[];documents={}
    for nav in navigation:
        source=evidence._row(nav['event_id'])
        header=evidence._header(source)
        expected_candidate=bool(header['requires_input_attribution'] and not header['restricted'])
        if (nav['alias']!=evidence.reverse[nav['event_id']] or bool(nav['candidate'])!=expected_candidate
                or any(nav[key]!=source[key] for key in ('request_row','session_id','kind'))):
            raise ValueError('导航元数据与冻结来源不一致')
        if expected_candidate:
            signature=tuple(source[key] for key in ('body_sha256','protocol_role','kind','placement'))
            if nav['document'] is None or documents.get(nav['document'],signature)!=signature:
                raise ValueError('正文导航错误合并了不同来源')
            documents[nav['document']]=signature
        rows.append(dict(nav,actor_class=source['actor_class'],restricted=json.loads(source['metadata'])['restricted']))
    by_request=defaultdict(list); text_groups={}; feedback=defaultdict(list); routing=Counter()
    for row in rows:
        by_request[row['request_row']].append(row['alias'])
        historical=evidence.allowed[row['event_id']].get('context_only',False)
        if historical:
            routing['historical_context_indexed']+=1
        elif row['restricted']:
            routing['restricted_indexed']+=1
        elif row['candidate']:
            routing['candidate_input_indexed']+=1
        elif row['actor_class'] in {'assistant','tool'}:
            routing['agent_feedback_indexed']+=1
        else:
            routing['other_source_indexed']+=1
        if row['candidate']:
            # 同正文合并导航；全部发生位置仍保留，不能推定是一次行为。
            key=row['document']
            text_groups.setdefault(key,[]).append(row)
        if not historical and not row['restricted'] and row['actor_class'] in {'assistant','tool'}:
            feedback[row['request_row']].append(row['alias'])
    groups={}
    for index, candidates in enumerate(text_groups.values()):
        first=candidates[0]
        canonical=first['alias']
        occurrence_ids=[row['alias'] for row in candidates]
        # 导航只交付正文窗口；补读入口保留同请求上下文与其余发生，不推定上下文相同。
        aliases=list(dict.fromkeys([canonical,*by_request[first['request_row']],*occurrence_ids]))
        groups['g'+str(index+1)]=dict(aliases=aliases,canonical=canonical,occurrence_ids=occurrence_ids,
            canonical_request_context_ids=[alias for alias in by_request[first['request_row']] if alias!=canonical],
            context_group='g'+digest(first['session_id'])[:12] if first['session_id'] is not None else None,
            context_count=len({row['session_id'] for row in candidates}),
            scope='text_navigation_with_selected_occurrences')
    frame=[dict(request_key=str(key),event_ids=aliases) for key,aliases in feedback.items()]
    return dict(version=VERSION,manifest_sha256=digest(evidence.manifest),groups=groups,
                routing=dict(routing),source_records=len(rows),feedback_frame=frame,
                feedback_request_groups=len(frame),candidate_navigation_groups=len(groups),
                limitation='全部来源已进入程序路由和检索索引。正文导航筛查不等于全部发生、上下文或任务已语义评审；AI与工具过程仍可补读和检索。')


def challenges(inventory, analysis, *, budget=8,alias_for_event=None):
    """冻结选材时确定未选反馈抽查，预算用于验收开销，不是评分样本门槛。"""
    alias_for_event=alias_for_event or {}
    used={alias_for_event.get(ref['event_id'],ref['event_id']) for task in analysis['tasks'] for fact in task['process'] for ref in fact['refs']}
    frame=[dict(row,source_kind='feedback') for row in inventory['feedback_frame'] if any(alias not in used for alias in row['event_ids'])]
    inputs=[dict(request_key='input:'+key,event_ids=[group['canonical']],source_kind='input')
            for key,group in inventory.get('groups',{}).items()
            if not used.intersection(group['occurrence_ids'])]
    seed=digest(dict(version=VERSION,manifest=inventory['manifest_sha256']))
    ordered=sorted(frame,key=lambda row:digest([seed,row['request_key']]))
    input_order=sorted(inputs,key=lambda row:digest([seed,row['request_key']]))
    # 两种来源各分配一半抽查开销，余量回填；8是资源预算，不是评分门槛。
    input_count=min(len(inputs),budget//2 if frame else budget)
    chosen=input_order[:input_count]+ordered[:budget-input_count]
    if len(chosen)<budget:
        chosen+=input_order[input_count:input_count+budget-len(chosen)]
    return dict(seed=seed,frame_size=len(frame)+len(inputs),input_frame_size=len(inputs),feedback_frame_size=len(frame),audit_budget=budget,
                samples=[dict(row,event_ids=[alias for alias in row['event_ids'] if alias not in used]) for row in chosen],
                limitation='未选输入与反馈分层抽查，只检验这些来源，不估计整体漏评率，不构成全部任务和反馈已经深读的证明。')
