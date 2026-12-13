"""候选语义合同：先核行为与当前必要条件，再由程序映射等级。"""
import json

from .analysis import fields, text


VERSION = 'zhiyongli-decision-policy-20261210.12'

# 细化现有判据的行为前提，不修改正式规则、权重或数值刻度。
GATES = {
    'P11': (['instruction'], '实际目标或可定位前文；指令短不等于质量低。'),
    'P12': (['instruction', 'process_boundary'], '当前任务确有需要的范围与约束；不要求无关限制。'),
    'P13': (['instruction', 'process_boundary'], '当前阶段可检查的结果要求；草稿不要求正式交付全部要素。'),
    'P21': (['information_provision', 'valid_delegation'], '与疑点相称的信息或合理求源委托，不要求本人先提供答案。'),
    'P22': (['material_readiness'], '已提供的材料或有效信息（含文字背景）可评；不强求文档。仅路径不证明内容可用，无相关需要才不适用。'),
    'P23': (['information_organization'], '已给信息的事实、假设和待确认条件是否清楚；不强求额外文档结构。'),
    'M11': (['method_choice', 'valid_delegation'], '实际方法选择或合理方法委托；不把AI选型冒称本人设计。'),
    'M12': (['responsibility_arrangement', 'valid_delegation'], '当前职责和交付是否可定位；单人向AI委托不强求多人分工。'),
    'M13': (['implementation_conditions', 'valid_delegation'], '当前阶段必要实施条件；未记录后续不证明当前条件处理差。'),
    'M21': (['dependency_arrangement'], '已安排的具体前提、独立输入依赖或阶段先后；明确选用模板作为后续输入可成立。仅指定待改对象、保持原格式不自动算阶段衔接，无此需要可不适用。'),
    'M22': (['feedback_adjustment'], '根据已见结果或执行反馈作出的本人推进干预；纠正约束、改变方向或委托调整均可，不要求本人实现细节。仅提出情绪或疑问不自动证明已选择调整；AI自主改错不追认为本人干预。'),
    'M23': (['process_boundary'], '本人已给的当前边界或阶段收口；先给纲要、一页等可成立，不要求详细停止协议。'),
    'J11': (['reasoned_judgment'], '本人实际主张、立场和理由；说明因为某事实所以某选择可成立，单纯指派任务不成立。'),
    'J12': (['reasoned_judgment'], '本人已作解释或取舍中的事实、假设和范围；只有要求AI给判断不成立。'),
    'J13': (['result_disposition'], '已有具体结果及本人采用、修正或拒绝；预先要求产物不算结果处置。'),
    'J21': (['verification_design', 'verification_action'], '针对可定位主张或具体疑点的核验；要求信息真实、准确本身只是输出质量要求。'),
    'J22': (['verification_design', 'verification_action'], '本人针对具体疑点已提出或实施的检查是否具有判别力；AI自主选方法不算本人设计。'),
    'J23': (['verification_design', 'verification_action'], '按已见阶段评价核验要求或结论；要求阶段不强求已执行或已有结论。'),
    'E11': (['capability_application'], '本人有效触发及当前可见能力产物；模型真实回答可作产物，外部执行不能只靠AI自报。'),
    'E12': (['capability_application'], '已经实际应用的能力与当前任务相称；不按是否主动点名工具加分。'),
    'E13': (['capability_application'], '能力在当前阶段对本任务关键要求的实际作用；给出答复证明文本产物存在，不单独证明其中依赖外部事实的关键断言成立。按当前必要内容及来源适用范围核对，不强求后续验收。'),
    'E21': (['workflow_execution'], '至少两步有实际承接；单轮问答确无多步需要可不适用，缺执行不等于不适用。'),
    'E22': (['workflow_execution'], '实际链路的承接与当前任务相称；AI临时编排可以评，不冒称个人预设。'),
    'E23': (['workflow_execution'], '评价实际链路中具体控制需要及其落实；涉及版本、对象或范围时核对依据与正文结论实际绑定，一般版本提醒或免责声明本身不证明已完成核对，简单提问也不能单独排除已发生链路。'),
}

# 只判断当前已见阶段的实际评价机会，不把未来“本可发生”当作当前要求。
OPPORTUNITIES = {
    'P11': '实际业务目标或求助已提出；自动控制、问候和平台模板不自动是业务目标。',
    'P12': '本人实际设置范围、保留或约束，或当前任务确有相应边界要求。仅明确查询对象属于P11；没有无关限制本身不构成一项正向范围控制。简单开放问询确无额外边界需要时不适用。',
    'P13': '当前明确请求某种结果或可定位的接受条件，按当前阶段评价，不制造后续正式交付要求。',
    'P21': '本人已提供背景/材料事实、选用来源，或对求源作出可核约定。查询对象名称及想知道的疑点是目标，不是额外提供的背景事实；不能仅凭型号、对象或问题明确就按information_provision给分。合理求源委托可评，但须指出本人对所需信息或来源作出的实际安排；AI自行检索不追认为本人选源，也不要求本人预先提供答案。',
    'P22': '先核当前任务是否依赖可定位的所需内容，再核本人已提供、选用或准备的材料/有效背景信息是否可观察。任务专属、版本或当前资料可能形成材料需要；一般概念常识可无需现成材料输入，不能把所有问答一律算成材料任务。仅查询对象且确无材料需要时不适用；用途或需要未核清则unknown。谁检索不改变已确认的任务需要：AI检索或本人未上传不能据此判无需要，AI取得内容也不追认为本人已准备材料。确有材料需要但未见本人材料行为时保留不可观察，不补分、不归责。仅路径仍不证明内容可用。',
    'P23': '存在本人提供的背景、事实、假设或待确认条件可组织，或当前任务确需其组织。仅提问语句清楚属于目标表达，不据此再补一项背景信息组织质量。',
    'M11': '实际方法安排、采纳或合理方法委托；向AI提出明确业务任务也可构成委托。',
    'M12': '实际人机职责、交付对象或交接安排；简单直接委托可自然明确，不要求额外多人分工。',
    'M13': '存在当前方法真正需要处理的前提、可行条件或实施边界。没有这类条件需要时不适用；未记录必要条件处理时保持未知。',
    'M21': '存在明确独立输入依赖、前后阶段或交接的安排/需要。待改对象和保持原格式本身不能重复算成阶段衔接。',
    'M22': '已见输出、执行反馈或阶段结果形成需要本人决定如何推进的节点，或本人已经据此作出推进干预。本人向AI提出反馈也可能是干预，不能因其只是反馈提出方就判不适用；仍须核本人实际选择的变化。仅见催促、疑问或AI后续自行改错时，先核上下文是否已有调整方向；需要明确但本人干预未观察到时不可观察，机会无法确认时unknown，确无当前调整需要才不适用。',
    'M23': '本人实际给出当前边界、停止条件或阶段收口，或当前阶段明确需要此类控制。简单任务不额外制造控制要求。',
    'J11': '本人实际给出判断及理由，或当前已到需要本人解释/取舍的阶段。仅向AI求信息、委托起草或机械执行给定值，不能因以后可能采纳答案而制造当前本人判断需要。',
    'J12': '本人已有解释或取舍可核其事实/假设边界，或当前明确需要本人作此取舍。没有对应当前机会时不适用；任务确需本人判断而记录不明时未知。',
    'J13': '本人实际处置已有结果，或当前已有需要本人采用、修正或拒绝的明确节点。预先要求产物、一般问答和未来可能采纳均不自动构成当前处置机会。',
    'J21': '本人对可定位主张或具体疑点提出/实施核验，或当前明确处于需要本人核验的节点。一般询问信息、要求真实/准确/最新，不单独构成核验机会或已发生核验；先核实际目标及上下文，不能仅凭真实性词语认定verification_design。',
    'J22': '针对已定位疑点，有本人核验设计/行动或当前明确核验任务才评价判别力。AI自主选择搜索、交叉比对或纠错方法不冒称本人设计；本人实际委托检查仍须按原文及当前阶段核对。',
    'J23': '已有针对具体疑点的核验要求、检查或本人核验结论才评价依据及状态。仅提出要求时核对该要求是否清楚指向依据、待核状态及适用边界，不因尚无后续检查/结论降档；结论阶段才核对已有结论的依据与范围。',
    'E11': '实际业务能力已被触发且可查执行/产物；有业务要求但实际作用不明时未知，自动标题不代替业务产物。',
    'E12': '已有实际能力应用，才评价使用的相称性；没有点名工具不排除合理使用。',
    'E13': '已有当前阶段可核的能力作用或产物，才评价匹配；发出调用、失败或AI自报不自动证明有效作用。',
    'E21': '先核内部实际执行：存在真实步骤结果被后续使用，即有适用机会，包括一次本人提问后AI自行搜索、依据搜索结果定向补查并形成答复；不能因为最终输出是一份答案或本人只发一轮就排除已发生的链路。没有实际承接且任务当前确无多步需要时才不适用；明确需要而执行未明则未知。',
    'E22': '核对实际重复操作及其承接，不按本人提问轮数判断。一次委托内，针对同一目标的多次定向查询、抓取、处理等必要操作由流程实际承接，也可形成当前机会；须引用各操作、结果及承接依据，不能仅凭工具数量或推测原本需人工重复就认定。只有一个提问不证明无此需要；只有多步承接也不自动证明存在重复操作。实际任务确无重复说明、操作或跟踪需要时才不适用，执行或必要性无法确认时保留未知。',
    'E23': '先核实际链路，再定位当前需要控制的具体环节及其原文依据，例如来源与版本核对、步骤结果检查、权限或阶段边界、错误调整或反馈处理；这些只是例子，不是通用必备清单。每个流程不都需要额外控制，不能只因本人单轮、查询简单或没有检查记录就判有需要或不适用。答案中的信息限制只有确实对应某一具体环节及其后续使用边界时才可支持流程控制，不能仅凭一般免责声明判met。可评分时除criterion核心条件外，须用user_requirement或observed_context条件指出本任务具体控制需要及实际落实依据；不得复制核心条件冒充具体需要。确无相应需要时不适用；必要性未明用unknown，需要明确但处理未观察到则保留不可观察，不补低分。',
}


def policy():
    from .quality_rule import rubric
    facets = rubric()['quality_facets']
    return dict(version=VERSION, gates={code: dict(behavior_kinds=kinds, boundary=boundary, opportunity_trigger=OPPORTUNITIES[code])
                for code, (kinds, boundary) in GATES.items()},
                required_core={code: facets[code]['anchors'][3] for code in GATES}, rules=[
        '先核适用性，再核行为是否发生，最后只评价当前任务真正必要的质量条件。',
        '适用性必须按本判据opportunity_trigger核对当前已见阶段，不用“本可发生”“若以后使用”等反事实制造需要。实际行为已发生或当前明确需要才applicable；当前阶段确无该需要为not_applicable；范围/机会无法确认才unknown。没有观察到行为本身仍不能证明没有需要。',
        'requirements只列当前判据和任务实际需要的条件；不能因模板有栏目就额外要求材料、步骤、审批或比较。',
        '已观察行为的requirements必须恰有一条need_basis=criterion，condition原样使用该判据required_core，核对完整质量条件，不能自行缩为较容易满足的子条件；其余最多两条才可补任务特定条件。',
        '材料路径可定位不等于内容可用。若只有引用而未能观察所需内容，核心条件assessment=unknown；既不能按路径定位给3，也不能把未读取当作已证部分质量给2。文字背景本身可构成已观察内容，不强求文件。',
        'P21区分查询目标与已提供的背景事实/来源安排；P22区分任务的实际材料需要与本人材料行为是否可观察。资料由AI检索不自动形成P21本人选源，也不自动消除P22已确认的材料需要。不要为两轮一致而互换not_applicable和unobservable。',
        'P22独立填写material_need：task_specific_content为当前目标依赖型号、版本、当前数据、文件内容等具体资料；provided_input_content为本人已提供的实质材料或有效背景构成当前输入；两者适用。no_existing_content_needed仅用于普通常识或原创等确无需既有内容的任务；unclear保留机会未知。explanation及refs核任务需要，不能用AI会检索或本人没上传解释无需要。本人材料行为及内容可用性另按behavior_status和requirements核对，不能因任务需要明确就补成本人已经提供或得分。',
        '本人已在初始指令说明事实及因此采取的选择，也可以构成有据解释；J12不要求额外比较方案，不因为没有比较过程就否定已有取舍。仍须本人原文及真实范围依据。',
        'not_applicable须有任务本身确无该需要的正面依据。例如只查一个词义且真实答复已经满足这一目标，可以不需要工作流；只见单轮、缺少产物、可能还未执行则不能证明不需要。无法判断需要时applicability=unknown。不能以制作文件必然多步或普通提问必然单步代替实际任务范围核对。',
        '技术失败不归责低分，也不自动证明充分有效。E须区分相称的尝试与已证的实际作用：若当前关键内容仍未读到、没有可核产物或有效作用，必要条件为unknown；不能仅以选对工具、发出调用或“技术故障不能降档”为由填写met。已有可核的局部产物仍按其真实阶段评价，不强求后续最终交付。',
        'E13可评分时须另列至少一项user_requirement或observed_context条件，说明本任务当前阶段真正需要的关键内容或效果。创作、整理等文本产物可由实际文本证明；依赖外部资料的关键事实、数量或机制还须有相应来源，不能循环引用AI自己的答案证明这些断言已核实。只核对影响当前目标的必要断言，不制造无关核验要求或把AI核验计为本人的J2行为。',
        '外部断言核对须区分来源原句、答复的解释及解释是否超出依据：记录内首个搜索命中或标题不代表后段已读，必要时search_record_text定位；有来源但未实际读到、或已读内容不能证明必要断言时保留unknown，不自动补2/3分。仅逐字未命中不证明外部主张为假；已观察部分达成和实际不足才用observed_partial。',
        '版本/对象/范围控制须同时核对依据适用于谁、正文结论限定于谁，以及差异或未知如何实际影响答案。末尾提醒有版本差异不自动证明正文参数已正确归属；依据只覆盖局部型号、批次或阶段时不能直接泛化为全体。无法确认是否满足当前必要条件时保留unknown，不直接判错或补分。',
        'E2所需的实际承接须有先前步骤的结果、数据或可核状态被后续步骤使用；两个工具调用的顺序、工具数量、列目录再尝试读文件本身不证明有效承接。调用没有回执，或失败后没有可核后续处理，不把调用意图写成有效工作流；需要与执行不明分别保留unknown/unobserved，不能因任务只改一个字段就认定不需要工作流。',
        'E23分开核对实际链路、当前具体控制需要及已观察处理。可评分时必须另有一项user_requirement或observed_context条件，其condition说明本任务具体需要，support_refs指向相应原文；一般答案免责声明不能单独证明流程控制，任务简单也不能单独证明没有需要。不为得分制造控制、失败、审批或反馈环节。',
        '工具结果未被捕获或没有匹配回执，只能写当前来源未捕获、终态不明；不能从工具调用或记录缺失推定返回空、失败或成功。只有实际回执明确为空才可描述为空。该边界同样适用于事实、能力案例、limitations及评审理由，不把采集缺口变成员工不足。',
        '一次本人提问并不等于一次内部执行。已读工具结果中的具体型号、页面或信息被后续搜索、处理或答复实际使用时，须对该内部链路逐判据判断；不能把多步检索统称为已满足目标的单轮问答而跳过E2，也不能把AI实施冒称本人设计流程。',
        'J11/J12评价本人实际解释或取舍。任务仅要求按明确给定值机械执行且确无本人论证或取舍需要时可不适用；任务需要判断但只有委托、未观察到本人判断时为不可观察。不能只凭没有比较记录就判不适用，也不能把任意任务目标选择都当作本人已经完成有据判断。',
        'J2先定位本人要核验的主张或具体疑点，再核本人提出的检查及已见阶段。信息真实性的输出要求不等于核验设计；AI自主查证只按AI执行处理，不填成本人verification_design或verification_action。要求阶段与结论阶段分开评价，不拿未来应有结论制造当前不足。',
        'M22分别定位已见反馈/结果、本人选择的推进变化及当前阶段。本人针对已有结果明确纠正约束、限定交付方向、停止失效路径或委托调整，可评价该次干预，不强求人给出实现细节或等待未来完成；AI的具体实现仍属于AI。只有询问、抱怨或质量核对，尚不能确认其改变了推进要求时，不自动写成已调整，也不因其为反馈提出方而消除已有机会。J2核具体疑点与检查，M22核推进变化；同一句话若两项都采用，分别说明实际支持的行为，不能把一次提问复制成两种未观察的行为。',
        '执行回执中的Command、脚本、文件路径只证明命令内容；Stdout、Stderr及实际终态另核。必须阅读已交付的execution_tail窗口；尾部仍可能只是截断边界，不自动证明完整输出或业务成功。一次失败只约束该次执行，需定向核对后续结果；AI自报交付不替代实际成功回执或可核产物。',
        'met须有原文依据；observed_partial须有已观察到的基本质量及具体部分达成范围，不能用未记录、未读或缺后续冒充不足。',
        'observed_partial的explanation须同时指出已观察到的达成部分、当前必要条件中的实际不足及其原文依据；只有“未说明、未记录、缺后续”而无已观察不足时填unknown，不能补基本档。不能仅因通用栏目为空推断当前阶段存在不足。',
        '必要条件unknown不映射为基本档；保留不可观察，不把资料缺失推成员工低能力。',
        '普通行为的当前必要条件均met对应3；存在已观察的基本质量但仅部分达成当前必要条件对应2，不以基本/良好措辞代替条件核对。',
        '0/1仍须知情、可控、替代和实际影响；4仍须本任务基线及实际突出改善，均另经原有证据合同校验。',
        '不适用须说明为何当前任务没有该需要；尚未执行、没有记录或预算不足不能作为不适用理由。',
        '该合同不要求给定分数分布，不按任务数量加分，不把模型间一致当作独立人工真值。',
    ])


def references(decision):
    return [*decision['scope_refs'], *decision['behavior_refs'],
            *decision.get('material_need',{}).get('refs',[]),
            *(ref for condition in decision['requirements'] for ref in condition['support_refs'])]


def named_text(value, maximum, name):
    """错误定位到模型实际提交的字段，不让通用文字错误掩盖修正位置。"""
    try:text(value, maximum)
    except ValueError:
        raise ValueError(name+'须为1至'+str(maximum)+'字的非空文字；不适用或未观察时也说明实际边界') from None


def validate_requirement(condition, index=0):
    """单独核对一个质量条件，供分步保存与完整判断共用，避免两套字段合同。"""
    fields(condition, ('condition', 'need_basis', 'assessment', 'support_refs', 'explanation'))
    named_text(condition['condition'], 300, 'decision.requirements['+str(index)+'].condition')
    named_text(condition['explanation'], 500, 'decision.requirements['+str(index)+'].explanation')
    if condition['need_basis'] not in {'criterion', 'user_requirement', 'observed_context'}:
        raise ValueError('质量条件需要明确的判据或任务依据')
    if condition['assessment'] not in {'met', 'observed_partial', 'unknown'}:
        raise ValueError('必要条件核对状态未登记')
    if not isinstance(condition['support_refs'], list) or len(condition['support_refs']) > 3:
        raise ValueError('必要条件依据须为最多三条实际原文引用')
    if condition['assessment'] != 'unknown' and not condition['support_refs']:
        raise ValueError('已满足或已观察不足均须有原文，未知不能冒充基本档')


def derive(code, decision):
    fields(decision, ('applicability', 'applicability_reason', 'scope_refs', 'behavior_status',
                     'behavior_kind', 'behavior_description', 'behavior_refs', 'requirements', 'performance', 'gap_level')
           + (('material_need',) if code=='P22' else ()))
    if code not in GATES or decision['applicability'] not in {'applicable', 'not_applicable', 'unknown'}:
        raise ValueError('判据或适用状态未登记')
    named_text(decision['applicability_reason'], 500, 'decision.applicability_reason')
    named_text(decision['behavior_description'], 500, 'decision.behavior_description')
    if code=='P22':
        need=decision['material_need']
        if not isinstance(need,dict):raise ValueError('P22.material_need须为独立任务资料需要对象')
        fields(need,('basis','explanation','refs'))
        expected={'task_specific_content':'applicable','provided_input_content':'applicable',
                  'no_existing_content_needed':'not_applicable','unclear':'unknown'}
        if need['basis'] not in expected:raise ValueError('P22.material_need.basis未登记')
        named_text(need['explanation'],500,'P22.material_need.explanation')
        if not isinstance(need['refs'],list) or not 1<=len(need['refs'])<=3:
            raise ValueError('P22任务资料需要须有1至3条实际问题或上下文依据')
        if decision['applicability']!=expected[need['basis']]:
            raise ValueError('P22适用性须与任务资料需要一致；material_readiness机会不能因由谁检索、本人未上传或行为未观察而消失')
    for name in ('scope_refs', 'behavior_refs'):
        if not isinstance(decision[name], list) or len(decision[name]) > 3:
            raise ValueError('语义依据须为最多三条实际原文引用')
    if not decision['scope_refs']:
        raise ValueError('适用性须有本任务原文依据')
    if decision['behavior_status'] not in {'observed', 'unobserved'}:
        raise ValueError('行为观察状态未登记')
    if decision['performance'] not in {'ordinary', 'attributable_gap', 'exceptional'}:
        raise ValueError('质量类型未登记')
    conditions = decision['requirements']
    if not isinstance(conditions, list) or len(conditions) > 3:
        raise ValueError('每条判据最多列三个当前必要质量条件')
    for index, condition in enumerate(conditions):
        validate_requirement(condition,index)
    if decision['behavior_status'] == 'observed' and decision['applicability'] == 'applicable':
        core = [condition for condition in conditions if condition['need_basis'] == 'criterion']
        if len(core) != 1 or core[0]['condition'] != policy()['required_core'][code]:
            raise ValueError('已观察行为须完整核对唯一required_core，不能缩减判据条件')
    if decision['applicability'] == 'not_applicable':
        if conditions:
            raise ValueError('不适用不能同时声明存在当前必要质量条件')
        result = ('not_applicable', None)
    elif decision['applicability'] == 'unknown' or decision['behavior_status'] == 'unobserved':
        result = ('unobservable', None)
    else:
        if decision['behavior_kind'] not in GATES[code][0]:
            raise ValueError(code + '要求行为类型' + ','.join(GATES[code][0]) + '；没有相应行为须保留unobserved，不能换用一般任务委托')
        if not decision['behavior_refs'] or not conditions:
            raise ValueError('已观察行为和当前必要条件均须有具体依据')
        states = {condition['assessment'] for condition in conditions}
        result = ('unobservable', None) if 'unknown' in states else ('scored', 2 if 'observed_partial' in states else 3)
    if result[0] == 'scored' and code in {'E13', 'E23'} and not any(
            row['need_basis'] in {'user_requirement','observed_context'}
            and row['condition'].strip() != policy()['required_core'][code]
            for row in conditions):
        need = '具体关键要求及实际作用' if code == 'E13' else '具体控制需要'
        raise ValueError(code+'可评分时须另列本任务'+need+'及原文，不能仅重复通用核心条件；没有需要或证据未明时按真实适用性保留')
    if result[0] != 'scored':
        if decision['performance'] != 'ordinary' or decision['gap_level'] is not None:
            raise ValueError('缺证或不适用不能声明不足归责、突出改善或等级')
    elif decision['performance'] == 'attributable_gap':
        if result[1] != 2 or type(decision['gap_level']) is not int or decision['gap_level'] not in (0, 1):
            raise ValueError('归责不足须先有已观察短缺及0/1等级，另核实际影响')
        result = ('scored', decision['gap_level'])
    elif decision['performance'] == 'exceptional':
        if result[1] != 3 or decision['gap_level'] is not None:
            raise ValueError('突出改善须先满足当前必要条件，不能掩盖未知或不足')
        result = ('scored', 4)
    elif decision['gap_level'] is not None:
        raise ValueError('普通质量不填写归责等级')
    return result


def validate_references(evidence, decision, *, allowed=None, person_events=None, material_events=None):
    proofs = []
    for ref in references(decision):
        proof = evidence.cite(ref)
        if not proof.get('quote', '').strip():
            raise ValueError('行为和质量条件须引用已读正文，不能用目录出现或空内容证明')
        if allowed is not None and proof['event_id'] not in allowed:
            raise ValueError('语义依据跨出本任务事实范围')
        proofs.append(proof)
    personal = {'instruction', 'process_boundary', 'method_choice', 'valid_delegation',
                'responsibility_arrangement', 'implementation_conditions', 'dependency_arrangement',
                'feedback_adjustment', 'reasoned_judgment', 'result_disposition',
                'verification_design', 'verification_action'}
    if decision['behavior_status'] == 'observed' and decision['behavior_kind'] in personal:
        for ref in decision['behavior_refs']:
            proof = evidence.cite(ref)
            header = evidence._header(evidence._row(proof['event_id']))
            if (not header['requires_input_attribution'] or header.get('context_only')
                    or person_events is not None and proof['event_id'] not in person_events):
                raise ValueError('本人行为不能以AI、工具、历史背景或未归属材料作主证据')
    if decision.get('material_need') and decision['behavior_status']=='observed':
        for ref in decision['behavior_refs']:
            proof=evidence.cite(ref);header=evidence._header(evidence._row(proof['event_id']))
            if (not header['requires_input_attribution'] or header.get('context_only')
                    or material_events is None or proof['event_id'] not in material_events):
                raise ValueError('P22本人材料行为须有已归属的本人输入或提供材料，AI检索不追认为本人准备')
    return proofs


def selection_scope():
    """选材保留全部行为前提及必要结果；等级推导仍在后续完整合同执行。"""
    value=policy()
    return {key:value[key] for key in ('version','gates','required_core')}


if __name__ == '__main__':
    import sys
    if sys.argv[1:] not in ([],['--selection-scope']):raise ValueError('未登记的判据读取范围')
    print(json.dumps(selection_scope() if sys.argv[1:] else policy(), ensure_ascii=False))
