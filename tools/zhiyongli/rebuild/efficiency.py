"""仅重评E：复用冻结来源和P/M/J，通过可追溯能力案例生成本地试评修订。"""
import copy
import json
from pathlib import Path
import sqlite3
import sys
import zlib

from .analysis import fields,text
from .evidence import Evidence
from .inventory import save
from .privacy import publication_report
from .rules import EFFICIENCY_CANDIDATE,rubric
from .scores import BANDS,weekly,monthly_assessment
from .task_index import agent_envelope
from .timeline import digest

TRIGGERS={'command','named_language','task_implicit','agent_selected','standing_delegation','direct_request'}
STATUSES={'planned','invoked','partial','completed','failed','not_recorded'}
KINDS={'skill','mcp','workflow','direct_model'}
ORIGINS={'personal_preset','existing_workflow','agent_planned','none'}


def load(path):return json.loads(path.read_text())


def evaluation_rule():
    value=rubric(EFFICIENCY_CANDIDATE)
    return dict(rule_id=value['rule_id'],items=value['items'][6:],anchors=value['anchors'],boundaries=value['boundaries'][-5:])


def prepare(parent,baseline,directory):
    """只复制小型合同；原始数据库与旧候选只读复用，不改变原目录。"""
    directory=Path(directory);directory.mkdir(parents=True,exist_ok=False,mode=0o700)
    report=load(Path(baseline));manifest=load(Path(parent)/'manifest.json')
    if report['source']['case_id']!=manifest['case_id'] or report['source']['user_id']!=manifest['user_id']:
        raise ValueError('原报告与冻结人员/周期不一致')
    save(directory/'baseline-report.json',report)
    save(directory/'manifest.json',manifest)
    save(directory/'efficiency-input.json',dict(parent=str(Path(parent).resolve()),baseline_sha256=digest(report),
        frozen_pmj_sha256=digest([x for x in report['items'] if not x['item_code'].startswith('E')]),
        rule_id=EFFICIENCY_CANDIDATE))
    save(directory/'efficiency-state.json',dict(cases=[],items=[]))
    build_index(directory)


def build_index(directory):
    """全文索引去重后的能力与配置记录；只作导航，不把可用列表当调用。"""
    target=directory/'capability-index.sqlite'
    if target.exists():return
    original=Path(load(directory/'efficiency-input.json')['parent'])/'task-index.sqlite'
    evidence=Evidence(directory)
    try:
        with sqlite3.connect(original.as_uri()+'?mode=ro',uri=True) as db:
            candidates=db.execute("SELECT alias FROM records WHERE kind IN ('tool_call','tool_result') ORDER BY rowid").fetchall()
        seen=set()
        with sqlite3.connect(target) as db:
            db.execute('CREATE VIRTUAL TABLE capabilities USING fts5(alias UNINDEXED,kind UNINDEXED,tool_name,body)')
            for (alias,) in candidates:
                row=evidence._row(alias);signature=(row['kind'],row['body_sha256'])
                if signature in seen:continue
                seen.add(signature)
                body=zlib.decompress(evidence.db.execute('SELECT compressed FROM bodies WHERE sha256=?',(row['body_sha256'],)).fetchone()[0]).decode()
                db.execute('INSERT INTO capabilities VALUES(?,?,?,?)',(alias,row['kind'],row['tool_name'] or '',body))
            db.commit()
    finally:evidence.close()


def proof(directory,result,operation,args):
    save(directory/'reads'/('efficiency-'+digest([operation,args])+'.json'),
        dict(input=dict(case_id=load(directory/'manifest.json')['case_id'],operation='efficiency_'+operation,args=args),
             result=result,result_sha256=digest(result)))
    return result


def refs(evidence,values,*,saved_facts=False):
    if not isinstance(values,list) or len(values)>8:raise ValueError('每组最多8条已读原文依据')
    for ref in values:
        if set(ref)!={'event_id','span_id'} and not (saved_facts and set(ref) in ({'event_id','quote'},{'event_id','start','end','quote'})):
            raise ValueError('只引用已读片段；已保存事实也可使用经逐字核验的quote及定位')
        evidence.cite(ref)
    return values


def related(directory,evidence,args):
    fields(args,('event_id','cursor','limit'));row=evidence._row(args['event_id'])
    if type(args['cursor']) is not int or args['cursor']<0 or not 1<=args['limit']<=20:raise ValueError('关联分页参数无效')
    parent=Path(load(directory/'efficiency-input.json')['parent']);ids=[]
    if row['call_id'] and row['session_id']:
        ids=[r[0] for r in evidence.db.execute('SELECT id FROM events WHERE user_id=? AND session_id=? AND call_id=? AND active=1',
            (row['user_id'],row['session_id'],row['call_id'])) if r[0] in evidence.allowed]
    with sqlite3.connect((parent/'task-index.sqlite').as_uri()+'?mode=ro',uri=True) as db:
        ids.extend(r[0] for r in db.execute('SELECT event_id FROM records WHERE request_row=? ORDER BY rowid',(row['request_row'],)))
    selected=list(dict.fromkeys(ids));pieces=[];seen=set()
    for identity in selected:
        other=evidence._row(identity);signature=(other['kind'],other['body_sha256'])
        if signature in seen:continue
        seen.add(signature);header=evidence._view_header(other)
        pieces.append(dict(header,call_id=other['call_id'],relation='same_call_id' if row['call_id'] and row['call_id']==other['call_id'] else 'same_request'))
    start=args['cursor'];end=start+args['limit']
    return proof(directory,dict(records=pieces[start:end],next_cursor=end if end<len(pieces) else None,
        limitation='同调用ID或同请求的出现关系，不自动证明本人、实际发生时刻或同一任务；重复正文只合并导航。'),'related',args)


def validate_case(evidence,value,*,saved_facts=False,allow_generic_tool=False):
    fields(value,('id','task','goal','capability_kind','capability_name','workflow_origin','trigger_mode','trigger',
        'trigger_refs','definition','definition_refs','execution_state','steps','execution_refs','effect','limitations'))
    for key in ['id','task','goal','capability_name','trigger','definition','effect']:text(value[key],1600)
    kinds = KINDS | ({'tool'} if allow_generic_tool else set())
    if value['capability_kind'] not in kinds or value['workflow_origin'] not in ORIGINS or value['trigger_mode'] not in TRIGGERS or value['execution_state'] not in STATUSES:
        raise ValueError('能力、来源、触发方式或执行状态未登记')
    for key in ['trigger_refs','definition_refs','execution_refs']:refs(evidence,value[key],saved_facts=saved_facts)
    if not value['trigger_refs']:raise ValueError('须引用用户任务触发或持续委托依据')
    for ref in value['trigger_refs']:
        row=evidence._row(ref['event_id']);header=evidence._header(row)
        if header['kind'] in {'tool_call','tool_result'} or header['protocol_role']=='assistant':raise ValueError('AI或工具动作不能替代本人任务/委托')
        body=zlib.decompress(evidence.db.execute('SELECT compressed FROM bodies WHERE sha256=?',(row['body_sha256'],)).fetchone()[0]).decode()
        if agent_envelope(body):raise ValueError('其他Agent封套不能当作本人触发')
    if value['trigger_mode']=='standing_delegation' and not value['definition_refs']:
        raise ValueError('后台运行须有有效配置/持续委托依据')
    if not isinstance(value['steps'],list) or len(value['steps'])>8:raise ValueError('流程最多记录8个关键步骤')
    for step in value['steps']:
        fields(step,('name','state','refs'));text(step['name'],300)
        if step['state'] not in STATUSES:raise ValueError('步骤状态未登记')
        refs(evidence,step['refs'],saved_facts=saved_facts)
        if step['state'] not in {'planned','not_recorded'} and not step['refs']:raise ValueError('实际步骤须有原文依据')
    kinds={evidence._header(evidence._row(ref['event_id']))['kind'] for ref in value['execution_refs']}
    if value['execution_state'] not in {'planned','not_recorded'} and not value['execution_refs']:
        raise ValueError('执行状态须有调用或结果依据')
    if value['capability_kind']!='direct_model':
        if value['execution_state'] in {'invoked','partial','completed','failed'} and not kinds&{'tool_call','tool_result'}:
            raise ValueError('仅AI自报或能力目录不能证明实际调用')
        if value['execution_state']=='completed' and 'tool_result' not in kinds:
            raise ValueError('只有调用不能声称完成；须有结果，或收窄为invoked/partial')
    if not isinstance(value['limitations'],list) or any(not isinstance(x,str) for x in value['limitations']):raise ValueError('资料边界须为文本数组')
    return value


def save_item(directory,evidence,args):
    fields(args,('item_code','state','score','summary','band_reason','case_ids','limitations','responsibility'))
    if args['item_code'] not in {'E1','E2'} or args['state'] not in {'scored','unobservable','unattributed'}:
        raise ValueError('本次只处置E1/E2，缺证不补零')
    current=load(directory/'efficiency-state.json')
    if any(x['item_code']==args['item_code'] for x in current['items']):raise ValueError('已保存分项不重复重评')
    cases={x['id']:x for x in current['cases']}
    if any(key not in cases for key in args['case_ids']):raise ValueError('分项引用未保存的能力案例')
    if args['state']=='scored':
        if type(args['score']) is not int or args['score'] not in BANDS:raise ValueError('分数须为登记档位')
        if args['score']<70:
            fields(args['responsibility'],('knowable','controllable','alternative','impact','refs'))
            for key in ['knowable','controllable','alternative','impact']:text(args['responsibility'][key],1000)
            if not refs(evidence,args['responsibility']['refs']):raise ValueError('负向档位须有具体归责原文')
        elif args['responsibility'] is not None:raise ValueError('正向档位无需不足归责')
        if not args['case_ids']:raise ValueError('评分须有能力或流程案例')
        for key in args['case_ids']:
            case=cases[key]
            if case['execution_state'] in {'planned','not_recorded'}:raise ValueError('仅计划或未记录不能作为本次实际应用的正分依据')
            if args['item_code']=='E2' and (len(case['steps'])<2 or case['workflow_origin']=='none'):
                raise ValueError('E2须有相互衔接的流程步骤；单独材料或工具名不构成工作流')
            if args['item_code']=='E2' and case['workflow_origin']=='personal_preset' and not case['definition_refs']:
                raise ValueError('个人既定流程须有约定或配置定义依据')
    elif args['score'] is not None:raise ValueError('未评分不能携带数值')
    for key in ['summary','band_reason']:text(args[key],2200)
    current['items'].append(args);save(directory/'efficiency-state.json',current)
    return dict(saved=args['item_code'],remaining=[x for x in ['E1','E2'] if x not in {i['item_code'] for i in current['items']}])


def compose(directory,evidence,summary):
    original=load(directory/'baseline-report.json');inputs=load(directory/'efficiency-input.json');saved=load(directory/'efficiency-state.json')
    if digest(original)!=inputs['baseline_sha256'] or {x['item_code'] for x in saved['items']}!={'E1','E2'}:
        raise ValueError('原报告变化或E尚未处置完整')
    report=copy.deepcopy(original);definition=rubric(EFFICIENCY_CANDIDATE);new_cases={}
    def citation(ref):
        verified=evidence.cite(ref);row=evidence._row(ref['event_id']);header=evidence._header(row)
        raw=zlib.decompress(evidence.db.execute('SELECT compressed FROM bodies WHERE sha256=?',(row['body_sha256'],)).fetchone()[0]).decode()
        key='c'+digest([verified['event_id'],verified['start'],verified['end']])[:20]
        report['citations'][key]=dict(id=key,record_id=ref['event_id'],protocol_role=header['protocol_role'],kind=header['kind'],
            attribution=None,captured_at=header['captured_at'],occurred_at=None,timestamp_basis='audit_capture',quote=verified['quote'],
            observation=None,context=dict(start=max(0,verified['start']-250),end=min(len(raw),verified['end']+250),total_chars=len(raw),
                text=raw[max(0,verified['start']-250):verified['end']+250],complete=verified['start']<=250 and verified['end']+250>=len(raw)),
            proof=verified,limitations=[])
        return key
    for case in saved['cases']:
        value=copy.deepcopy(case)
        for key in ['trigger_refs','definition_refs','execution_refs']:value[key]=[citation(ref) for ref in value[key]]
        for step in value['steps']:step['refs']=[citation(ref) for ref in step['refs']]
        new_cases[value['id']]=value
    items=[]
    for row in saved['items']:
        rule=next(x for x in definition['items'] if x['item_code']==row['item_code'])
        items.append(dict(item_code=row['item_code'],name=rule['name'],criterion=rule['criterion'],state=row['state'],score=row['score'],
            summary=row['summary'],band_reason=row['band_reason'],adjacent_band_reason=None,necessary_gap=row['state']=='scored' and row['score']<=40,blocking=False,
            assessments=[],linked_items=[],limitations=row['limitations'],efficiency_cases=[new_cases[key] for key in row['case_ids']]))
    report['items']=[x for x in report['items'] if not x['item_code'].startswith('E')]+sorted(items,key=lambda x:x['item_code'])
    if digest(report['items'][:6])!=inputs['frozen_pmj_sha256']:raise ValueError('P/M/J判断被改变')
    period=report['period'];options=dict(source_complete=True,expected_items=[x['item_code'] for x in definition['items']])
    is_month=period['start'][8:10]=='01' and period['end'][8:10]=='01'
    report['calculation']=(monthly_assessment(report['items'],period['start'][:10],period['end'][:10],**options) if is_month else weekly(report['items'],**options))
    if report['calculation']['dimensions'][:3]!=original['calculation']['dimensions'][:3]:raise ValueError('P/M/J维度发生变化')
    report.update(status='research_candidate',rule=definition,summary=summary,
        efficiency_review=dict(version='zhiyongli-efficiency-pilot-20261130.1',baseline_sha256=inputs['baseline_sha256'],
            frozen_pmj_sha256=inputs['frozen_pmj_sha256'],previous_e=original['calculation']['dimensions'][3]['score'],
            current_e=report['calculation']['dimensions'][3]['score'],scope='E_only'))
    report.pop('sha256');report['sha256']=digest(report)
    return publication_report(report)


def dispatch(directory,operation,args):
    evidence=Evidence(directory)
    try:
        current=load(directory/'efficiency-state.json');native_path=directory/'run-state.json'
        native=load(native_path) if native_path.exists() else {}
        used=native.get('resume_requests',0)+native.get('requests',0);remaining=native.get('request_limit',36)-used
        if operation in {'search','read','related'} and (remaining<=10 or used>=20 and len(current['cases'])>=2):
            return dict(phase='assessment',remaining_requests=remaining,saved_cases=[c['id'] for c in current['cases']],
                next='原文补读阶段已封口；调用read_efficiency_progress获取已保存案例与规则，完成E1/E2和finish_analysis。不要继续检索。')
        if operation=='overview':
            parent=load(directory/'baseline-report.json');tasks=[dict(id=t['id'],title=t['title'],goal=t['goal'],
                anchors=list(dict.fromkeys(parent['citations'][key]['record_id'] for key in t['goal_refs']))) for t in parent['tasks']]
            with sqlite3.connect(directory/'capability-index.sqlite') as db:
                names=db.execute("SELECT tool_name,count(*) FROM capabilities WHERE kind='tool_call' GROUP BY tool_name ORDER BY count(*) DESC LIMIT 24").fetchall()
            return proof(directory,dict(period=parent['period'],rubric=evaluation_rule(),tasks=tasks,tool_navigation=names,
                limitation='旧任务仅作导航，不代表E候选全集；调用记录可能为历史重复，不按次数加分。'),operation,args)
        if operation=='search':
            fields(args,('terms','cursor'));terms=args['terms'];cursor=args['cursor']
            if not 1<=len(terms)<=5 or any(not isinstance(t,str) or not 2<=len(t)<=80 for t in terms) or type(cursor) is not int or cursor<0:
                raise ValueError('检索使用1至5个具体词，cursor须为非负整数')
            parent=Path(load(directory/'efficiency-input.json')['parent'])
            # 原任务索引与能力索引各自分页，均保留完整正文供定向补读。
            where=' OR '.join('body LIKE ? ESCAPE \'\\\'' for _ in terms);params=['%'+t.replace('\\','\\\\').replace('%','\\%').replace('_','\\_')+'%' for t in terms]
            # page只读取父任务索引，Evidence仍绑定当前相同冻结范围。
            with sqlite3.connect((parent/'task-index.sqlite').as_uri()+'?mode=ro',uri=True) as db:
                docs=db.execute('SELECT d.alias,d.preview FROM documents d WHERE d.id IN (SELECT rowid FROM search WHERE '+where+') ORDER BY d.id LIMIT 8 OFFSET ?',[*params,cursor]).fetchall()
            with sqlite3.connect(directory/'capability-index.sqlite') as db:
                rows=db.execute('SELECT alias,kind,tool_name,body FROM capabilities WHERE '+where+' ORDER BY rowid LIMIT 8 OFFSET ?',[*params,cursor]).fetchall()
            matches=[]
            for alias,kind,name,body in rows:
                offset=min((body.lower().find(term.lower()) for term in terms if term.lower() in body.lower()),default=0)
                matches.append(dict(event_id=alias,kind=kind,tool_name=name,match_start=max(0,offset-100),preview=body[max(0,offset-100):offset+220]))
            return proof(directory,dict(inputs=[dict(event_id=a,preview=b[:220]) for a,b in docs],
                capabilities=matches,
                cursor=cursor,next_cursor=cursor+8 if len(docs)==8 or len(rows)==8 else None,
                records=[],limitation='仅导航；引用先read_evidence，目录和预览不是已读原文。'),operation,args)
        if operation=='read':
            args=dict(args,max_chars=min(args['max_chars'],2400))
            return evidence.dispatch('read',args,'efficiency-read-'+digest(args)+'.json')
        if operation=='related':return related(directory,evidence,args)
        if operation=='progress':
            quotes={}
            for case in current['cases']:
                for ref in [*case['trigger_refs'],*case['definition_refs'],*case['execution_refs']]:
                    verified=evidence.cite(ref);quotes[ref['event_id']+'/'+ref['span_id']]=dict(quote=verified['quote'],kind=evidence._header(evidence._row(ref['event_id']))['kind'])
            return proof(directory,dict(cases=current['cases'],items=current['items'],sources=quotes,rubric=evaluation_rule(),remaining_requests=remaining),'progress',{})
        if operation=='case':
            value=validate_case(evidence,args['case'])
            old=next((c for c in current['cases'] if c['id']==value['id']),None)
            if old and old!=value:raise ValueError('已保存案例不能覆盖；新范围使用新编号')
            if not old:
                if len(current['cases'])>=6:raise ValueError('已保存6个案例，使用现有证据完成两项，不继续扩张')
                current['cases'].append(value);save(directory/'efficiency-state.json',current)
            return dict(saved=value['id'])
        if operation=='item':return save_item(directory,evidence,args)
        if operation=='finish':
            fields(args,('summary',));text(args['summary'],2400)
            result=compose(directory,evidence,args['summary']);save(directory/'report.json',result)
            save(directory/'submitted.json',dict(rule_id=EFFICIENCY_CANDIDATE,case_id=evidence.manifest['case_id'],
                state_sha256=digest(current),report_sha256=result['sha256']))
            save(directory/'validation.json',dict(candidate_sha256=digest(load(directory/'submitted.json'))))
            return dict(saved=True,score=result['calculation']['score'])
        raise ValueError('未知E评审操作')
    finally:evidence.close()


if __name__=='__main__':
    request=json.load(sys.stdin);print(json.dumps(dispatch(Path(sys.argv[1]),request['operation'],request['args']),ensure_ascii=False))
