"""隔离候选的来源处置与选材合同；不连接数据库，不发布正式成绩。"""
import hashlib
from collections import Counter
import json
import re
import zlib
from pathlib import Path

from .analysis import fields, text
from .evidence import Evidence
from .inventory import save
from .quality_rule import ITEM_CODES
from .timeline import digest
from . import candidate_inventory, candidate_wire

VERSION = 'zhiyongli-evidence-candidate-20261210.116'
MARKER = 'candidate-policy.json'


def page_scoped_review(directory):
    """115只随当前复核页交付具体判据；声明范围不代替真实模型曝光。"""
    date, revision = load(Path(directory)/MARKER)['version'].removeprefix('zhiyongli-evidence-candidate-').split('.')
    return date > '20261210' or date == '20261210' and int(revision) >= 116


def disposition_page_alias(directory):
    """116起处置工具显式携带续页游标时统一转入整页保存合同。"""
    date, revision = load(Path(directory)/MARKER)['version'].removeprefix('zhiyongli-evidence-candidate-').split('.')
    return date > '20261210' or date == '20261210' and int(revision) >= 116


def derive_source_page_cursor(directory, evidence, group_ids, declared):
    """116只修复模型漏抄当前页游标；必须由唯一真实页回执推导，空提交仍拒绝。"""
    if (not page_scoped_review(directory)) or declared is not None or not group_ids:
        return declared, False
    matches=[]
    for file in (Path(directory)/'reads').glob('candidate-task_context-*.json'):
        proof=load(file)
        result=candidate_wire.decode(proof['result'])
        groups=result.get('groups',[])
        keys={row['group_id'] for row in groups}
        if (keys and set(group_ids)==keys
                and proof['input'].get('operation')=='task_context'
                and proof['input'].get('args',{}).get('cursor') is not None
                and result.get('next_cursor') is not None
                and digest(proof['result'])==proof['result_sha256']
                and evidence._exposed(proof['result_sha256'])):
            matches.append((file,result['next_cursor']))
    values={value for _,value in matches}
    if len(values)==1:
        return next(iter(values)),True
    return declared,False


def compact_contract(directory):
    """114仅收拢重复工具和当前上下文说明；旧冻结运行保持原合同。"""
    date, revision = load(Path(directory)/MARKER)['version'].removeprefix('zhiyongli-evidence-candidate-').split('.')
    return date > '20261210' or date == '20261210' and int(revision) >= 114


def open_context_targets(directory):
    """106起按实际来源与页容量读取，不用未保存目标数量限制取证顺序。"""
    date,revision=load(directory/MARKER)['version'].removeprefix('zhiyongli-evidence-candidate-').split('.')
    return date>'20261210'or date=='20261210'and int(revision)>=106


def focused_review(directory):
    """95起按用户收敛指示围绕评分关键证据核查；旧冻结合同保持。"""
    date, revision = load(directory/MARKER)['version'].removeprefix('zhiyongli-evidence-candidate-').split('.')
    return date > '20261209' or date == '20261209' and int(revision) >= 95


def delivered_review_batches(directory):
    """96起允许合交实际交付的同类复核目标，旧合同仍逐条保存。"""
    date, revision = load(directory/MARKER)['version'].removeprefix('zhiyongli-evidence-candidate-').split('.')
    return date > '20261209' or date == '20261209' and int(revision) >= 96


def task_context_reuse(directory):
    """98起按任务保留评分上下文，默认只补读当前请求；旧冻结合同保持。"""
    date, revision = load(directory/MARKER)['version'].removeprefix('zhiyongli-evidence-candidate-').split('.')
    return date > '20261209' or date == '20261209' and int(revision) >= 98


def task_goal_references(directory):
    """99起接受同任务已核本人要求的原窗口，旧标题摘录合同保持。"""
    date, revision = load(directory/MARKER)['version'].removeprefix('zhiyongli-evidence-candidate-').split('.')
    return date > '20261209' or date == '20261209' and int(revision) >= 99


def task_grading_batches(directory):
    """101起合交同任务P/M/J，原判断、逐项检查及原子保存保持。"""
    date, revision = load(directory/MARKER)['version'].removeprefix('zhiyongli-evidence-candidate-').split('.')
    return date > '20261209' or date == '20261209' and int(revision) >= 101


def review_stage_alignment(directory):
    """102起复核页面与提交阶段一致，E13独立核查完成前不提供评分工具。"""
    date, revision = load(directory/MARKER)['version'].removeprefix('zhiyongli-evidence-candidate-').split('.')
    return date > '20261210' or date == '20261210' and int(revision) >= 102


def review_task_context_reuse(directory):
    """113起同任务事实与普通判据共用复核上下文，E13仍独立核查。"""
    date, revision = load(directory/MARKER)['version'].removeprefix('zhiyongli-evidence-candidate-').split('.')
    return date > '20261210' or date == '20261210' and int(revision) >= 113


def load(path):
    return json.loads(path.read_text())


def initialize(directory):
    directory = Path(directory)
    if any((directory/name).exists() for name in ('production-state.json', 'job.json', 'submitted.json', MARKER)):
        raise ValueError('候选必须在未执行的新隔离目录初始化，不能改绑生产或既有结果')
    manifest = load(directory/'manifest.json')
    save(directory/MARKER, dict(version=VERSION, manifest_sha256=digest(manifest), production_import_allowed=False))


def verify(directory):
    policy = load(directory/MARKER)
    if policy != dict(version=VERSION, manifest_sha256=digest(load(directory/'manifest.json')), production_import_allowed=False):
        raise ValueError('隔离候选策略或冻结来源已变化')
    if (directory/'job.json').exists() or (directory/'production-state.json').exists():
        raise ValueError('候选目录不能接入生产任务执行器')


def groups(evidence):
    """输入正文只合并导航；全部发生和反馈保留在程序索引中。"""
    return {key:group['aliases'] for key,group in source_inventory(evidence)['groups'].items()}


def source_inventory(evidence):
    path=evidence.directory/'candidate-inventory.json'
    if path.exists():
        value=load(path)
        if (value['version']!=candidate_inventory.VERSION or value['manifest_sha256']!=digest(evidence.manifest)
                or value['sha256']!=digest({key:row for key,row in value.items() if key!='sha256'})):
            raise ValueError('全量来源路由或导航组已改变')
        return value
    value=candidate_inventory.build(evidence)
    value['sha256']=digest(value)
    save(path,value)
    return value


def edge_records(evidence, alias, max_chars):
    value=evidence.edges(alias,max_chars)
    return [dict(piece,unread_middle=value['unread_middle']) for piece in value['records']]


def tool_tail_requirements(evidence, refs):
    """只定位真实工具回执的原文尾部；不根据终态文字自动判定业务成功。"""
    required={}
    for ref in refs:
        if not isinstance(ref,dict) or ref.get('event_id') not in evidence.aliases and ref.get('event_id') not in evidence.allowed:
            continue  # 非法引用仍由原事实校验逐条退回，不影响同批其他合法事实。
        row=evidence._row(ref['event_id'])
        if row['kind']=='tool_result' and row['chars'] and not evidence._header(row)['restricted']:
            alias=evidence.reverse[row['id']]
            required[alias]=dict(event_id=alias,start=max(0,row['chars']-600),end=row['chars'])
    return list(required.values())


def same_request_responses(evidence, event_ids):
    """仅按已冻结请求位置关联响应，不把未知角色改成AI答复或推断请求用途。"""
    from contextlib import closing
    import sqlite3
    result={}
    with closing(sqlite3.connect((evidence.directory/'task-index.sqlite').resolve().as_uri()+'?immutable=1',uri=True)) as db:
        for event_id in event_ids:
            anchor=evidence._row(event_id);alias=evidence.reverse[anchor['id']]
            result[alias]=[]
            for (other,) in db.execute('SELECT alias FROM records WHERE request_row=? ORDER BY rowid',(anchor['request_row'],)):
                row=evidence._row(other)
                if (row['side']=='response' and not evidence._header(row)['restricted']
                        and not evidence.allowed[row['id']].get('context_only',False)):
                    result[alias].append(other)
    return result


def task_context(evidence, event_id, cursor, scope=None):
    """首屏定位锚点与同请求真实答复；原上下文分页和全部来源保持可查。"""
    if scope not in {None,'request','session'}:
        raise ValueError('上下文范围只接受request或session')
    if task_context_reuse(evidence.directory):
        if scope!='session':return request_context(evidence,event_id,cursor)
    elif scope is not None:
        raise ValueError('旧冻结上下文合同不接受范围参数')
    from .task_index import context
    # v116会话导航按实际无损编码容量分页；旧固定六片段造成大量小页请求。
    # 只改变页面分组，不删除原文、历史背景、特殊标记或后续游标。
    result=(context(evidence,event_id,cursor,max_pieces=None,max_bytes=20000,compact=True,stable_order=True)
            if page_scoped_review(evidence.directory) else context(evidence,event_id,cursor))
    if cursor:
        return result
    anchor=evidence._row(event_id)
    pieces=edge_records(evidence,event_id,350)
    response_ids=same_request_responses(evidence,[event_id])[evidence.reverse[anchor['id']]]
    reply=None
    for alias in response_ids:
        row=evidence._row(alias)
        pieces.extend(edge_records(evidence,alias,350))
        if row['protocol_role']=='assistant' and row['kind']=='text':
            reply=alias
    result['records']=list({digest(piece):piece for piece in pieces+result['records']}.values())
    result['current_anchor']=evidence.reverse[anchor['id']]
    result['same_request_reply']=reply
    result['same_request_responses']=response_ids
    result['limitation']+=' 首屏额外交付锚点与同请求已捕获的响应，包括角色未知的原始输出；关联只由请求位置证明，不自动证明任务完成、本人认可或属于同一目标；其余上下文按原游标定向补读。'
    return result


def session_navigation_progress(directory,evidence):
    """只汇总实际曝光的导航页；跨上下文历史不是当前判断的原文阅读资格。"""
    sessions={}
    for path in sorted((Path(directory)/'reads').glob('candidate-task_context-*.json')):
        proof=load(path);value=proof.get('result',{});navigation=value.get('session_navigation')
        source=proof.get('input',{});args=source.get('args',{})
        if (source.get('case_id')!=evidence.manifest['case_id'] or source.get('operation')!='task_context'
                or args.get('scope')!='session' or not navigation
                or navigation.get('canonical_anchor') is None
                or digest(value)!=proof.get('result_sha256') or not evidence._exposed(proof['result_sha256'])):
            continue
        cursor=navigation['cursor'];following=value['next_cursor']
        if (type(cursor) is not int or cursor<0 or cursor!=args.get('cursor')
                or following is not None and (type(following) is not int or following<=cursor)):
            continue
        row=sessions.setdefault(navigation['id'],dict(id=navigation['id'],
            canonical_anchor=navigation['canonical_anchor'],anchor_independent=navigation['anchor_independent'],pages={}))
        row['pages'].setdefault(cursor,set()).add(following)
    result=[]
    for row in sessions.values():
        cursor=0
        while cursor in row['pages'] and len(row['pages'][cursor])==1:
            cursor=next(iter(row['pages'][cursor]))
            if cursor is None:break
        result.append(dict(id=row['id'],canonical_anchor=row['canonical_anchor'],
            anchor_independent=row['anchor_independent'],delivered_page_count=len(row['pages']),
            navigation_complete=cursor is None,
            resume_args=None if cursor is None else dict(event_id=row['canonical_anchor'],cursor=cursor,scope='session')))
    return dict(sessions=result[:12],total_sessions=len(result),truncated=len(result)>12,
        grants_current_context_read_permission=False,
        limitation='仅汇总历史实际交付的会话首尾导航。不同锚点共享同一id才可沿游标续页；时间邻近不合并。'
                   '导航完整不等于正文全文已读或同一任务成立；新上下文判断仍须实际补读必要原文。')


def request_context(evidence, event_id, cursor):
    """请求范围只证明捕获关联；整段会话保留显式入口，不自动展开。"""
    from contextlib import closing
    import sqlite3
    if type(cursor) is not int or cursor<0:raise ValueError('上下文游标无效')
    anchor=evidence._row(event_id);alias=evidence.reverse[anchor['id']]
    with closing(sqlite3.connect((evidence.directory/'task-index.sqlite').resolve().as_uri()+'?immutable=1',uri=True)) as db:
        ids=[row[0] for row in db.execute('SELECT alias FROM records WHERE request_row=? ORDER BY rowid',(anchor['request_row'],))]
    if cursor>=len(ids):raise ValueError('当前请求上下文游标越界')
    replies=same_request_responses(evidence,[alias])[alias]
    reply=next((key for key in reversed(replies) if evidence._row(key)['protocol_role']=='assistant' and evidence._row(key)['kind']=='text'),None)
    result=dict(records=[],next_cursor=None,current_anchor=alias,anchor=alias,
        same_request_reply=reply,same_request_responses=replies,total_distinct_context_records=len(ids),
        scope='captured_request_only',
        optional_session_context=dict(tool='read_task_context',args=dict(event_id=alias,cursor=0,scope='session')),
        limitation='只交付当前捕获请求的原文首尾，不证明同任务、成功或本人认可。next_cursor只续当前请求；'
                    '整段会话仍可通过optional_session_context显式补读，不要求遍历。未交付中段和其他请求仍未读。')
    for index,key in enumerate(ids[cursor:],cursor):
        pieces=[dict(piece,relation='same_request_capture') for piece in edge_records(evidence,key,350)]
        candidate=dict(result,records=result['records']+pieces,next_cursor=index+1 if index+1<len(ids) else None)
        measured=dict(candidate,delivery_context=digest(str(evidence.directory.resolve())))
        if len(json.dumps(candidate_wire.encode(measured),ensure_ascii=False).encode())>22000:
            if not result['records']:raise ValueError('单条请求上下文超出交付容量，须定向补读')
            break
        result=candidate
    return result



def navigation_records(evidence, alias, group_id):
    """从原文交付精确窗口，包含原始空白；不扩大首尾窗口范围。"""
    row=evidence._row(alias)
    raw=zlib.decompress(evidence.db.execute('SELECT compressed FROM bodies WHERE sha256=?',(row['body_sha256'],)).fetchone()[0])
    if hashlib.sha256(raw).hexdigest()!=row['body_sha256']:
        raise ValueError('导航正文摘要不符')
    body=raw.decode();records=[]
    for piece in edge_records(evidence,alias,60):
        quote=body[piece['start']:piece['end']]
        span=dict(span_id='N'+str(piece['start'])+'-'+str(piece['end']),start=piece['start'],end=piece['end'],text=quote)
        records.append(dict({name:piece[name] for name in ('event_id','start','end','unread_middle')},
                            spans=[span] if quote.strip() else [],source_group_id=group_id))
    return records


def record_read(directory, evidence, operation, args, result):
    from .candidate_navigation import is_page, WIRE_BYTES
    maximum = WIRE_BYTES if is_page(result) else 24000
    result=candidate_wire.encode(dict(result,delivery_context=digest(str(directory.resolve()))))
    if len(json.dumps(result, ensure_ascii=False).encode()) > maximum:
        raise ValueError('候选工具返回超过单页容量，应按游标继续')
    proof=dict(input=dict(case_id=evidence.manifest['case_id'],operation=operation,args=args,
                          context_directory=str(directory.resolve())),result=result,result_sha256=digest(result))
    path=directory/'reads'/('candidate-'+operation+'-'+digest(args)+'.json')
    if path.exists() and load(path)!=proof:
        # 状态相关的重读另存回执，不能覆盖之前真实交付过的原文。
        path=path.with_name(path.stem+'-'+digest(proof)+'.json')
    save(path,proof)
    return result


def execution_windows(evidence, result, *, maximum_bytes=22000):
    """命中命令段时仍交付真实回执尾部；不据字符串自动判业务成功。"""
    hits=result['records']
    result=dict(result,records=[],execution_tail_scope='literal_record_end_not_inferred_success')
    result['limitation']+=' 每个命中同时交付原记录最后600字符；命令、代码或路径不是成功证明，结合实际输出、错误与终态判断，必要时补读。'
    positions={row['event_id']:index for index,row in enumerate(evidence.manifest['records'])}
    for hit in hits:
        row=evidence._row(hit['event_id'])
        start=max(0,row['chars']-600)
        if hit['start']<=start and hit['end']==row['chars']:
            pieces=[dict(hit,execution_tail_included=True)]
        else:
            tail=evidence.read(hit['event_id'],start,600)
            pieces=[hit,dict(tail,execution_tail=True)]
        proposed=dict(result,records=result['records']+pieces)
        if len(json.dumps(candidate_wire.encode(proposed),ensure_ascii=False).encode())>maximum_bytes:
            if not result['records']:
                raise ValueError('单个命中及回执尾部超出交付容量，须定向补读，不截断尾部')
            result['next_cursor']=positions[row['id']]
            break
        result=proposed
    return result


def state(directory):
    path = directory/'source-dispositions.json'
    return load(path) if path.exists() else {}


def receipt_handle(name):
    match=re.fullmatch(r'candidate-(task|source|execution)-search-([a-f0-9]{64})\.json',name)
    if not match:raise ValueError('检索回执名无效')
    return {'task':'T','source':'S','execution':'E'}[match[1]]+match[2][:12]


def resolve_receipt(directory,name,kind):
    """短编号只定位唯一原回执；后续原文摘要、范围和实际暴露仍须逐项核验。"""
    if isinstance(name,str) and re.fullmatch({'task':'T','source':'S','execution':'E'}[kind]+r'[a-f0-9]{12}',name):
        matches=list((directory/'reads').glob('candidate-'+kind+'-search-'+name[1:]+'*.json'))
        if len(matches)!=1:raise ValueError('检索回执短编号不存在或有歧义，须重新读取目录，不选择猜测匹配')
        name=matches[0].name
    return name


def selection_blockers(directory,evidence,saved):
    """一起呈现当前机械阻断项；不替模型确认来源归属或选择评分任务。"""
    navigation=source_inventory(evidence)['groups'];dispositions=state(directory)
    occurrence_groups={alias:key for key,group in navigation.items() for alias in group['occurrence_ids']}
    result={}
    for task in saved.values():
        unresolved=set()
        for fact in task['process']:
            if fact['subject']!='person_instruction':continue
            for ref in fact['refs']:
                event=evidence.aliases.get(ref['event_id'],ref['event_id'])
                group=occurrence_groups.get(evidence.reverse.get(event))
                if group and dispositions.get(group,{}).get('disposition')=='unresolved':unresolved.add(group)
        if unresolved:result[task['id']]=sorted(unresolved)
    pending=directory/'pending-task-facts.json'
    unresolved=[dict(group_id=key,canonical=group['canonical'],reason=dispositions[key]['reason'])
                for key,group in navigation.items() if dispositions.get(key,{}).get('disposition')=='unresolved']
    return dict(unresolved_person_input_groups=result,
                unresolved_navigation=dict(total=len(unresolved),groups=unresolved[:12],preview_only=len(unresolved)>12),
                pending_fact_ids={task:[row['id'] for row in rows] for task,rows in (load(pending) if pending.exists() else {}).items()},
                instruction='先处理全部退回事实；已存任务无论选择与否都填tasks，未取证线索才填unselected_candidates。若选择某任务，须先依据实际原文明确处置其待核本人输入；本目录不自动确认或改写归属。')


def execution_search(directory,evidence,name):
    name=resolve_receipt(directory,name,'execution')
    if not isinstance(name,str) or Path(name).name!=name or not name.startswith('candidate-execution-search-') or not name.endswith('.json'):
        raise ValueError('执行回执检索的回执名无效')
    proof=load(directory/'reads'/name)
    if (proof['input']['operation']!='search' or proof['input']['case_id']!=evidence.manifest['case_id']
            or proof['input']['args'].get('kinds')!=['tool_result']
            or digest(proof['result'])!=proof['result_sha256'] or not evidence._exposed(proof['result_sha256'])):
        raise ValueError('执行检查须使用同范围、实际交付且只检索工具回执的真实查询')
    return proof


def search_receipt_catalog(directory,evidence):
    """只列同范围、已交付且验签通过的检索；目录不代替实际正文交付。"""
    catalog={}
    specifications=[('task_search','candidate-task-search-','candidate_task_search','search_task_sources','search_receipt'),
                    ('source_search','candidate-source-search-','search','search_all_sources','source_search_receipt'),
                    ('execution_search','candidate-execution-search-','search','search_execution_results','execution_search_receipt')]
    with evidence.citation_validation():
        for key,prefix,operation,tool,field in specifications:
            available=[]
            for path in sorted((directory/'reads').glob(prefix+'*.json')):
                proof=load(path)
                if (proof['input']['case_id']!=evidence.manifest['case_id'] or proof['input']['operation']!=operation
                        or digest(proof['result'])!=proof['result_sha256']):
                    raise ValueError('检索目录中的回执来源或摘要不符')
                if not evidence._exposed(proof['result_sha256']):continue
                available.append(dict(receipt=path.name,receipt_handle=receipt_handle(path.name),terms=proof['input']['args']['terms'],
                    returned_event_ids=[row['event_id'] for row in proof['result'].get('records',[])],
                    next_cursor=proof['result'].get('next_cursor')))
            catalog[key]=dict(tool=tool,result_field=field,exposed_receipts=available[-4:],
                              total_exposed=len(available),preview_only=len(available)>4)
    return catalog


def check_execution_facts(evidence,task,proof,check):
    """声称相关的执行回执须已进入任务事实；查询证明不能替代事实取证。"""
    fields(check,('task_id','execution_search_receipt','relationship','fact_ids','reason'))
    text(check['reason'],700)
    relationship=check['relationship'];fact_ids=check['fact_ids']
    if relationship not in {'related','unrelated','uncertain','no_match'}:
        raise ValueError('执行回执关系须明确为related/unrelated/uncertain/no_match')
    if (not isinstance(fact_ids,list) or any(not isinstance(key,str) for key in fact_ids)
            or len(set(fact_ids))!=len(fact_ids)):
        raise ValueError('执行回执fact_ids须是不重复的本任务事实编号列表')
    hits={evidence.reverse.get(row['event_id'],row['event_id']) for row in proof['result']['records']}
    if relationship=='no_match' and hits or relationship=='unrelated' and not hits:
        raise ValueError('执行回执关系与实际命中不符；未命中用no_match且不推断没有执行')
    if relationship!='related':
        if fact_ids:raise ValueError('非related执行检查不能声称已关联任务事实')
        return
    if not hits or not fact_ids:
        raise ValueError('任务'+task['id']+'声明执行回执相关，但尚未保存关联的tool_feedback事实；先save_task_process保存真实回执并引用其完整fact_ids，再冻结，查询或AI自报不能代替事实')
    facts={fact['id']:fact for fact in task['process']}
    for key in fact_ids:
        fact=facts.get(key)
        if fact is None or fact['subject']!='tool_feedback' or fact['evidence_stage']!='agent_execution':
            available=[row['id'] for row in task['process'] if row['subject']=='tool_feedback' and row['evidence_stage']=='agent_execution']
            raise ValueError('执行回执fact_ids须指向本任务已核的tool_feedback/agent_execution事实：'+key+'；本任务此类型编号='+str(available)+'，仍须核对是否对应本次命中')
        linked=False
        for ref in fact['refs']:
            citation=evidence.cite(ref)
            header=evidence._header(evidence._row(citation['event_id']))
            if (citation['record_alias'] in hits
                    and header['kind']=='tool_result' and not header.get('context_only',False)):
                linked=True
        if not linked:raise ValueError('执行事实没有引用本查询实际命中且非context_only的tool_result：'+key)


def pending_groups(directory,evidence):
    saved=state(directory); delivered=set()
    for file in (directory/'reads').glob('candidate-task_context-*.json'):
        proof=load(file)
        if digest(proof['result'])!=proof['result_sha256']:
            raise ValueError('来源筛查回执已改变')
        if evidence._exposed(proof['result_sha256']):
            delivered.update(group['group_id'] for group in candidate_wire.decode(proof['result']).get('groups',[]))
    return sorted(delivered-set(saved))


def delivered_navigation_page(directory,evidence,cursor):
    """恢复时可重读同一已交付页；不能借此跳到尚未交付的新页。"""
    for path in (directory/'reads').glob('candidate-task_context-*.json'):
        proof=load(path)
        if proof['input']['args']!={'cursor':cursor}:continue
        if proof['input']['case_id']!=evidence.manifest['case_id'] or digest(proof['result'])!=proof['result_sha256']:
            raise ValueError('来源筛查回执已改变')
        if candidate_wire.decode(proof['result']).get('groups') and evidence._exposed(proof['result_sha256']):return True
    return False


def navigation_resume_cursor(directory,evidence):
    """部分保存后重读包含首个待处理组的原页，不把组位置误当成已交付页游标。"""
    keys=list(groups(evidence));saved=state(directory)
    first=next((index for index,key in enumerate(keys) if key not in saved),None)
    if first is None:return None
    date,revision=load(directory/MARKER)['version'].removeprefix('zhiyongli-evidence-candidate-').split('.')
    if date<'20261210' or date=='20261210' and int(revision)<103:return first
    cursors=[]
    for path in (directory/'reads').glob('candidate-task_context-*.json'):
        proof=load(path);args=proof['input']['args']
        if set(args)!={'cursor'} or type(args['cursor'])is not int or not 0<=args['cursor']<=first:continue
        if proof['input']['case_id']!=evidence.manifest['case_id'] or digest(proof['result'])!=proof['result_sha256']:
            raise ValueError('来源筛查回执已改变')
        page=candidate_wire.decode(proof['result'])
        if (page.get('scope')=='text_navigation_with_selected_occurrences'
                and any(row['group_id']==keys[first] for row in page.get('groups',[]))
                and evidence._exposed(proof['result_sha256'])):
            cursors.append(args['cursor'])
    return max(cursors) if cursors else first


def _page_ref_matches(ref, proof, evidence):
    """只接受当前真实导航页交付的事件、片段或元数据引用。"""
    result = candidate_wire.decode(proof['result'])
    records = result.get('records', [])
    groups = result.get('groups', [])
    if not isinstance(ref, dict):
        return False
    event_id = ref.get('event_id')
    try:
        cited = evidence.cite(ref)
    except ValueError:
        return False
    alias = cited.get('record_alias') or evidence.reverse.get(cited.get('event_id'), cited.get('event_id'))
    if set(ref) == {'event_id', 'observation'}:
        return any(alias in {evidence.reverse.get(value, value) for value in group.get('record_ids', [])}
                   or alias == evidence.reverse.get(group.get('occurrence_ref', {}).get('event_id'),
                                                     group.get('occurrence_ref', {}).get('event_id'))
                   for group in groups)
    for record in records:
        record_alias = evidence.reverse.get(record.get('event_id'), record.get('event_id'))
        if record_alias != alias:
            continue
        if 'span_id' in ref:
            if any(span.get('span_id') == ref['span_id'] for span in record.get('spans', [])):
                return True
        elif 'quote' in ref:
            start, end = cited.get('start'), cited.get('end')
            if start is not None and end is not None and record.get('start', 0) <= start <= end <= record.get('end', 0):
                return True
    return False


def _navigation_proof_for_groups(directory, evidence, group_ids):
    """返回覆盖请求来源组的最近已交付导航页；找不到时由调用方保持旧入口兼容。"""
    matches=[]
    for path in (directory/'reads').glob('candidate-task_context-*.json'):
        proof=load(path)
        if proof['input'].get('operation') != 'task_context':
            continue
        result=candidate_wire.decode(proof['result'])
        if result.get('scope') != 'text_navigation_with_selected_occurrences':
            continue
        page_groups={row.get('group_id') for row in result.get('groups', [])}
        if not group_ids or not set(group_ids) <= page_groups:
            continue
        if (proof['input'].get('case_id') != evidence.manifest['case_id']
                or digest(proof['result']) != proof['result_sha256']
                or not evidence._exposed(proof['result_sha256'])):
            continue
        cursor=proof['input'].get('args', {}).get('cursor')
        matches.append((cursor if isinstance(cursor, int) else -1, path.name, proof))
    return max(matches, key=lambda row: (row[0], row[1]))[2] if matches else None


def save_dispositions(directory, evidence, args, *, maximum_items=40, page_proof=None):
    fields(args, ('items',))
    if (directory/'candidate-selection.json').exists():
        raise ValueError('选材已冻结，变更来源处置须另建候选，不覆盖旧判断')
    if not isinstance(args['items'], list) or not 1 <= len(args['items']) <= maximum_items:
        raise ValueError('本次正文导航处置数量须在1至'+str(maximum_items)+'之间')
    navigation = source_inventory(evidence)['groups']
    inventory = {key:group['aliases'] for key,group in navigation.items()}
    current = state(directory)
    readable = evidence.exposed_record_ids()
    def validate_row(row):
        fields(row, ('group_id', 'disposition', 'task_id', 'reason', 'refs'))
        key = row['group_id']
        if not isinstance(key,str) or key not in inventory:
            raise ValueError('来源组未知，group_id须原样使用已交付的导航组编号')
        if row['disposition'] not in {'task', 'background', 'control', 'unresolved'}:
            raise ValueError('来源处置未登记')
        if row['disposition']=='control' and all(not evidence._header(evidence._row(alias))['requires_input_attribution'] for alias in inventory[key]):
            raise ValueError('纯AI或工具过程不是本人控制消息；须核对任务上下文，不能因没有本人输入直接排除')
        if row['disposition'] == 'task':
            if not isinstance(row['task_id'],str) or not row['task_id'].strip() or len(row['task_id'])>100:
                raise ValueError('task_id须为1至100字的非空任务线索编号；disposition=task时不能为null。若任务归属未核清，显式选择unresolved并保持task_id=null，不自动改判')
        elif row['task_id'] is not None:
            raise ValueError('非任务来源不绑定任务编号')
        if not isinstance(row['reason'],str) or not row['reason'].strip() or len(row['reason'])>700:
            raise ValueError('reason须为1至700字的非空处置依据')
        if not isinstance(row['refs'], list) or not row['refs']:
            raise ValueError('来源处置须有实际读取的原文或元数据依据')
        for index,ref in enumerate(row['refs']):
            try:proof = evidence.cite(ref)
            except ValueError as error:
                raise ValueError('refs['+str(index)+'] '+str(ref.get('event_id','?') if isinstance(ref,dict) else '?')+'：'+str(error)) from error
            if evidence.reverse.get(proof['event_id'], proof['event_id']) not in inventory[key]:
                raise ValueError('处置依据不属于当前来源组')
            if page_proof is not None and not _page_ref_matches(ref, page_proof, evidence):
                raise ValueError('处置依据不在当前实际交付导航页；请复制本页真实event_id/span_id或先补读对应页面')
        # 边缘阅读仅证明筛查，不宣称全文理解；任何未接触的反馈不能静默排除。
        canonical=navigation[key]['canonical']
        missing = [alias for alias in [canonical] if evidence._row(alias)['chars']
                   and not evidence._header(evidence._row(alias))['restricted'] and alias not in readable]
        if missing:
            raise ValueError('来源组仍有未交付的输入或反馈：'+','.join(missing[:12]))
    seen=set();errors=[]
    with evidence.citation_validation():
        for index,row in enumerate(args['items']):
            key=row.get('group_id') if isinstance(row,dict) else None
            try:
                if isinstance(key,str) and key in seen:raise ValueError('来源组本次重复')
                validate_row(row)
            except ValueError as error:
                errors.append(dict(group_id=key,index=index,error=str(error)))
            if isinstance(key,str):seen.add(key)
    if errors:
        raise ValueError('本次未保存任何来源处置；按组修正全部问题：'+json.dumps(errors,ensure_ascii=False))
    for row in args['items']:
        key=row['group_id']
        if key in current and current[key] != row:
            save(directory/'disposition-history'/(key+'-'+digest(current[key])+'.json'), current[key])
        current[key] = row
    save(directory/'source-dispositions.json', current)
    return dict(saved=sorted(seen), remaining_groups=len(inventory)-len(current),
                unresolved_groups=[key for key, row in current.items() if row['disposition'] == 'unresolved'])


def disposition_batch_limit(directory,evidence):
    """103起允许整页处置；上限来自实际已交付导航页，不放宽原文或跳页核验。"""
    date,revision=load(directory/MARKER)['version'].removeprefix('zhiyongli-evidence-candidate-').split('.')
    if date<'20261210' or date=='20261210' and int(revision)<103:return 40
    maximum=40
    for path in (directory/'reads').glob('candidate-task_context-*.json'):
        proof=load(path)
        if proof['result'].get('scope')!='text_navigation_with_selected_occurrences':continue
        if proof['input']['case_id']!=evidence.manifest['case_id'] or digest(proof['result'])!=proof['result_sha256']:
            raise ValueError('来源筛查回执已改变')
        if evidence._exposed(proof['result_sha256']):
            maximum=max(maximum,len(candidate_wire.decode(proof['result'])['groups']))
    return maximum


def selection_eligibility(evidence, task, candidate_occurrences):
    """交付冻结选材原有的本人输入准入结果；不是能力、机会或得分判断。"""
    bound=set()
    for fact in task['process']:
        if fact['subject']!='person_instruction':continue
        for ref in fact['refs']:
            event=evidence.cite(ref)['event_id'];alias=evidence.reverse.get(event,event)
            if alias in candidate_occurrences:bound.add(alias)
    return dict(selectable=bool(bound),person_instruction_occurrences=sorted(bound),
                reason_code='saved_person_input_present' if bound else 'no_saved_person_input')


def selection(directory, evidence, saved, args):
    from .candidate_fact_revision import verify as verify_revisions
    verify_revisions(saved)
    args={'unselected_candidates':[],'execution_checks':[],**args}
    fields(args, ('tasks', 'counter_checks', 'unselected_candidates','execution_checks'))
    inventory = groups(evidence)
    dispositions = state(directory)
    if set(dispositions) != set(inventory):
        raise ValueError('来源筛查尚未闭环，保持技术待完成，不能生成员工缺证结论')
    unresolved=[key for key,row in dispositions.items() if row['disposition']=='unresolved']
    if unresolved:
        raise ValueError('来源仍未闭环，先补读并明确处置，再冻结评分；不能把未读中段留到评分后：'
                         +','.join(unresolved[:12])+'；更多见read_selection_candidates.selection_blockers.unresolved_navigation')
    pending=directory/'pending-task-facts.json'
    if pending.exists() and load(pending):
        raise ValueError('仍有退回事实；须先补正或明确撤回未采用主张，再冻结选材')
    tasks = {task['id']: task for task in saved['analysis']['tasks']}
    mapped = {row['task_id'] for row in dispositions.values() if row['disposition'] == 'task'}
    from .candidate_item_selection import source_links_enabled,source_link_options,source_bindings
    linked_contract=source_links_enabled(VERSION)
    navigation=source_inventory(evidence)['groups']
    if not isinstance(args['tasks'], list) or len(args['tasks']) != len(tasks):
        raise ValueError('每个已取证任务须说明选择或未选原因；须填写task_id：'+','.join(sorted(tasks))+'；read_selection_candidates可核对已存任务和阶段')
    if linked_contract:
        declarations=[]
        for row in args['tasks']:
            fields(row,('task_id','scene','selected','reason','source_candidate_ids')+(('stages',)if 'stages'in row else ()))
            if row['task_id'] not in tasks:raise ValueError('任务选择未知')
            actual=sorted({fact['evidence_stage']for fact in tasks[row['task_id']]['process']})
            if 'stages'in row and (not isinstance(row['stages'],list) or set(row['stages'])-set(actual)):
                raise ValueError('不能声明事实中未记录的阶段覆盖')
            declarations.append(dict(row,stages=actual))
        args=dict(args,tasks=declarations)
        options=source_link_options(evidence,tasks,dispositions,navigation)
    # 导航只登记待核任务线索；未选线索须明示，不逼迫编造事实或静默删掉。
    unselected=set()
    if not isinstance(args['unselected_candidates'],list):
        raise ValueError('未选线索须为列表')
    for row in args['unselected_candidates']:
        fields(row,('candidate_ids','reason'))
        text(row['reason'],700)
        if not isinstance(row['candidate_ids'],list) or not row['candidate_ids']:
            raise ValueError('未选线索须明确列出已有候选编号')
        for candidate in row['candidate_ids']:
            if candidate not in mapped or not linked_contract and candidate in tasks or candidate in unselected:
                raise ValueError('未选线索未知、重复或已有取证事实：'+str(candidate)+'；先read_selection_candidates核对程序编号')
            unselected.add(candidate)
    bindings,linked=source_bindings(args['tasks'],unselected,options) if linked_contract else (None,set(tasks))
    if unselected != mapped-linked:
        raise ValueError('未取证的来源任务线索须逐一记录未选原因，不得静默遗漏；缺少：'
                         +','.join(sorted(mapped-linked-unselected)[:20])+'；更多请read_selection_candidates')
    for task_id in (mapped & set(tasks) if not linked_contract else []):
        task=tasks[task_id]
        assigned={alias for group_id,row in dispositions.items() if row['task_id']==task_id for alias in inventory[group_id]}
        refs=[ref for fact in task['process'] for ref in fact['refs']]
        if not any(evidence.reverse.get(evidence.cite(ref)['event_id'],evidence.cite(ref)['event_id']) in assigned for ref in refs):
            raise ValueError('任务没有对应其归属来源的已核事实')
    seen = set();occurrence_bindings={}
    candidate_occurrences={alias for group in navigation.values() for alias in group['occurrence_ids']}
    for row in args['tasks']:
        fields(row, ('task_id', 'scene', 'stages', 'selected', 'reason')+(('source_candidate_ids',)if linked_contract else ()))
        if row['task_id'] not in tasks or row['task_id'] in seen:
            raise ValueError('任务选择未知或重复')
        text(row['scene'], 150); text(row['reason'], 700)
        if not isinstance(row['stages'], list) or not row['stages']:
            raise ValueError('任务须说明已观察阶段')
        allowed = {fact['evidence_stage'] for fact in tasks[row['task_id']]['process']}
        if set(row['stages'])-allowed:
            raise ValueError('不能声明事实中未记录的阶段覆盖；任务'+row['task_id']+'已存stages仅有：'+','.join(sorted(allowed)))
        if type(row['selected']) is not bool:
            raise ValueError('任务选择须为布尔值；已选任务的24判据逐一判断适用性，不能提前跳过子项')
        bound=set(selection_eligibility(evidence,tasks[row['task_id']],candidate_occurrences)['person_instruction_occurrences'])
        if row['selected'] and not bound:
            raise ValueError('所选任务须有已核输入发生归属；任务'+row['task_id']+'当前没有可绑定的本人输入。'
                             '不能把未归属AI过程冒称本人任务；保留原事实、selected=false并说明未选原因，'
                             '或先依据真实新增原文核实本人事实，不重复读取AI执行材料来代替本人依据。')
        unresolved=[key for key,group in navigation.items()
                    if dispositions[key]['disposition']=='unresolved' and bound.intersection(group['occurrence_ids'])]
        if row['selected'] and unresolved:
            raise ValueError('任务'+row['task_id']+'已用这些来源的已核本人输入，但导航仍待核：'+','.join(unresolved)
                             +'；冻结前按实际已读发生显式修订来源处置；若本人输入仍未确认，应重核任务归属和选材，不自动改为已确认')
        occurrence_bindings[row['task_id']]=sorted(bound)
        seen.add(row['task_id'])
    checked=set();unresolved_execution=[];execution_errors=[]
    if not isinstance(args['execution_checks'],list):raise ValueError('执行回执检查须为列表')
    for check in args['execution_checks']:
        try:
            fields(check,('task_id','execution_search_receipt','relationship','fact_ids','reason'))
            if check['task_id'] not in tasks or check['task_id'] in checked:raise ValueError('执行回执检查任务未知或重复')
            checked.add(check['task_id'])
            proof=execution_search(directory,evidence,check['execution_search_receipt'])
            check_execution_facts(evidence,tasks[check['task_id']],proof,check)
            if check['relationship']=='uncertain':unresolved_execution.append(check['task_id'])
        except (ValueError,KeyError,TypeError) as error:
            execution_errors.append(dict(task_id=check.get('task_id','?') if isinstance(check,dict) else '?',error=str(error)))
    if execution_errors:
        raise ValueError('本次未冻结选材；一次修正全部执行回执问题：'+json.dumps(execution_errors,ensure_ascii=False))
    from .candidate_execution_options import enabled as saved_execution_facts
    if {row['task_id'] for row in args['tasks'] if row['selected']}-checked and not saved_execution_facts(VERSION):
        raise ValueError('每个已选任务须在冻结前检查实际工具回执；直接模型任务也记录查询范围，未命中不证明没有执行，不得只凭AI自报冻结事实')
    if not isinstance(args['counter_checks'], list) or len(args['counter_checks']) != len(ITEM_CODES):
        raise ValueError('八个子项均须说明反证检查')
    checks = set()
    for check in args['counter_checks']:
        from .candidate_item_selection import enabled as item_selection_enabled
        fields(check, ('item_code', 'search_receipt', 'source_search_receipt', 'reason')
               +(('task_ids',) if item_selection_enabled(VERSION) else ()))
        code = check['item_code']
        if code not in ITEM_CODES or code in checks:
            raise ValueError('反证检查子项未知或重复')
        text(check['reason'], 700)
        name = resolve_receipt(directory,check['search_receipt'],'task')
        if not isinstance(name, str) or Path(name).name != name or not name.startswith('candidate-task-search-') or not name.endswith('.json'):
            raise ValueError('counter_checks[].search_receipt反证检索回执名无效：必须先调用search_task_sources，原样复制返回的search_receipt（candidate-task-search-*.json）；不能填写search_all_sources或search_execution_results的回执。read_selection_candidates可查看已交付回执目录；若task_search.total_exposed为0，须实际调用search_task_sources，不改名伪造回执')
        proof = load(directory/'reads'/name)
        if (proof['input']['operation'] != 'candidate_task_search' or proof['input']['case_id']!=evidence.manifest['case_id']
                or digest(proof['result']) != proof['result_sha256'] or not evidence._exposed(proof['result_sha256'])):
            raise ValueError('反证检查须对应已交付的真实检索')
        if proof['result'].get('next_cursor') is not None:
            raise ValueError('反证搜索尚有后续页，须先缩小到可核范围并处置线索')
        source_name=resolve_receipt(directory,check['source_search_receipt'],'source')
        if not isinstance(source_name,str) or Path(source_name).name!=source_name or not source_name.startswith('candidate-source-search-') or not source_name.endswith('.json'):
            raise ValueError('counter_checks[].source_search_receipt全来源检索回执名无效：须使用search_all_sources返回的source_search_receipt（candidate-source-search-*.json）；不是工具执行检索回执。read_selection_candidates可查看已交付回执目录')
        source=load(directory/'reads'/source_name)
        if (source['input']['operation']!='search' or source['input']['case_id']!=evidence.manifest['case_id']
                or digest(source['result'])!=source['result_sha256'] or not evidence._exposed(source['result_sha256'])):
            raise ValueError('反证检查须包括已交付的AI和工具反馈检索，不能只搜用户输入')
        if source['result'].get('next_cursor') is not None:
            raise ValueError('全来源反证搜索尚有后续页，须先继续检索或缩小到可核范围')
        checks.add(code)
    from .candidate_item_selection import by_item
    item_tasks=by_item(dict(version=VERSION,tasks=args['tasks'],counter_checks=args['counter_checks']))
    # 选材先冻结完整材料身份；全量原文在独立产物核查阶段交付，避免阶段轮换后重读。
    # task_claim仍要求实际收到整个冻结范围，未读材料不能进入核查或取得评分资格。
    from .candidate_task_sources import build as build_source_scope
    source_scopes={row['task_id']:build_source_scope(evidence,tasks[row['task_id']])
                   for row in args['tasks'] if row['selected']}
    value=source_inventory(evidence)
    frozen = dict(version=VERSION, source_dispositions_sha256=digest(dispositions), analysis_sha256=digest(saved['analysis']),
                  fact_revisions_sha256=digest(saved.get('fact_revisions',[])),
                  task_source_scopes=source_scopes,
                  inventory_sha256=value['sha256'],source_occurrence_bindings=occurrence_bindings,unresolved_navigation_groups=[key for key,row in dispositions.items() if row['disposition']=='unresolved'],
                  unresolved_execution_tasks=unresolved_execution,
                  independent_challenges=candidate_inventory.challenges(value,saved['analysis'],alias_for_event=evidence.reverse),**args)
    if linked_contract:frozen['source_candidate_bindings']=bindings
    target = directory/'candidate-selection.json'
    if target.exists() and load(target) != frozen:
        raise ValueError('不能覆盖已冻结选材')
    save(target, frozen)
    selected_count=sum(row['selected'] for row in args['tasks'])
    return dict(state='selection_frozen', tasks=len(tasks),
                next=(('先按已保存本人行为完成P/M/J；仅E1前围绕关键交付要求核查并finish_task_claims，不逐字核查全部AI过程。必要未知与实质反证保留，全部24判据仍须完成。'
                       if focused_review(directory) else '先按任务核对实际问题、产物及来源并finish_task_claims，再开放该任务评分；不先打分再补支持。part_refs复制工具返回的claim_id/part_id对象，goal_refs只引用问题。')
                      if selected_count else '选材已冻结且无所选任务；用save_quality_item保存八个子项的空observations，再finish_analysis说明真实未选原因和来源边界；不生成能力分或评级，不把未选任务改称不适用。'),
                unresolved_navigation_groups=frozen['unresolved_navigation_groups'],
                unresolved_execution_tasks=unresolved_execution,
                selected_by_item={code: len(ids) for code,ids in item_tasks.items()})


def assessment_progress(chosen,saved):
    selected={row['task_id'] for row in chosen['tasks'] if row['selected']}
    from .candidate_item_selection import expected as selected_decisions
    expected=selected_decisions(chosen)
    counts=Counter((row['task_id'],row['facet_code']) for item in saved['items'] for row in item['quality_score']['observations'])
    actual=set(counts);missing=expected-actual
    by_item={code:[dict(task_id=task,facets=sorted(facet for owner,facet in missing if owner==task and facet.startswith(code)))
                  for task in sorted(selected) if any(owner==task and facet.startswith(code) for owner,facet in missing)] for code in ITEM_CODES}
    capabilities={case['task_id'] for item in saved['items'] for case in item.get('efficiency_cases',[])}
    return dict(expected_decisions=len(expected),saved_decisions=len(actual&expected),remaining_decisions=len(missing),
        missing_by_item={code:dict(tasks=rows[:12],remaining_tasks=len(rows),preview_only=len(rows)>12) for code,rows in by_item.items() if rows},
        unexpected=sorted(actual-expected)[:24],unexpected_count=len(actual-expected),
        duplicates=sorted(key for key,count in counts.items() if count>1)[:24],duplicate_count=sum(count>1 for count in counts.values()),
        tasks_without_capability_cases=sorted(selected-capabilities),
        instruction='只补missing_by_item列出的判据，不重复或改写已存判断；补完当前预览后重读进度。能力案例列表仅说明已有取证：E拟评有实际作用时须补真实案例，无作用依据保留缺证，不编造执行。')


def check_assessed(directory, saved):
    chosen = load(directory/'candidate-selection.json')
    if chosen.get('fact_revisions_sha256',digest([]))!=digest(saved.get('fact_revisions',[])):
        raise ValueError('选材冻结后的事实更正记录已改变')
    evidence=Evidence(directory)
    try:
        if chosen.get('inventory_sha256')!=source_inventory(evidence)['sha256']:
            raise ValueError('冻结选材的全量来源路由不一致')
    finally:evidence.close()
    if digest(state(directory)) != chosen['source_dispositions_sha256']:
        raise ValueError('来源处置在选材冻结后改变')
    if digest(saved['analysis']) != chosen['analysis_sha256']:
        raise ValueError('选材冻结后的任务事实已改变，须另建候选')
    progress=assessment_progress(chosen,saved)
    if (progress['remaining_decisions'] or progress['unexpected_count'] or progress['duplicate_count']
            or {item['item_code'] for item in saved['items']} != set(ITEM_CODES)):
        raise ValueError('所选任务判据尚未完成或混入未选任务，保持技术待完成：'+json.dumps(progress,ensure_ascii=False))


def dispatch(directory, operation, args):
    directory = Path(directory)
    verify(directory)
    evidence = Evidence(directory)
    try:
        navigation = source_inventory(evidence)['groups']
        inventory = {key:group['aliases'] for key,group in navigation.items()}
        if operation == 'candidates':
            fields(args,('cursor',))
            cursor=args['cursor']
            if type(cursor) is not int or cursor<0:raise ValueError('线索游标无效')
            from .task_agent import state as task_state
            saved={task['id']:task for task in task_state(directory,evidence)['analysis']['tasks']}
            candidates={}
            for group_id,row in state(directory).items():
                if row['disposition']=='task':candidates.setdefault(row['task_id'],[]).append(group_id)
            keys=sorted(candidates)
            candidate_occurrences={alias for group in navigation.values() for alias in group['occurrence_ids']}
            result=dict(candidates=[],total=len(keys),next_cursor=None,records=[],
                saved_task_ids=sorted(saved),selection_blockers=selection_blockers(directory,evidence,saved),
                search_receipts=search_receipt_catalog(directory,evidence),
                selection_eligibility_note='只反映既有本人输入准入条件，不是能力、机会或得分。'
                    '缺依据时保留未选原因；有真实新增原文才能补核，不为选材补造本人指派。',
                limitation='程序列出的待核线索编号，不是实际任务数或能力证据。未选编号须明确说明原因，不能虚构或靠记忆补号。')
            from .candidate_item_selection import source_links_enabled,source_link_options
            linked_contract=source_links_enabled(VERSION)
            if linked_contract:
                options=source_link_options(evidence,saved,state(directory),navigation)
                result['saved_tasks']=[dict(task_id=key,
                    stages=sorted({fact['evidence_stage']for fact in task['process']}),
                    source_candidate_options=sorted(options[key]))for key,task in sorted(saved.items())]
                result['source_link_note']='选项只证明共享已核本人输入位置，不自动证明目标相同或全部覆盖；tasks[].source_candidate_ids须显式声明实际关联，其余候选放unselected_candidates。阶段由程序按已存事实派生，不手填stages。'
            from .candidate_execution_options import enabled as execution_options_enabled,build as execution_options
            if execution_options_enabled(VERSION):
                result['execution_fact_options']=execution_options(directory,evidence,saved)
                result['execution_fact_options_note']='这些组合只表示已存工具事实引用与已交付真实查询命中的精确位置相交，可避免重复检索和抄错回执。仍须自行判断是否与本任务相关，再显式填写execution_checks；不证明任务成功、不授予新会话原文已读资格。无选项不证明没有执行，按实际疑点补核；完整查询仍见search_receipts目录。'
            for index,key in enumerate(keys[cursor:cursor+40],cursor):
                entry=dict(candidate_id=key,source_group_count=len(candidates[key]),
                source_groups_preview=candidates[key][:3],has_saved_task=key in saved,
                selection_slot='tasks' if key in saved else 'unselected_candidates',
                saved_task_title=saved[key]['title'] if key in saved else None,
                saved_stages=sorted({fact['evidence_stage'] for fact in saved[key]['process']}) if key in saved else [],
                selection_eligibility=selection_eligibility(evidence,saved[key],candidate_occurrences) if key in saved else None)
                if linked_contract:
                    matches=[dict(task_id=task_id,occurrence_ids=links[key][:4],shared_occurrence_count=len(links[key]))
                             for task_id,links in options.items()if key in links]
                    entry.update(selection_slot='explicit_task_link_or_unselected',source_link_option_count=len(matches),
                                 source_link_options=matches[:4],source_link_options_are_previews=True)
                proposed=dict(result,candidates=[*result['candidates'],entry],next_cursor=index+1 if index+1<len(keys) else None)
                measured=candidate_wire.encode(dict(proposed,delivery_context=digest(str(directory.resolve()))))
                if len(json.dumps(measured,ensure_ascii=False).encode())>24000:
                    if not result['candidates']:raise ValueError('单条选材候选及目录元数据超过交付容量，保持技术待完成')
                    break
                result=proposed
            return record_read(directory,evidence,'candidate_candidates',args,result)
        if operation == 'groups':
            fields(args, ('cursor',))
            cursor = args['cursor']
            if type(cursor) is not int or cursor < 0:
                raise ValueError('来源组游标无效')
            keys = list(inventory)[cursor:cursor+12]
            result = dict(groups=[dict(group_id=key,
                input_occurrences=len(navigation[key]['occurrence_ids']),
                record_ids_preview=navigation[key]['occurrence_ids'][:8],
                canonical_request_context_records=len(navigation[key]['canonical_request_context_ids']),
                disposition=state(directory).get(key)) for key in keys],
                total=len(inventory), next_cursor=cursor+12 if cursor+12 < len(inventory) else None,
                records=[], limitation='来源组不是业务任务，目录不证明正文已读。')
            return record_read(directory, evidence, 'candidate_groups', args, result)
        if operation == 'group':
            fields(args, ('group_id', 'cursor'))
            if args['group_id'] not in inventory or type(args['cursor']) is not int or args['cursor'] < 0:
                raise ValueError('来源组或游标无效；group_id使用导航组编号，不是context_group；按原文记录补读上下文请read_task_context')
            specification=navigation[args['group_id']]
            aliases = specification['occurrence_ids']
            result = dict(group_id=args['group_id'], records=[], next_cursor=None,
                scope='input_occurrences_only',input_occurrences=len(aliases),
                limitation='只交付本正文的输入发生；同请求反馈和其他上下文仍可通过read_task_context、search_all_sources定向补读，未在本页交付。')
            index = args['cursor']
            for alias in aliases[index:index+4]:
                pieces = edge_records(evidence,alias,600)
                candidate = dict(result, records=result['records']+pieces)
                if len(json.dumps(candidate, ensure_ascii=False).encode()) > 22000:
                    break
                result = candidate; index += 1
            if index == args['cursor'] and index < len(aliases):
                raise ValueError('单条来源边缘超过容量，需使用read_record定向补读')
            result['next_cursor'] = index if index < len(aliases) else None
            return record_read(directory, evidence, 'task_context', args, result)
        if operation == 'batch':
            fields(args, ('cursor',))
            cursor=args['cursor']
            if type(cursor) is not int or cursor < 0:
                raise ValueError('来源批次游标无效')
            pending=pending_groups(directory,evidence)
            if (pending and not (directory/'candidate-review-input.json').exists()
                    and not (task_context_reuse(directory) and delivered_navigation_page(directory,evidence,cursor))):
                raise ValueError('当前批次来源尚未处置，先save_source_dispositions；未核清也须保存unresolved：'+','.join(pending[:12]))
            defaults=dict(protocol_role='user',kind='text',requires_input_attribution=True,
                truncated=False,restricted=False,context_only=False,human_interaction=False,source_issue_count=0)
            keys=list(inventory); result=dict(groups=[],records=[],total=len(keys),offset_unit='unicode_codepoints',
                source_header_defaults=defaults,
                scope='text_navigation_with_selected_occurrences',limitation='只交付正文首尾导航；其他发生和上下文仍保留，不合并任务或行为。语义不清须补读；未读中段不冒称已核。')
            from .candidate_navigation import BODY_BYTES
            for key in keys[cursor:]:
                specification=navigation[key]
                pieces=navigation_records(evidence,specification['canonical'],key)
                header=evidence._header(evidence._row(specification['canonical']))
                source_header={name:header[name] for name in ('protocol_role','kind','requires_input_attribution','chars','truncated','restricted')}
                source_header.update(context_only=header.get('context_only',False),human_interaction=bool(header.get('human_interaction')),source_issue_count=len(header['source_issues']))
                source_header={name:value for name,value in source_header.items() if name not in defaults or value!=defaults[name]}
                group=dict(group_id=key,record_ids=[specification['canonical']],
                           input_occurrences=len(specification['occurrence_ids']),context_group=specification['context_group'],
                           context_count=specification['context_count'],
                           additional_occurrences_cursor=1 if len(specification['occurrence_ids'])>1 else None,
                           canonical_request_context_records=len(specification['canonical_request_context_ids']),
                           source_header=source_header)
                if not header['restricted']:
                    group['occurrence_ref']=dict(event_id=specification['canonical'],observation='occurrence')
                candidate=dict(result,groups=result['groups']+[group],records=result['records']+pieces,
                               next_cursor=cursor+len(result['groups'])+1 if cursor+len(result['groups'])+1<len(keys) else None)
                if len(json.dumps(candidate_wire.encode(candidate),ensure_ascii=False).encode())>BODY_BYTES:
                    break
                result=candidate
            if not result['groups'] and cursor < len(keys):
                raise ValueError('来源批次单组超过容量，使用read_source_group分页补读')
            result['next_cursor']=cursor+len(result['groups']) if cursor+len(result['groups'])<len(keys) else None
            return record_read(directory,evidence,'task_context',args,result)
        if operation == 'dispositions':
            if 'next_cursor' in args and disposition_page_alias(directory):
                return dispatch(directory,'save_batch',dict(items=args['items'],next_cursor=args['next_cursor']))
            page_proof=_navigation_proof_for_groups(directory,evidence,[row.get('group_id') for row in args.get('items',[])])
            return save_dispositions(directory, evidence, args,maximum_items=disposition_batch_limit(directory,evidence),page_proof=page_proof)
        if operation == 'save_batch':
            fields(args,('items','next_cursor'))
            ids={row['group_id'] for row in args['items']}
            current=state(directory)
            derived_cursor, corrected = derive_source_page_cursor(directory,evidence,ids,args['next_cursor'])
            if corrected:
                args=dict(args,next_cursor=derived_cursor)
            matched=False
            for file in (directory/'reads').glob('candidate-task_context-*.json'):
                proof=load(file)
                keys={row['group_id'] for row in candidate_wire.decode(proof['result']).get('groups',[])}
                if (keys and ids<=keys and keys<=set(current)|ids
                        and proof['result'].get('next_cursor')==args['next_cursor']
                        and digest(proof['result'])==proof['result_sha256'] and evidence._exposed(proof['result_sha256'])):
                    matched=True
                    break
            if not matched:
                raise ValueError('保存并续读须处置本页全部导航，next_cursor须原样引用本页回执')
            # 组合调用同稿重送可重读下一页，不得借重试改写原处置。
            if any(key in current and current[key]!=row for row in args['items'] for key in [row['group_id']]):
                raise ValueError('组合续读不能改写已保存处置；修订请显式调用dispositions')
            # 106起已保存整页可只确认续页，不要求模型重发同一批原文判断。
            if args['items'] or not open_context_targets(directory):
                save_dispositions(directory,evidence,dict(items=args['items']),maximum_items=len(keys),page_proof=proof)
            if args['next_cursor'] is None:
                return dict(state='navigation_saved',next_cursor=None,unresolved_groups=[key for key,row in state(directory).items() if row['disposition']=='unresolved'])
            return dispatch(directory,'batch',dict(cursor=args['next_cursor']))
        from .task_agent import state as saved_state
        if operation == 'selection':
            return selection(directory, evidence, saved_state(directory, evidence), args)
        raise ValueError('未知候选来源操作')
    finally:
        evidence.close()
