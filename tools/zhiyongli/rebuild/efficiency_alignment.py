"""试评说明与既定E规则对齐；只修说明，不更改分数或重新取证。"""
import copy,json,sys
from pathlib import Path
from .analysis import fields,text
from .efficiency import load,proof
from .inventory import save
from .privacy import publication_report
from .timeline import digest


def packet(directory):
    rows=[]
    for entry in load(directory/'alignment-input.json'):
        report=load(Path(entry['report']))
        if digest(report)!=entry['sha256']:raise ValueError('性质核对报告已变化')
        cases={c['id']:c for item in report['items'][6:] for c in item['efficiency_cases']}
        rows.append(dict(id=entry['id'],summary=report['summary'],
            items=[{key:item[key] for key in ['item_code','score','state','summary','band_reason','limitations']} for item in report['items'][6:]],
            cases=[{key:case[key] for key in ['id','task','goal','capability_name','trigger_mode','trigger','workflow_origin','execution_state','effect','limitations','application_review']} for case in cases.values()]))
    return dict(reports=rows,scope='只修已核对说明的规则冲突；分数、事实、原文和P/M/J冻结')


def finish(directory,args):
    fields(args,('reports',));value=packet(directory);signature=digest(value)
    if not any(signature in load(path).get('result_sha256',[]) for path in (directory/'exposures').glob('*.json')):
        raise ValueError('既有说明尚未进入实际模型输入')
    originals={entry['id']:entry for entry in load(directory/'alignment-input.json')}
    if len(args['reports'])!=len(originals) or {row['id'] for row in args['reports']}!=set(originals):raise ValueError('须覆盖且仅覆盖本次六份说明')
    output=[]
    for row in args['reports']:
        fields(row,('id','summary','items','cases'));entry=originals[row['id']];parent=load(Path(entry['report']));report=copy.deepcopy(parent)
        text(row['summary'],600);report['summary']=row['summary']
        changes={item['item_code']:item for item in row['items']}
        if len(row['items'])!=2 or set(changes)!={'E1','E2'}:raise ValueError('只能修订E两项说明')
        cases={case['id']:case for item in parent['items'][6:] for case in item['efficiency_cases']}
        triggers={case['id']:case for case in row['cases']}
        if len(row['cases'])!=len(cases) or set(triggers)!=set(cases):raise ValueError('案例不能增删')
        for case in triggers.values():
            fields(case,('id','trigger','capability_name'));text(case['trigger'],500);text(case['capability_name'],200)
        for item in report['items'][6:]:
            change=changes[item['item_code']];fields(change,('item_code','summary','band_reason','limitations'))
            for key in ['summary','band_reason']:text(change[key],600)
            if not isinstance(change['limitations'],list):raise ValueError('边界必须为数组')
            for limit in change['limitations']:text(limit,500)
            item.update({key:change[key] for key in ['summary','band_reason','limitations']})
            for case in item['efficiency_cases']:
                for key in ['trigger','capability_name']:case[key]=triggers[case['id']][key]
        if report['items'][:6]!=parent['items'][:6] or report['calculation']!=parent['calculation']:raise ValueError('说明对齐不能改变分数或P/M/J')
        report['efficiency_review'].update(wording_alignment='one_shared_model_request',application_report_sha256=parent['sha256'])
        report.pop('sha256');report['sha256']=digest(report);report=publication_report(report)
        target=directory/row['id']/'report.json';save(target,report);output.append(dict(id=row['id'],report=str(target),sha256=report['sha256']))
    save(directory/'alignment-decisions.json',args);save(directory/'report-map.json',output)
    save(directory/'submitted.json',dict(reports=output));save(directory/'validation.json',dict(candidate_sha256=digest(load(directory/'submitted.json'))))
    return dict(saved=True,reports=len(output))


if __name__=='__main__':
    request=json.load(sys.stdin);directory=Path(sys.argv[1])
    result=proof(directory,packet(directory),'wording_alignment',{}) if request['operation']=='packet' else finish(directory,request['args'])
    print(json.dumps(result,ensure_ascii=False))
