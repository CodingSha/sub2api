"""稳定评分入口展开三个显式判据；不补判断、不猜子项、不改原始提交。"""
from copy import deepcopy
from pathlib import Path

from .analysis import fields
from .quality_rule import ITEM_CODES
from .inventory import file_fingerprint


TOOLS={'save_quality_'+code:code for code in ITEM_CODES}
TOOLS['save_task_quality']=None
TOOLS['save_task_criteria']=None
TOOLS['save_task_criteria_batch']=None
EVIDENCE_FIELDS=('fact_ids','context_fact_ids','evidence_state','evidence_note','limitations')
OPTIONAL_EVIDENCE_FIELDS=('reason','responsibility','excellence')
DECISION_FIELDS=('applicability','applicability_reason','scope_refs','behavior_status','behavior_kind',
                 'behavior_description','behavior_refs','requirements','performance')


def batch(name,args):
    if name not in TOOLS:raise ValueError('固定评分工具未登记')
    if name=='save_task_criteria_batch':
        fields(args,('task_id','items'))
        items=args['items']
        if not isinstance(items,list) or not 1<=len(items)<=6:raise ValueError('同任务合交须为1至6个完整子项')
        codes=[item.get('item_code') if isinstance(item,dict) else None for item in items]
        if (any(not isinstance(code,str) or code not in ITEM_CODES for code in codes) or len(set(codes))!=len(codes)
                or any(code.startswith('E') for code in codes) and any(not code.startswith('E') for code in codes)):
            raise ValueError('同任务合交不得重复子项或混合P/M/J与E阶段')
        result=[]
        for item in items:
            if 'task_id' in item:raise ValueError('合交任务只在顶层声明，不接受子项另绑任务')
            result.extend(batch('save_task_criteria',dict(item,task_id=args['task_id']))['items'])
        return dict(task_id=args['task_id'],items=result)
    if name=='save_task_criteria':
        args=deepcopy(args)
        fields(args,('task_id','item_code','criterion_1','criterion_2','criterion_3')
               +(('capability_cases',) if 'capability_cases' in args else ()))
        for n in (1,2,3):
            value=args['criterion_'+str(n)]
            if not isinstance(value,dict):raise ValueError('判据须明确填写证据与判断')
            fields(value,(*EVIDENCE_FIELDS,*DECISION_FIELDS,
                *(key for key in (*OPTIONAL_EVIDENCE_FIELDS,'gap_level','material_need') if key in value)))
            outer={key:value[key] for key in (*EVIDENCE_FIELDS,*OPTIONAL_EVIDENCE_FIELDS) if key in value}
            outer['decision']={key:child for key,child in value.items() if key not in outer}
            args['criterion_'+str(n)]=outer
        # 新工具名选择唯一扁平合同；不猜形状，不补缺失证据或重写模型判断。
        return batch('save_task_quality',args)
    if name=='save_task_quality':
        args=deepcopy(args)
        code=args.get('item_code')
        if code not in ITEM_CODES:raise ValueError('评分子项未登记')
        args.setdefault('capability_cases',[])
        fields(args,('task_id','item_code','criterion_1','criterion_2','criterion_3','capability_cases'))
        for n in (1,2,3):
            value=args['criterion_'+str(n)]
            if not isinstance(value,dict):raise ValueError('判据须为完整判断对象')
            decision=value.get('decision',{})
            refs=[decision.get(key,[]) for key in ('scope_refs','behavior_refs')]
            refs.append(decision.get('material_need',{}).get('refs',[]))
            refs.extend(row.get('support_refs',[]) for row in decision.get('requirements',[]))
            if any(isinstance(ref,str) for values in refs for ref in values):
                raise ValueError('评分依据须逐条用{fact_id,ref_index}或明确原文引用，不接收整条事实编号字符串')
        if code not in {'E1','E2'} and args['capability_cases']:
            raise ValueError('只有E1/E2可提交能力案例')
        converted=dict(task_id=args['task_id'],**{code+str(n):args['criterion_'+str(n)] for n in (1,2,3)})
        if code in {'E1','E2'}:converted['capability_cases']=args['capability_cases']
        return batch('save_quality_'+code,converted)
    code=TOOLS[name];codes=[code+str(index) for index in (1,2,3)]
    args=deepcopy(args)
    if code in {'E1','E2'}:args.setdefault('capability_cases',[])
    fields(args,('task_id',*codes,'capability_cases') if code in {'E1','E2'} else ('task_id',*codes))
    observations=[]
    for facet in codes:
        value=args[facet]
        if not isinstance(value,dict) or any(key in value for key in ('task_id','facet_code','item_code','state','level')):
            raise ValueError(facet+'须为该判据的原判断，不重复编号、不接收直接档位')
        observations.append(dict(value,facet_code=facet))
    return dict(task_id=args['task_id'],items=[dict(item_code=code,observations=observations,
                                                   capability_cases=args.get('capability_cases',[]))])


def verified_batch(name,args,directory,files):
    """原生核验只使用与原执行快照一致的展开器，不以新版代码追认旧提交。"""
    source=Path(directory)/'implementation/tools/zhiyongli/rebuild/candidate_grading.py'
    sha=file_fingerprint(Path(__file__))['sha256']
    if not source.is_file() or file_fingerprint(source)['sha256']!=sha:
        raise ValueError('固定评分展开实现与原执行快照不一致')
    files[str(source)]=sha
    return batch(name,args)
