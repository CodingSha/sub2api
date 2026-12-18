/** 分部分声明，整体支持由程序计算，工具不接受整体支持或分数字段。 */
const s={type:'string',minLength:1,pattern:'\\S',required:true};
const object=properties=>({type:'object',additionalProperties:false,properties,required:true});
const array=items=>({type:'array',items,required:true});
const choice=values=>({...s,enum:values});
const refs={...require('./process_schema.cjs').properties.tasks.items.properties.goal_refs,maxItems:3,required:true};
const requiredRefs={...refs,minItems:1};
const limits={...array({...s,maxLength:400}),maxItems:3};
const identity={...s,maxLength:80,pattern:'^[^/\\s]+$'};
const partRef=object({claim_id:identity,part_id:identity});
const propertyQuote={...s,maxLength:700,description:'从本部分source_refs逐字复制来源真正陈述的属性，保留对象、单位和条件，不能只抄数字/名称；尚未找到对应来源属性填null，不补造。'};
const propertyRelation={...choice(['same_property','entailed_property','different_property','uncertain']),description:'来源直接陈述同一属性用same_property；能明确推导当前属性用entailed_property并在explanation给出依据和推导。类别相同、对象被提及或存在合理可能性均不足以证明蕴含。不同或未明须unresolved，不能用其他规格、集成状态或示例替代。'};
const partFields={id:identity,assertion:{...s,maxLength:700,description:'逐字复制该部分artifact_refs某一段实际产物中需要核查的原句，不先转述或扩大含义；各独立属性分开核对，解释写explanation，所在标题及范围仍须实际补读。'},artifact_refs:requiredRefs,
 kind:choice(['artifact','external','execution']),goal_relation:choice(['necessary','incidental','uncertain']),
 goal_reason:{...s,maxLength:700},goal_refs:{...requiredRefs,description:'复制task.goal_refs或本任务已核person_instruction且非background/unresolved的事实原引用；可用同任务后续本人要求，不能引用AI、工具或未归属输入代替目标。原文仍须在当前上下文已读。'},source_refs:refs,scope_refs:refs,
 support_check:object({source_property_quote:{oneOf:[propertyQuote,{type:'null'}],required:true},property_relation:propertyRelation,
 scenario:{...s,maxLength:500,description:'明确检验另一种解释：来源原句全部成立而结论仍不成立是否可能？反证则检查来源与结论是否仍可能同时成立。标记、数量、实例、对象或范围有多种读法时写出尚未排除的具体解释；不能只重复结论或写“合理推测”。'},refs,
 alternative_status:choice(['excluded','possible','unknown'])}),
 scope_status:choice(['matched','mismatched','unresolved']),explanation:{...s,maxLength:700},
 relation:choice(['direct','entailed_inference','contradiction','unresolved'])};
// 把既有后端不变量同步到模型参数；未知仍可无来源，已支持或反证须明确引用。
const part={required:true,oneOf:[
 object({...partFields,relation:choice(['unresolved'])}),
 object({...partFields,relation:choice(['direct']),source_refs:requiredRefs,
  support_check:object({...partFields.support_check.properties,alternative_status:choice(['excluded']),refs:requiredRefs,
   source_property_quote:propertyQuote,property_relation:{...propertyRelation,enum:['same_property']}})}),
 object({...partFields,relation:choice(['entailed_inference','contradiction']),source_refs:requiredRefs,
  support_check:object({...partFields.support_check.properties,alternative_status:choice(['excluded']),refs:requiredRefs,
   source_property_quote:propertyQuote,property_relation:{...propertyRelation,enum:['same_property','entailed_property']}})})
]};
// 103与后端既有四部分上限对齐；每部分仍独立核对，不改变旧冻结工具。
function scope(tool,directory){
 if(!require('./candidate_grading_contract.cjs').bounded(directory))return tool;
 const result=JSON.parse(JSON.stringify(tool));
 for(const branch of result.parameters.claim.oneOf){
  if(branch.properties.content_kind.enum.includes('assertion'))branch.properties.parts.maxItems=4;
 }
 result.description=result.description.replace('assertion的parts恰好1项','assertion的parts为1至4项，各部分分别给出原句、来源和支持检查')
  .replace('每次核一个与实际目标有关的原句','每组核最多4个与实际目标有关的原句，每部分独立判断');
 if(require('./candidate_contract.cjs').batchedRecordReads(directory))result.description+=' source_property_quote可填@source:0、@source:1或@source:2，显式选择本部分source_refs对应下标的完整原句，避免再次手抄已引用文字；引用原句须不超过700字且已实际交付。仍由你判断是否为同一属性、是否蕴含，不能据选择器自动判支持。';
 if(require('./candidate_compact_contract.cjs').enabled(directory))result.description+=' 也可显式用@artifact:n选择本部分产物原句，但该完整原句仍须逐字被source_refs覆盖；不会借产物自证外部事实，无来源时保持unresolved。';
 return result;
};
function prompt(text,directory){
 if(!require('./candidate_grading_contract.cjs').bounded(directory))return text;
 const result=text.replaceAll('assertion的parts恰好1项','assertion的parts为1至4项，各部分独立核对原句、来源和支持关系')
  .replaceAll('及恰好1项parts','及1至4项parts，各部分独立核对')
  .replace('每次只核一个尚未保存的实际原句，保存这一部分后再处理下一处，不预先规划整份产物',
   '每组可核最多4个尚未保存的关键原句，各部分保留自己的证据与未知，保存本组后处理下一组，不预先规划整份产物');
 return result+(require('./candidate_contract.cjs').batchedRecordReads(directory)?'\n本任务已核本人输入的同请求assistant文字答复可作为待核产物，即使尚未单独保存为过程事实；概览显式列出对应关系。该关联不证明正确、采纳或实际效果，不能以AI答复自证外部事实。source_property_quote可用@source:0/1/2显式选择本部分source_refs对应原句；不重复手抄乱码，仍须判断具体属性及推导是否成立。':'');
};
const group={id:identity,label:{...s,maxLength:700},artifact_refs:requiredRefs,limitations:limits,
 classification_reason:{...s,maxLength:700,description:'说明为何是实质断言或非断言上下文；这是待独立复核的语义判断，不凭工具类型或头部字符串自动排除内容。'}};
const construction=object({receipt_refs:requiredRefs,
 metadata_refs:{...array(object({event_id:s,observation:choice(['occurrence'])})),minItems:2,maxItems:6},
 payload_status:choice(['literal_artifact_content','instructions_or_unknown']),
 execution_status:choice(['confirmed_success','failed_or_unknown']),explanation:{...s,maxLength:700}});
const constructedPart=JSON.parse(JSON.stringify(part));
for(const branch of constructedPart.oneOf)branch.properties.kind=choice(['artifact']);
const claim={required:true,oneOf:[
 object({...group,content_kind:choice(['assertion']),parts:{...array(part),minItems:1,maxItems:1}}),
 object({...group,content_kind:choice(['context']),parts:{...array(part),maxItems:0}}),
 object({...group,content_kind:choice(['assertion']),construction,parts:{...array(constructedPart),minItems:1,maxItems:1}})
]};
module.exports={scope,prompt,tools:[
 {name:'read_task_claim_source_overview',description:'先按冻结任务盘点已捕获来源及明确同请求、同Call ID的工具调用原文首尾。cursor首次0，expected_scope_sha256首次null，续页原样传scope_sha256与next_cursor。概览不是全文读取或语义支持：区分调用、目录列举、实际资料正文、产物生成及交付，按关键疑点用read_record/search_record_text补读；未捕获仍未知，不为凑有分穷尽搜索无关产物。',parameters:{task_id:s,cursor:{type:'integer',minimum:0,required:true},expected_scope_sha256:{oneOf:[s,{type:'null'}],required:true}}},
 {name:'read_task_claim_sources',description:'按原始请求关系及明确提交材料逐页读取完整捕获来源，适合确需全文的核查，不只取摘要引用。cursor首次0，expected_scope_sha256首次null；后续原样使用scope_sha256和next_cursor，next_cursor=null才表示本范围全部交付。是否需要全文由冻结合同和当前判据决定，不把无关全文阅读作为所有判据前置；可先读source_overview再按疑点定向补读。关联不证明同任务或资料适用，对象、版本和条件仍独立核；未捕获资料仍未知。',parameters:{task_id:s,cursor:{type:'integer',minimum:0,required:true},expected_scope_sha256:{oneOf:[s,{type:'null'}],required:true}}},
 {name:'save_task_claim',description:'评分前逐组核对实际输出。claim填id、label、artifact_refs、limitations、content_kind、classification_reason、parts；assertion的parts恰好1项，context为空且不能支持目标。artifact_refs只能引用AI实际答复或真实产物正文，不能引用本人要求、本人确认、工具调用或内部推理；本人说“好了/已安装”仍是本人陈述，不能作为产物或执行成功证明，无独立回执时保留unresolved。通常artifact_refs不使用工具调用；若实际正文只在构造操作的载荷中，显式填写construction：receipt_refs指本任务对应回执，metadata_refs原样复制概览里载荷及回执的metadata_ref，payload_status独立核是否为实际正文，execution_status独立核回执是否确认成功，并说明操作语义和对象。仅配对不证明成功；失败或未知保持unresolved。此方式只核artifact属性，不能以创建回执自证外部事实。每次核一个与实际目标有关的原句，保留实质反证，不穷尽无关全文。part.artifact_refs只定位本组原句，证明资料放source_refs/support_check.refs；external须独立来源，execution须实际回执，来源仍可能不能推出结论时保留unresolved。不提交分数或自动补造判断。',parameters:{task_id:s,claim}},
 {name:'finish_task_claims',description:'按实际问题逐项说明当前需要确认的内容，goal_refs只引用问题本身。required_kind标记该目标需要产物属性artifact、外部事实external、执行结果execution或尚未核清uncertain；part_refs用{claim_id,part_id}对象定位具体结论，直接复制save_task_claim/read_task_claims返回的对象，不手写拼接编号。外部目标不能由“答案写了X”或“来源未说X”的文本元描述承接。未观察到产物时如实保留未知和空part_refs；围绕问题的关键交付要求给出核查与限制，不要求逐字覆盖整份产物；不得遗漏已发现且会改变交付判断的实质反证，不把未核内容称为已支持。空白由程序处理，不新增能力要求；已有可见产物须先核对，取证未完成不算员工缺证。全部断言组保留，收口后不可覆盖。',parameters:{task_id:s,coverage:{...array(object({goal:{...s,maxLength:700},goal_refs:requiredRefs,required_kind:choice(['artifact','external','execution','uncertain']),part_refs:array(partRef),reason:{...s,maxLength:700}})),minItems:1},limitations:limits}},
 {name:'read_task_claims',description:'恢复时按task_id/cursor读取已存断言组及程序汇总，next_cursor续页；completed表示已收口，不重新判断旧组。此接口不授予原文已读资格，必要原文仍通过现有读取工具交付。',parameters:{task_id:s,cursor:{type:'integer',minimum:0,required:true}}}
]};
