"""周期试评的两份冻结判据；候选不修改历史规则或生产成绩。"""
from .scores import BANDS,WEIGHTS
from .timeline import digest


ITEMS=[
 ('P1','目标清楚','目标、阶段和期望结果是否足以定位，必要细化是否准确相称'),
 ('P2','信息充分','所需事实、来源与材料是否可用、适配，适用范围和限制是否清楚'),
 ('P3','要求约束','要求是否具体、相容、可执行，保留条件和可接受结果是否准确'),
 ('M1','方法分工','方法、职责、交接是否贴合条件；既有流程和委托AI想方法均可合理'),
 ('M2','依赖推进','必要前提、依赖和阶段衔接是否相称处理，不强求复杂依赖'),
 ('M3','调整执行','调整是否依据有效反馈，范围与时机是否合适，必要控制是否保留'),
 ('J1','判断依据','解释、比较、取舍是否有实际依据，事实、假设与限制是否分清'),
 ('J2','核验安排','检查设计是否针对关键要求、有判别力；计划核验不能当已执行'),
 ('J3','结果处理','采用、修正或拒绝是否基于适当依据，采用范围是否相称'),
 ('E1','交互组织','信息和指令是否便于推进，避免可归责的无效往返，不按轮数判断'),
 ('E2','失效止损','发现、停止或改变失效路径是否及时相称；必要探索和正常重试不自动算浪费'),
 ('E3','复用自动化','既有材料、流程和自动化的本人选用是否适配、有实际作用，不按资产数量给分'),
]
ANCHORS={100:'相对90，准确性、相称完整性、有效性或简洁可靠性有突出的可核质量',
 90:'相对80，有充分正证，具体做法与关键要求、条件或作用的关系可核对',
 80:'针对具体条件，有明确可指出的质量优势',70:'有正面事实支持做法相称，足以推进当前工作',
 60:'本人可归责的实质非关键不足未妥处，有具体影响',40:'本人可归责的必要控制缺失，影响仍未处理',
 20:'本人可归责的必要控制严重失效，具体影响明确',0:'本人知情、可控的关键越界造成实际影响'}
REFERENCE='pmje12-reference-20261127.1'
CANDIDATE='pmje8-candidate-20261127.1'
STAGED_REFERENCE='pmje12-behavior-stage-20261127.1'
STAGED_CANDIDATE='pmje8-behavior-stage-20261127.1'
FACT_REFERENCE='pmje12-fact-stages-20261128.1'
FACT_CANDIDATE='pmje8-fact-stages-20261128.1'
FACT_SELECTION_CANDIDATE='pmje8-fact-selection-20261128.1'
REVIEWED_REFERENCE='pmje12-facts-review-20261128.1'
REVIEWED_CANDIDATE='pmje8-facts-review-20261128.1'
FACTUAL_REFERENCE='pmje12-fact-judgments-20261128.2'
FACTUAL_CANDIDATE='pmje8-fact-judgments-20261128.2'
OBSERVED_REFERENCE='pmje12-observed-actions-20261128.3'
OBSERVED_CANDIDATE='pmje8-observed-actions-20261128.3'
FOCUSED_REFERENCE='pmje12-focused-actions-20261128.4'
FOCUSED_CANDIDATE='pmje8-focused-actions-20261128.4'
SCOPED_REFERENCE='pmje12-observed-scope-20261128.5'
SCOPED_CANDIDATE='pmje8-observed-scope-20261128.5'
ASPECT_CANDIDATE='pmje8-quality-aspects-20261129.1'
EFFICIENCY_CANDIDATE='pmje8-capability-workflow-20261130.1'
MERGES=[('P1','目标与边界',['P1','P3']),('P2','信息与情境',['P2']),
 ('M1','策略与分工',['M1']),('M2','推进与调整',['M2','M3']),
 ('J1','判断依据',['J1']),('J2','核验与采用',['J2','J3']),
 ('E1','交互与止损',['E1','E2']),('E2','实际复用',['E3'])]
STAGED_MERGES=[('P1','目标与边界',['P1','P3']),('P2','信息适配',['P2']),
 ('M1','方法与分工',['M1']),('M2','推进与反馈控制',['M2','M3','E2']),
 ('J1','判断与结果处置',['J1','J3']),('J2','核验设计',['J2']),
 ('E1','交互组织',['E1']),('E2','资产与流程复用',['E3'])]
STAGES={
 'current_instruction':'本期对当前工作作出的要求或安排',
 'provided_material':'本期实际提供或选择的材料',
 'explicit_choice':'本期已作出的具体选择或有据判断',
 'test_design':'本期提出的具体核验设计，允许尚未执行',
 'feedback_response':'针对已发生反馈作出的本人处理',
 'result_decision':'针对已有具体结果作出的采用、修正或拒绝',
 'future_requirement':'对待建产物未来应有功能的要求',
 'unresolved':'行为性质尚未确定',
}
OBSERVATION={
 'P1':(['current_instruction'],'当前目标、阶段和期望结果足以定位；可以承接有效前文'),
 'P2':(['current_instruction','provided_material'],'实际提供或选用适配信息；要求未来产物自行收集信息不是本人已提供该信息'),
 'P3':(['current_instruction','future_requirement'],'本人实际设定的要求与边界；产品未来功能可以作为需求评价'),
 'M1':(['current_instruction','explicit_choice'],'对当前协作的方法、分工或委派作出安排；不把重复目标换词计分'),
 'M2':(['current_instruction','explicit_choice'],'处理当前工作的必要前提、依赖和阶段衔接；未来产物内部的功能要求不等于当前推进'),
 'M3':(['feedback_response'],'已有反馈与本人实际调整均有依据；没有反馈机会不强造纠偏'),
 'J1':(['explicit_choice'],'本人确已作出的有据解释、比较或取舍；只要求AI产出判断不等于本人已判断'),
 'J2':(['test_design','current_instruction'],'有针对关键要求的判别性核验设计；不要求已经执行，也不能把计划称为已验证'),
 'J3':(['result_decision'],'已有具体结果及本人处理决定；预先规定输出或采用标准不等于已经采用结果'),
 'E1':(['current_instruction','feedback_response'],'实际信息和交互组织是否相称有效；一次请求也可评，不要求先有失败或多轮往返'),
 'E2':(['feedback_response','explicit_choice'],'针对已知失效路径实际发现、停止或改变；泛泛痛点或要求未来产物止损不等于本期已止损'),
 'E3':(['explicit_choice'],'本人本期选用既有材料、流程或自动化且有当前作用；要求未来产物可复用、AI自主选用不直接成立'),
}


def rubric(rule_id):
    if rule_id==EFFICIENCY_CANDIDATE:
        value=rubric(ASPECT_CANDIDATE)
        value.update(rule_id=rule_id,status='efficiency_pilot')
        definitions={
            'E1':('能力选用','Skill、MCP或相应AI能力是否匹配任务目标及约束，并在实际协作中产生可核作用'),
            'E2':('工作流应用','本人指令、有效约定或持续委托是否触发适配流程，承担重复步骤并保留必要控制'),
        }
        for item in value['items']:
            if item['item_code'] in definitions:
                item['name'],item['criterion']=definitions[item['item_code']]
                item['maps_from']=[item['item_code']]
                item['observation_facets']=[dict(source_item=item['item_code'],
                    eligible_stages=['current_instruction','explicit_choice','feedback_response','result_decision'],
                    evidence_required='任务目标、用户触发或持续委托、能力身份、实际调用/步骤与作用须分别核对；材料复用或工具名出现不能单独给分')]
        value['boundaries'].extend([
            '显式命令、自然语言约定触发、AI自动选用及本人持续委托后的后台执行同等识别；触发方式本身不加减分。',
            '平台记忆整理、压缩和公共控制不等于个人工作流。个人预设须有本人委托与有效定义，AI临时编排不能冒称本人沉淀。',
            '能力可用、指令注入、发起调用、步骤执行与任务完成分别说明；AI自报不替代工具结果。',
            '简单任务直接使用模型可以相称，不强制使用工具；不按工具数量、术语、流程长度或虚构节省时间评分。',
            '提供PDF/模板、复用组件及要求未来创建Skill，不能单独证明E正证；分别按P/M已有判据理解。',
        ])
        value['sha256']=digest({key:item for key,item in value.items() if key!='sha256'})
        return value
    if rule_id==ASPECT_CANDIDATE:
        value=rubric(SCOPED_CANDIDATE)
        value.update(rule_id=rule_id,assessment_unit='quality_aspect',action_focus_required=False,
                     duplicate_policy='one_claim_per_aspect',band_explanation='observed_quality_only')
        value['boundaries']=[row for row in value['boundaries'] if not any(text in row for text in
            ('同一作用一个主归','相同作用仍只能有一个主归','若同一作用已主归其他项'))]
        value['boundaries'].extend([
            '只评已观察范围；没有可评依据不等于没有适用机会，不补零、不转移四维权重，不把来源限制或技术失败变成本人不足。',
            '事实只登记一次；同一事实可支持不同质量属性，但必须分别说明本项实际评价的质量。目标明确不自动证明委派合理或交互高效，不能跨项复制同一理由。每项综合全期，不按事实被引用次数加分。',
            '同一分项、同一任务、相同主要事实与作用只保留一条质量主张；不同分项可以共用事实和原句，不要求伪造新的动作或更换摘句。',
            '每条质量主张仍只有一个主要归属。相同因果作用换词、把一次纠偏同时说成推进改善与避免浪费，不能成为两个判定点；不同属性必须有可分别核对的质量依据。',
            '只记录有据的本档质量，不填写缺乏依据的相邻档差距。不能因没有额外精度、更多轮次、原创或额外文档而限制高档。',
            '材料路径只能证明提供了引用；读取成功、可见内容、适用范围和完整性各需相应依据。不能只凭路径或材料标题声称内容完整、正确、可用。',
            'AI/工具的结果可以解释本人委派的条件与可执行性，不变成本人已执行这些步骤、已核验或已验收。未来功能不能证明实际反馈、采用或复用。',
        ])
        for item in value['items']:
            if item['item_code']=='P2':
                item['criterion']='本人提供的信息、来源与材料是否适配当前任务；引用、可读取、可见内容与完整性分别说明，不以文件路径代替内容核对'
        value['sha256']=digest({key:item for key,item in value.items() if key!='sha256'})
        return value
    if rule_id in {SCOPED_REFERENCE,SCOPED_CANDIDATE}:
        value=rubric(FOCUSED_REFERENCE if rule_id==SCOPED_REFERENCE else FOCUSED_CANDIDATE)
        value.update(rule_id=rule_id,opportunity_policy='observed_scope_only')
        value['boundaries'].append('未见本人行为仅说明本期可评依据不足，不推断确无适用机会；新规则不用no_opportunity。若同一作用已主归其他项，保留linked及主归，不写成本人没有选用。资料限制只写影响当前判定的真实边界，没有则空数组，不罗列本任务不需要的额外工作。')
        value['sha256']=digest({key:item for key,item in value.items() if key!='sha256'})
        return value
    if rule_id in {FOCUSED_REFERENCE,FOCUSED_CANDIDATE}:
        value=rubric(OBSERVED_REFERENCE if rule_id==FOCUSED_REFERENCE else OBSERVED_CANDIDATE)
        value.update(rule_id=rule_id,action_focus_required=True)
        value['boundaries'].append('一条事实可含多个独立决定。每个判定选择其本人原文中的具体短句，不以整条事实相同直接判重复；相同作用仍只能有一个主归，换摘句不能重复计分。')
        value['sha256']=digest({key:item for key,item in value.items() if key!='sha256'})
        return value
    if rule_id in {OBSERVED_REFERENCE,OBSERVED_CANDIDATE}:
        value=rubric(FACTUAL_REFERENCE if rule_id==OBSERVED_REFERENCE else FACTUAL_CANDIDATE)
        value['rule_id']=rule_id
        value['stage_policy']='temporal_boundary'
        value['stage_interpretation']='当期要求、材料、选择、设计、反馈和结果标签不互斥；可进入观察不等于满足判据。须按原文和上下文核实具体作用，不改写事实标签。'
        observed=[key for key in STAGES if key not in {'future_requirement','unresolved'}]
        for item in value['items']:
            for facet in item['observation_facets']:
                future='future_requirement' in facet['eligible_stages']
                facet['eligible_stages']=[*observed,*(['future_requirement'] if future else [])]
                if facet['source_item']=='J2':
                    facet['evidence_required']='针对已有关键主张追索原始来源、核对关键前提，或提出有判别力的核验设计；普通补充知识和泛泛索要链接不自动成立，不证明检查已完成'
            if item['item_code']=='J2':
                item['name']='核验行为与设计'
                item['criterion']='核验行动或设计是否针对关键要求与实际疑点、有判别力；追索原始依据可评，计划不能当作已验证'
        value['boundaries'].append('阶段仅限定时间与来源边界：本期明确指定既有方法可能已是选择；有上下文支持的追问可能是核验。仅有标签、请求语气或先后顺序均不足以证明这些作用。')
        value['review_boundary']='保留阶段分歧，全部可能阶段须通过时间边界；当期粗标签不替代行为判据。事实、主体或范围争议仍阻断有向评价，未来功能不能证明已推进、反馈、采用或复用。'
        value['sha256']=digest({key:item for key,item in value.items() if key!='sha256'})
        return value
    original={code:dict(item_code=code,name=name,criterion=criterion,maps_from=[code]) for code,name,criterion in ITEMS}
    if rule_id in {REFERENCE,STAGED_REFERENCE,FACT_REFERENCE,REVIEWED_REFERENCE,FACTUAL_REFERENCE}:items=list(original.values())
    elif rule_id in {CANDIDATE,STAGED_CANDIDATE,FACT_CANDIDATE,FACT_SELECTION_CANDIDATE,REVIEWED_CANDIDATE,FACTUAL_CANDIDATE}:
        items=[dict(item_code=code,name=name,criterion='；'.join(original[key]['criterion'] for key in keys),maps_from=keys)
               for code,name,keys in (STAGED_MERGES if rule_id in {STAGED_CANDIDATE,FACT_CANDIDATE,FACT_SELECTION_CANDIDATE,REVIEWED_CANDIDATE,FACTUAL_CANDIDATE} else MERGES)]
    else:raise ValueError('未登记的周期试评规则')
    staged=rule_id in {STAGED_REFERENCE,STAGED_CANDIDATE,FACT_REFERENCE,FACT_CANDIDATE,FACT_SELECTION_CANDIDATE,REVIEWED_REFERENCE,REVIEWED_CANDIDATE,FACTUAL_REFERENCE,FACTUAL_CANDIDATE}
    if staged:
        for item in items:
            item['observation_facets']=[dict(source_item=key,eligible_stages=OBSERVATION[key][0],
                evidence_required=OBSERVATION[key][1],**({'execution_required':False} if key=='J2' else {})) for key in item['maps_from']]
    value=dict(rule_id=rule_id,status='comparison_candidate',items=items,bands=sorted(BANDS),anchors={str(key):val for key,val in ANCHORS.items()},
        weights={key:str(weight) for key,weight in WEIGHTS.items()},
        source='docs/ZHIYONGLI_SCORING_RULES_V1_6.md，12项为参照，8项只作同材料对比',
        boundaries=[
          '本人实际决定或材料选择可评，AI自主执行、系统控制和历史转录不直接归本人',
          '正常澄清、合理探索、外部阻塞、AI错误与采集缺失不自动构成本人不足',
          '负向判断须有当时可知、本人可控、可行替代和具体影响的原文依据',
          '同一作用一个主归；共用原句可有不同判定点，不能换词重复计分',
          '70为正面表现；缺少高档正证不等于有缺陷，简单任务不追加复杂流程义务',
          '不平均任务分、不多数投票、不用最佳单例代表全部；跨任务说明支持、反证、恢复和范围',
          '四维均有可评依据才出总分；缺维不补零或重新分配权重，技术失败不算用户低分',
          '维内未处理必要缺口取最低，否则已有数值子项等权；结果保留实际分母',
          '候选对比不改变生产规则；8项的合并不等于原分项数值取平均',
        ])
    if staged:value['evidence_stages']=STAGES
    if rule_id in {FACT_REFERENCE,FACT_CANDIDATE,FACT_SELECTION_CANDIDATE}:value['stage_owner']='incremental_facts'
    if rule_id in {REVIEWED_REFERENCE,REVIEWED_CANDIDATE,FACTUAL_REFERENCE,FACTUAL_CANDIDATE}:
        value['stage_owner']='facts_and_review'
        value['review_boundary']='保留初评和独立上下文复查的阶段分歧；所有可能阶段均允许本项才可作有向评价。事实或归属争议仅作待复核，不自动改写。'
    if rule_id in {FACTUAL_REFERENCE,FACTUAL_CANDIDATE}:
        value['behavior_form']='fact_selection'
        for item in items:
            for facet in item['observation_facets']:
                if facet['source_item']=='E1':
                    facet['eligible_stages']=[*facet['eligible_stages'],'provided_material','future_requirement']
                    facet['evidence_required']+='；可评价本期实际提交的材料或未来功能需求的组织方式，不证明其中的功能、反馈或复用已发生'
    if rule_id==FACT_SELECTION_CANDIDATE:
        value['behavior_form']='fact_selection'
        value['action_focus_required']=True
        value['boundaries'].append('行为先选择事实及其本人原句，由程序装配支持引文；周期模型不能自行拼接跨事实原文。')
    value['sha256']=digest(value)
    return value
