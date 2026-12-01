"""一次E应用性质核对：按Skill执行与把Skill当材料分开，保留初稿。"""
import copy
import json
from pathlib import Path
import sys

from .analysis import fields,text
from .efficiency import load,proof,TRIGGERS,STATUSES,ORIGINS
from .inventory import save
from .privacy import publication_report
from .scores import BANDS,weekly,monthly_assessment
from .timeline import digest

ROLES={'applied','material_only','planned_only','available_only','uncertain'}


def packet(directory):
    binding=load(directory/'review-input.json');parent=load(Path(binding['parent'])/'report.json')
    if digest(parent)!=binding['parent_sha256']:raise ValueError('初稿被改写，不能继续核对')
    cases={c['id']:c for item in parent['items'][6:] for c in item['efficiency_cases']}
    cited={key for c in cases.values() for key in [*c['trigger_refs'],*c['definition_refs'],*c['execution_refs'],*[r for s in c['steps'] for r in s['refs']]]}
    # 上下文已包含完整摘句；不重复传输摘句、案例和与E无关的判据。
    sources={key:{**{name:parent['citations'][key][name] for name in ['record_id','protocol_role','kind']},
                  'text':parent['citations'][key]['context']['text']} for key in cited}
    items=[{key:value for key,value in item.items() if key not in {'efficiency_cases','assessments'}} for item in parent['items'][6:]]
    rule={key:parent['rule'][key] for key in ['rule_id','bands','anchors','boundaries']}
    rule['items']=parent['rule']['items'][6:]
    return parent,dict(cases=list(cases.values()),items=items,sources=sources,rule=rule)


def finish(directory,args):
    fields(args,('decisions','items','summary'));parent,value=packet(directory);cases={c['id']:c for c in value['cases']};decisions={}
    signature=digest(value);case_id=load(directory/'manifest.json')['case_id']
    if not any(signature in load(p).get('result_sha256',[]) and load(p).get('case_id')==case_id for p in (directory/'exposures').glob('*.json')):
        raise ValueError('核对原文尚未进入模型输入，不能提交')
    for row in args['decisions']:
        fields(row,('id','use_role','eligible_items','reason','capability_name','workflow_origin','trigger_mode','execution_state','definition','effect','limitations','source_ids'))
        if row['id'] not in cases or row['id'] in decisions or row['use_role'] not in ROLES:raise ValueError('核对案例缺失、重复或性质未登记')
        if set(row['eligible_items'])-{'E1','E2'} or any(key not in value['sources'] for key in row['source_ids']):raise ValueError('核对须引用本次真实案例与原文')
        if row['use_role']!='applied' and row['eligible_items']:raise ValueError('仅材料、计划、可用或未决不能贡献正分')
        if row['workflow_origin'] not in ORIGINS or row['execution_state'] not in STATUSES or row['trigger_mode'] not in TRIGGERS|{'activation_observed'}:raise ValueError('修订状态未登记')
        for name in ['reason','capability_name','definition','effect']:text(row[name],2000)
        if not row['source_ids']:raise ValueError('应用性质核对必须有原文依据')
        decisions[row['id']]=row
    if set(decisions)!=set(cases):raise ValueError('每个案例须恰好核对一次')
    if {i['item_code'] for i in args['items']}!={'E1','E2'} or len(args['items'])!=2:raise ValueError('只核对E两项')
    result=copy.deepcopy(parent);new=[]
    for item in args['items']:
        fields(item,('item_code','state','score','summary','band_reason','case_ids','limitations'))
        code=item['item_code'];old=next(i for i in parent['items'] if i['item_code']==code)
        if item['state'] not in {'scored','unobservable','unattributed'}:raise ValueError('不以执行技术状态代替使用表现')
        if item['state']=='scored':
            if type(item['score']) is not int or item['score'] not in BANDS:raise ValueError('档位无效')
            if item['score']<70:raise ValueError('本次核对不新增缺乏独立归责调查的负向分；缺证请保留缺证')
            if not item['case_ids']:raise ValueError('评分必须有实际应用案例')
        elif item['score'] is not None:raise ValueError('缺证不补分')
        selected=[]
        for key in item['case_ids']:
            decision=decisions.get(key)
            if not decision or code not in decision['eligible_items']:raise ValueError('分项不能引用未支持的应用')
            if code=='E2' and (len(cases[key]['steps'])<2 or decision['workflow_origin']=='none'):
                raise ValueError('工作流正分须有衔接步骤，普通材料读取不能代替')
            case=copy.deepcopy(cases[key]);case.update({name:decision[name] for name in ['capability_name','workflow_origin','trigger_mode','execution_state','definition','effect','limitations']})
            case.update(use_role=decision['use_role'],application_review=decision['reason']);selected.append(case)
        for name in ['summary','band_reason']:text(item[name],2400)
        new.append(dict(old,state=item['state'],score=item['score'],summary=item['summary'],band_reason=item['band_reason'],
            necessary_gap=False,limitations=item['limitations'],efficiency_cases=selected))
    result['items']=result['items'][:6]+sorted(new,key=lambda x:x['item_code'])
    options=dict(source_complete=True,expected_items=[x['item_code'] for x in result['rule']['items']]);period=result['period']
    is_month=period['start'][8:10]=='01' and period['end'][8:10]=='01'
    result['calculation']=monthly_assessment(result['items'],period['start'][:10],period['end'][:10],**options) if is_month else weekly(result['items'],**options)
    if result['items'][:6]!=parent['items'][:6] or result['calculation']['dimensions'][:3]!=parent['calculation']['dimensions'][:3]:raise ValueError('P/M/J不能改动')
    text(args['summary'],2400);result['summary']=args['summary']
    excluded=[dict(id=row['id'],name=row['capability_name'],role=row['use_role'],reason=row['reason'],source_ids=row['source_ids']) for row in decisions.values() if not row['eligible_items']]
    result['efficiency_review'].update(application_check='single_bounded_review',first_candidate_sha256=parent['sha256'],excluded_cases=excluded,
        current_e=result['calculation']['dimensions'][3]['score'])
    result.pop('sha256');result['sha256']=digest(result);result=publication_report(result)
    save(directory/'decisions.json',args);save(directory/'report.json',result)
    save(directory/'submitted.json',dict(parent_sha256=parent['sha256'],report_sha256=result['sha256'],decision_sha256=digest(args)))
    save(directory/'validation.json',dict(candidate_sha256=digest(load(directory/'submitted.json'))))
    return dict(saved=True)


def dispatch(directory,operation,args):
    if operation=='read':
        _,value=packet(directory)
        return proof(directory,value,'application_check',{})
    if operation=='finish':return finish(directory,args)
    raise ValueError('未知应用核对操作')


if __name__=='__main__':
    request=json.load(sys.stdin);print(json.dumps(dispatch(Path(sys.argv[1]),request['operation'],request['args']),ensure_ascii=False))
