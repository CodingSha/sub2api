"""用已核来源制作一次语义审查材料；审查意见不自动改写原候选或数值。"""
import argparse
import json
from pathlib import Path
import sys

from .evidence import Evidence
from .inventory import save
from .timeline import digest


VERSION='zhiyongli-semantic-audit-20261129.9'


def packet(parent,output,*,target_scope='all',page_size=5,task_fields=False):
    if target_scope not in {'all','period_judgments'}:raise ValueError('未登记的语义复查范围')
    if page_size is not None and (type(page_size) is not int or not 1<=page_size<=5):
        raise ValueError('复查每页须为1至5个目标')
    original=json.loads((parent/'submitted.json').read_text());candidate=original;rubric=None
    if type(task_fields) is not bool or task_fields and (target_scope!='all' or original['version'].startswith('zhiyongli-period-review-')):
        raise ValueError('任务字段复查只适用于事实候选的完整复查')
    if target_scope=='period_judgments' and not original['version'].startswith('zhiyongli-period-review-'):
        raise ValueError('分项复查范围只适用于周期候选')
    if original['version'].startswith('zhiyongli-period-review-'):
        from .period import packet as period_packet
        context=period_packet(parent);rubric=context['rubric']
        candidate=dict(input_attributions=context['input_attributions'],tasks=context['tasks'],judgments=original['behaviors'],
            items=[{**{key:value for key,value in item.items() if key!='assessments'},
                    'behavior_ids':[row['id'] for row in item['assessments']]} for item in original['items']])
        if 'fact_constraints' in context:candidate['fact_constraints']=context['fact_constraints']
    sources={};mapping={}
    evidence=Evidence(parent)
    def reference(ref):
        key=digest(ref)
        if key not in mapping:
            proof=evidence.cite(ref)
            source_id='c'+str(len(mapping)+1);mapping[key]=source_id
            header=evidence._header(evidence._row(ref['event_id']))
            sources[source_id]=dict(record_id=ref['event_id'],protocol_role=header['protocol_role'],
                kind=header['kind'],side=header['side'],requires_input_attribution=header['requires_input_attribution'],
                quote=proof.get('quote'),observation=ref.get('observation'),proof=proof)
            if 'human_interaction' in header:sources[source_id]['human_interaction']=header['human_interaction']
        return mapping[key]
    def replace(value):
        if isinstance(value,dict):
            if 'event_id' in value and set(value) in ({'event_id','span_id'},{'event_id','quote'},
                                                      {'event_id','start','end','quote'},{'event_id','observation'}):
                return dict(source_id=reference(value))
            return {key:replace(item) for key,item in value.items()}
        if isinstance(value,list):return [replace(item) for item in value]
        return value
    try:
        value=dict(case_id=evidence.manifest['case_id'],candidate_sha256=digest(original),
                   candidate=replace(candidate),sources=sources,rubric=rubric,
                   limitation='引文经程序核验，原候选的判断和输入归属仍待审查；未提供的事实不补造。')
        targets=[dict(target_type=kind,target_id=row[key]) for kind,field,key in [('input','input_attributions','event_id'),
                 ('task','tasks','id'),('judgment','judgments','id'),('item','items','item_code')] for row in candidate.get(field,[])
                 if (target_scope=='all' or kind in {'judgment','item'}) and not (task_fields and kind=='task')]
        if task_fields:
            groups={'goal':['title','goal','goal_state','goal_refs'],'outcome':['outcome','outcome_refs'],'limitations':['limitations']}
            value['task_review_fields']=[dict(target_id=task['id']+'#'+section,task_id=task['id'],section=section,fields=fields)
                for task in candidate['tasks'] for section,fields in groups.items()]
            targets.extend(dict(target_type='task',target_id=row['target_id']) for row in value['task_review_fields'])
        if target_scope=='all':targets += [dict(target_type='fact',target_id=task['id']+'/'+fact['id'])
            for task in candidate['tasks'] for fact in task['process'] if 'evidence_stage' in fact]
        value.update(target_scope=target_scope,review_targets=targets)
        if target_scope=='period_judgments' or page_size is not None:value['context_policy']='cited_source_windows_v1'
        if page_size is not None:value.update(delivery='target_pages_v1',page_size=page_size)
        if rubric:
            value['item_policies']=[dict(item_code=item['item_code'],name=item['name'],criterion=item['criterion'],
                eligible_stages=sorted({stage for facet in item.get('observation_facets',[]) for stage in facet['eligible_stages']}),
                observation_facets=item.get('observation_facets',[]),facets_are_alternatives=True) for item in rubric['items']]
        save(output/'review-packet.json',value)
        save(output/'review-packet-sha.json',dict(sha256=digest(value)))
        return value
    finally:evidence.close()


def read_packet(directory):
    inheritance=directory/'review-inheritance.json'
    if inheritance.exists():
        from .fact_revision import verify
        verify(directory)
        expected=json.loads(inheritance.read_text())['retained_findings']
        staged=json.loads((directory/'review-staged.json').read_text())
        saved={(row['target_type'],row['target_id']):row for row in staged}
        if len(saved)!=len(staged) or any(saved.get((row['target_type'],row['target_id']))!=row for row in expected):
            raise ValueError('未受影响的原复查意见须原样继承，不得删除或改写')
    value=json.loads((directory/'review-packet.json').read_text())
    if digest(value)!=json.loads((directory/'review-packet-sha.json').read_text())['sha256']:
        raise ValueError('语义审查材料签名不符')
    return value


def review_page(value,page):
    size=value['page_size'];count=(len(value['review_targets'])+size-1)//size
    if type(page) is not int or not 0<=page<count:raise ValueError('复查页码越界')
    targets=value['review_targets'][page*size:(page+1)*size]
    keys={(row['target_type'],row['target_id']) for row in targets};original=value['candidate']
    items=[row for row in original.get('items',[]) if ('item',row['item_code']) in keys]
    behavior_ids={key for row in items for key in row['behavior_ids']}
    judgments=[row for row in original.get('judgments',[]) if ('judgment',row['id']) in keys or row['id'] in behavior_ids]
    facts={key for row in judgments for key in row['fact_ids']}
    tasks=[]
    for task in original['tasks']:
        sections={row['section'] for row in value.get('task_review_fields',[]) if row['task_id']==task['id']
                  and ('task',row['target_id']) in keys}
        selected=[fact for fact in task['process'] if ('fact',task['id']+'/'+fact['id']) in keys or fact['id'] in facts]
        # 无行为的分项仍须看到本期事实与产出，避免把未观察误判为没有适用机会。
        if ('task',task['id']) in keys or 'goal' in sections or any(not row['behavior_ids'] for row in items):selected=task['process']
        if selected or ('task',task['id']) in keys or sections:
            shown=dict(task,process=selected)
            if value.get('task_review_fields'):
                if 'limitations' not in sections:shown.pop('limitations',None)
                if not selected and 'outcome' not in sections:
                    shown.pop('outcome',None);shown.pop('outcome_refs',None)
            tasks.append(shown)
    candidate=dict(tasks=tasks,judgments=judgments,items=items)
    source_ids=set()
    def collect(item):
        if isinstance(item,dict):
            if 'source_id' in item:source_ids.add(item['source_id'])
            for child in item.values():collect(child)
        elif isinstance(item,list):
            for child in item:collect(child)
    collect(candidate)
    event_ids={value['sources'][key]['record_id'] for key in source_ids}
    candidate['input_attributions']=[row for row in original['input_attributions']
        if ('input',row['event_id']) in keys or row['event_id'] in event_ids]
    if 'fact_constraints' in original:candidate['fact_constraints']=original['fact_constraints']
    collect(candidate)
    item_codes={row['item_code'] for row in items+judgments}
    return dict(page=page,next_page=page+1 if page+1<count else None,review_targets=targets,candidate=candidate,
        sources={key:{k:v for k,v in value['sources'][key].items() if k!='proof'} for key in sorted(source_ids)},
        item_policies=[row for row in value.get('item_policies',[]) if row['item_code'] in item_codes],
        **({'task_review_fields':[row for row in value['task_review_fields'] if ('task',row['target_id']) in keys]}
           if 'task_review_fields' in value else {}),
        **({'judgment_policy':{key:value['rubric'][key] for key in ('assessment_unit','duplicate_policy','band_explanation')
                              if key in value['rubric']}} if (value.get('rubric') or {}).get('assessment_unit') else {}),
        task_inventory=[{key:row[key] for key in ('id','title','goal')} for row in original['tasks']],
        comparison_inventory=[{key:row[key] for key in ('id','task_id','item_code','behavior','fact_ids')+
            (('reason',) if (value.get('rubric') or {}).get('assessment_unit')=='quality_aspect' else ()) if key in row}
            for row in original.get('judgments',[])] if items or judgments else [],
        limitation='只审本页目标；关联事实与全期行为目录供核对主体、适用机会和重复作用，不新增审查目标。')


def dispatch(directory,operation,args):
    value=read_packet(directory)
    if operation=='read':
        public=dict(value,sources={key:{k:v for k,v in row.items() if k!='proof'} for key,row in value['sources'].items()})
        if value.get('delivery')=='target_pages_v1':
            staged_path=directory/'review-staged.json'
            staged=json.loads(staged_path.read_text()) if staged_path.exists() else []
            done={(row['target_type'],row['target_id']) for row in staged}
            next_page=next((i//value['page_size'] for i,row in enumerate(value['review_targets'])
                if (row['target_type'],row['target_id']) not in done),None)
            public={key:value[key] for key in ('case_id','candidate_sha256','target_scope','delivery','page_size')}
            public.update(target_count=len(value['review_targets']),
                page_count=(len(value['review_targets'])+value['page_size']-1)//value['page_size'],
                saved_findings=staged,next_page=next_page,
                next_operation='finish_analysis' if next_page is None else 'read_review_page(page='+str(next_page)+')',
                limitation='按页阅读并保存；未保存本页全部目标前不能读下一页。全部页完成才提交，不改写原候选。')
        save(directory/'reads/review-case.json',dict(input=dict(case_id=value['case_id'],operation='review_case',args={}),
             result=public,result_sha256=digest(public)))
        return public
    if operation=='page':
        if value.get('delivery')!='target_pages_v1' or set(args)!={'page'}:raise ValueError('本复查不支持该分页操作')
        result=review_page(value,args['page'])
        staged_path=directory/'review-staged.json'
        staged=json.loads(staged_path.read_text()) if staged_path.exists() else []
        seen={(row['target_type'],row['target_id']) for row in staged}
        required={(row['target_type'],row['target_id']) for row in value['review_targets'][:args['page']*value['page_size']]}
        if not required<=seen:raise ValueError('前页目标尚未保存完，不能跨页')
        save(directory/'reads'/('review-page-'+str(args['page'])+'.json'),
             dict(input=dict(case_id=value['case_id'],operation='review_page',args=args),
                  result=result,result_sha256=digest(result)))
        return result
    if operation in {'context','related'}:
        evidence=Evidence(directory)
        try:
            if value.get('context_policy')=='cited_source_windows_v1':
                if operation!='context':raise ValueError('周期复查仅围绕所引来源补读，重新取证须另行记录待核')
                from .analysis import fields,text
                fields(args,('source_id','reason'));text(args['reason'],200)
                if args['source_id'] not in value['sources']:raise ValueError('补读来源不在本次复查材料中')
                previous=list((directory/'reads').glob('*review-context-*.json'))
                destination=directory/'reads'/('review-context-'+digest(args)+'.json')
                if len(previous)>=6 and not destination.exists():raise ValueError('本次定向补读已达6次；尚未核清的具体判定须保留uncertain，不重新全文取证')
                source=value['sources'][args['source_id']];proof=source['proof']
                if 'quote' not in proof:raise ValueError('元数据观察没有正文前后文')
                start=max(0,proof['start']-600)
                result=evidence.read(proof['event_id'],start,min(6000,proof['end']-start+600))
            elif operation=='related':
                return evidence.dispatch('related',args,'review-related-'+digest(args)+'.json')
            else:
                # 事实阶段允许按冻结范围补读；周期阶段使用上面的定向窗口。
                result=evidence.read(**args)
            result['review_sources']={
                'x:'+result['event_id']+':'+span['span_id']:dict(event_id=result['event_id'],span_id=span['span_id'])
                for span in result['spans']}
            save(directory/'reads'/('review-context-'+digest(args)+'.json'),
                 dict(input=dict(case_id=value['case_id'],operation='read',args=args),
                      result=result,result_sha256=digest(result)))
            return result
        finally:evidence.close()
    if operation not in {'submit','stage'}:raise ValueError('未知语义审查操作')
    evidence=Evidence(directory)
    sources=dict(value['sources'])
    exposed_targets=set();exposed_sources=set()
    try:
        proof=json.loads((directory/'reads/review-case.json').read_text())
        if not evidence._exposed(proof['result_sha256']):raise ValueError('审查材料尚未进入模型输入')
        if value.get('delivery')=='target_pages_v1':
            for path in (directory/'reads').glob('*review-page-*.json'):
                if (directory/'review-inheritance.json').exists() and path.name.startswith('inherited-'):continue
                receipt=json.loads(path.read_text())
                expected_page=review_page(value,receipt['input']['args']['page'])
                if receipt['result']!=expected_page or digest(expected_page)!=receipt['result_sha256']:
                    raise ValueError('复查页面与冻结候选不符')
                if not evidence._exposed(receipt['result_sha256']):continue
                exposed_targets.update((row['target_type'],row['target_id']) for row in expected_page['review_targets'])
                exposed_sources.update(expected_page['sources'])
        for path in (directory/'reads').glob('*review-context-*.json'):
            receipt=json.loads(path.read_text())
            if digest(receipt['result'])!=receipt['result_sha256']:raise ValueError('补读材料签名不符')
            if not evidence._exposed(receipt['result_sha256']):continue
            for source_id,ref in receipt['result']['review_sources'].items():
                sources[source_id]=dict(record_id=ref['event_id'],proof=evidence.cite(ref))
                exposed_sources.add(source_id)
    finally:evidence.close()
    if (set(args)-{'findings','limitations'} or not isinstance(args.get('findings',[]),list)
            or operation=='submit' and not isinstance(args.get('limitations'),list)):
        raise ValueError('语义审查提交结构不符')
    staged_path=directory/'review-staged.json'
    if operation=='stage' and (directory/'submitted.json').exists():raise ValueError('审查已完成，修订须另建版本')
    staged=json.loads(staged_path.read_text()) if staged_path.exists() else []
    if operation=='stage' and not 1<=len(args.get('findings',[]))<=5:raise ValueError('单次审查保存须为1至5条')
    merged={(row['target_type'],row['target_id']):row for row in staged}
    incoming=set()
    for row in args.get('findings',[]):
        if not isinstance(row,dict) or 'target_type' not in row or 'target_id' not in row:raise ValueError('审查条目缺少目标')
        key=(row['target_type'],row['target_id'])
        if key in incoming:raise ValueError('同次审查提交目标重复')
        if value.get('delivery')=='target_pages_v1':
            if key not in exposed_targets:raise ValueError('目标页面尚未进入模型输入')
            if any(source not in exposed_sources for source in row.get('source_ids',[])):
                raise ValueError('审查引用来源尚未进入模型输入')
            if key in merged and row!=merged[key]:raise ValueError('已保存意见不可改写；争议须单独保留')
        incoming.add(key)
    merged.update({(row['target_type'],row['target_id']):row for row in args.get('findings',[])})
    findings=list(merged.values())
    candidate=value['candidate']
    expected={(kind,row[key]) for kind,field,key in [('input','input_attributions','event_id'),('task','tasks','id'),
               ('judgment','judgments','id')] for row in candidate[field]}
    expected.update(('item',row['item_code']) for row in candidate.get('items',[]))
    expected.update(('fact',task['id']+'/'+fact['id']) for task in candidate['tasks']
                    for fact in task['process'] if 'evidence_stage' in fact)
    if 'review_targets' in value:expected={(row['target_type'],row['target_id']) for row in value['review_targets']}
    seen=set()
    fact_stages={task['id']+'/'+fact['id']:fact['evidence_stage'] for task in candidate['tasks']
                 for fact in task['process'] if 'evidence_stage' in fact}
    for row in findings:
        if set(row)!={'target_type','target_id','status','reason','issues','source_ids','stage_check','band_check'}:raise ValueError('语义审查条目字段不符')
        key=(row['target_type'],row['target_id'])
        if key not in expected or key in seen:raise ValueError('审查条目重复或超出候选')
        seen.add(key)
        if row['status'] not in {'supported','revise','uncertain'} or not isinstance(row['reason'],str) or not row['reason'].strip():
            raise ValueError('审查结论或理由不符')
        section=next((target['section'] for target in value.get('task_review_fields',[]) if row['target_type']=='task'
                      and target['target_id']==row['target_id']),None)
        format_issue=section=='limitations' and row['status'] in {'revise','uncertain'} and row['issues']==['wording']
        if not isinstance(row['source_ids'],list) or not row['source_ids'] and not format_issue or any(source not in sources for source in row['source_ids']):
            raise ValueError('审查意见缺少本材料的实际来源')
        if not isinstance(row['issues'],list) or any(issue not in {'grounding','attribution','opportunity','criterion','duplicate','outcome','wording'} for issue in row['issues']):
            raise ValueError('审查问题类别不符')
        check=row['stage_check']
        if row['target_type']=='fact':
            from .analysis import FACT_STAGES,fields,text
            fields(check,('stage','reason'))
            if check['stage'] not in FACT_STAGES:raise ValueError('事实阶段复查缺少明确分类')
            text(check['reason'])
            if check['stage']!=fact_stages[row['target_id']] and row['status']=='supported':
                raise ValueError('复查阶段与原候选不一致，须保留revise或uncertain，不能同时判supported')
        elif check is not None:raise ValueError('非事实目标的stage_check须为null')
        band=row['band_check']
        if row['target_type']=='item':
            from .analysis import fields,text
            fields(band,('basis','adjacent','reason'))
            if band['basis'] not in {'supported','revise','uncertain'} or band['adjacent'] not in {'supported','revise','uncertain'}:
                raise ValueError('分项须分别核对本档与相邻档理由')
            text(band['reason'])
            if (band['basis']!='supported' or band['adjacent']!='supported') and row['status']=='supported':
                raise ValueError('档位理由仍需修订或未决，不能同时判分项supported')
        elif band is not None:raise ValueError('非分项目标的band_check须为null')
    if operation=='stage':
        save(staged_path,findings)
        result=dict(saved_targets=len(seen),remaining_targets=len(expected-seen),state='staged_not_submitted')
        if value.get('delivery')=='target_pages_v1':
            result['next_page']=next((i//value['page_size'] for i,row in enumerate(value['review_targets'])
                if (row['target_type'],row['target_id']) not in seen),None)
        return result
    if seen!=expected:raise ValueError('审查尚未逐项覆盖原候选')
    result=dict(version=VERSION,case_id=value['case_id'],candidate_sha256=value['candidate_sha256'],
                findings=findings,limitations=args['limitations'],target_scope=value.get('target_scope','all'),
                context_proofs={key:source['proof'] for key,source in sources.items()
                                if key.startswith('x') and any(key in row['source_ids'] for row in findings)},
                limitation='同一固定模型的一次审查，不是独立人工真值；原候选保留，不自动循环修正。')
    if 'task_review_fields' in value:result['task_review_fields']=value['task_review_fields']
    inheritance=directory/'review-inheritance.json'
    if inheritance.exists():
        note=json.loads(inheritance.read_text())
        result['incremental_review']=dict(inherited_targets=len(note['retained_findings']),
            reassessed_targets=note['invalidated_targets'],lineage_sha256=digest(note),limitation=note['limitation'])
    destination=directory/'submitted.json'
    if destination.exists() and json.loads(destination.read_text())!=result:raise ValueError('已有语义审查，不静默覆盖')
    save(destination,result)
    return dict(state='review_saved',findings=len(seen),revision_requested=sum(r['status']=='revise' for r in findings),
                semantic_truth_independently_verified=False)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--scope',type=Path,required=True)
    args=parser.parse_args();request=json.load(sys.stdin)
    print(json.dumps(dispatch(args.scope,request['operation'],request['args']),ensure_ascii=False))


if __name__=='__main__':main()
