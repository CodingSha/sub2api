"""展开明确的事实编号与判据常量，补齐内部展示字段；不生成质量判断。"""
from copy import deepcopy
import json

from .analysis import fields
from . import candidate_decision
from .timeline import digest


def references(values,facts):
    if not isinstance(values,list):raise ValueError('判断依据须为引用列表')
    result=[]
    for value in values:
        if isinstance(value,str):
            if value not in facts:raise ValueError('事实编号不属于当前任务或未保存：'+value)
            result.extend(deepcopy(facts[value]['refs']))
        elif isinstance(value,dict) and 'fact_id' in value:
            fields(value,('fact_id','ref_index'))
            key,index=value['fact_id'],value['ref_index']
            if key not in facts or type(index) is not int or not 0<=index<len(facts[key]['refs']):
                raise ValueError('事实或引用索引不属于当前任务')
            result.append(deepcopy(facts[key]['refs'][index]))
        elif isinstance(value,dict):result.append(deepcopy(value))
        else:raise ValueError('仅接受本任务事实编号或明确原文引用')
    return list({digest(ref):ref for ref in result}.values())


def decision(code,value,facts):
    result=deepcopy(value)
    if code=='P22' and candidate_decision.VERSION in {'zhiyongli-decision-policy-20261208.11','zhiyongli-decision-policy-20261210.12'} and 'material_need' not in result:
        raise ValueError('P22评分必须独立填写material_need任务资料需要；不能用AI检索或本人未上传推断无需要')
    if not isinstance(result,dict):raise ValueError('decision须为完整判断对象')
    if 'gap_level' not in result and result.get('performance') in {'ordinary','exceptional'}:
        result['gap_level']=None
    for key in ('scope_refs','behavior_refs'):
        if key not in result:raise ValueError('decision缺少'+key)
        result[key]=references(result[key],facts)
        if len(result[key])>3:
            raise ValueError(key+'的事实编号展开后超过三条原文引用；用{fact_id,ref_index}选取当前必要引用，不自动截断')
    if 'material_need' in result:
        need=result['material_need']
        if not isinstance(need,dict) or 'refs' not in need:raise ValueError('P22资料需要缺少独立依据')
        need['refs']=references(need['refs'],facts)
    if not isinstance(result.get('requirements'),list):raise ValueError('requirements须为列表')
    for condition in result['requirements']:
        if not isinstance(condition,dict):raise ValueError('质量条件须为对象')
        if condition.get('condition')=='@core':
            if condition.get('need_basis')!='criterion' or code not in candidate_decision.GATES:
                raise ValueError('@core只能引用当前判据的完整required_core')
            condition['condition']=candidate_decision.policy()['required_core'][code]
        if 'support_refs' not in condition:raise ValueError('质量条件缺少support_refs')
        condition['support_refs']=references(condition['support_refs'],facts)
        if len(condition['support_refs'])>3:
            raise ValueError('requirements.support_refs的事实编号展开后超过三条原文引用；用{fact_id,ref_index}选取当前必要引用，不自动截断')
    candidate_decision.derive(code,result)
    return result


def quality(args,saved):
    args=deepcopy(args);args.setdefault('capability_cases',[])
    fields(args,('item_code','observations','capability_cases'))
    if not isinstance(args['observations'],list):raise ValueError('observations须为列表')
    tasks={task['id']:task for task in saved['analysis']['tasks']};expanded=[];errors=[]
    required={'task_id','facet_code','fact_ids','context_fact_ids','decision','evidence_state','evidence_note','limitations'}
    optional={'reason','responsibility','excellence'}
    for index,row in enumerate(args['observations']):
        try:
            if not isinstance(row,dict) or not required<=set(row) or set(row)-required-optional:
                raise ValueError('紧凑判据只接收任务、判据、事实编号、decision及可选说明，不接收state/level')
            if row['task_id'] not in tasks:raise ValueError('判据任务未保存')
            facts={fact['id']:fact for fact in tasks[row['task_id']]['process']}
            full=decision(row['facet_code'],row['decision'],facts)
            core=next((condition for condition in full['requirements'] if condition['need_basis']=='criterion'),None)
            reason=(full['applicability_reason'] if full['applicability']!='applicable' else
                    full['behavior_description'] if full['behavior_status']=='unobserved' else
                    next((condition['explanation'] for condition in full['requirements'] if condition['assessment']=='unknown'),
                         next((condition['explanation'] for condition in full['requirements'] if condition['assessment']=='observed_partial'),
                              core['explanation'] if core else full['behavior_description'])))
            row.update(decision=full)
            row.setdefault('reason',reason)
            row.setdefault('responsibility',None)
            row.setdefault('excellence',None)
            expanded.append(row)
        except (ValueError,KeyError,TypeError) as error:
            errors.append(dict(index=index,facet_code=row.get('facet_code','?') if isinstance(row,dict) else '?',error=str(error)))
    if errors:
        raise ValueError('判据未展开，须修正全部错误：'+json.dumps(errors,ensure_ascii=False))
    return dict(args,observations=expanded)
