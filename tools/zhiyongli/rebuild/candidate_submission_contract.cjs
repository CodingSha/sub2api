/** 109只简化模型提交表达，来源资格、判断和后端旧合同保持。 */
const fs=require('node:fs'),path=require('node:path');
const stages=['current_instruction','provided_material','explicit_choice','test_design','feedback_response',
 'result_decision','future_requirement','unresolved','agent_execution','background'];
function enabled(directory){
 const file=path.join(directory,'candidate-policy.json');
 if(!fs.existsSync(file))return false;
 const version=JSON.parse(fs.readFileSync(file)).version||'';
 if(!version.startsWith('zhiyongli-evidence-candidate-'))return false;
 const [date,revision]=version.replace('zhiyongli-evidence-candidate-','').split('.');
 return date>'20261210'||date==='20261210'&&Number(revision)>=109;
}
function sourceLinksEnabled(directory){
 const file=path.join(directory,'candidate-policy.json');
 if(!fs.existsSync(file))return false;
 const [date,revision]=(JSON.parse(fs.readFileSync(file)).version||'').replace('zhiyongli-evidence-candidate-','').split('.');
 return date>'20261210'||date==='20261210'&&Number(revision)>=110;
}
function derivedClaimsEnabled(directory){
 const file=path.join(directory,'candidate-policy.json');
 if(!fs.existsSync(file))return false;
 const [date,revision]=(JSON.parse(fs.readFileSync(file)).version||'').replace('zhiyongli-evidence-candidate-','').split('.');
 return date>'20261210'||date==='20261210'&&Number(revision)>=111;
}
function nestedScopeEnabled(directory){
 const file=path.join(directory,'candidate-policy.json');
 if(!fs.existsSync(file))return false;
 const [date,revision]=(JSON.parse(fs.readFileSync(file)).version||'').replace('zhiyongli-evidence-candidate-','').split('.');
 return date>'20261210'||date==='20261210'&&Number(revision)>=112;
}
function instructions(directory,value){
 if(!derivedClaimsEnabled(directory))return value;
 return value.replaceAll('先read_saved_task_facts(',
  '如果必要原文尚未在本会话实际交付，才read_saved_task_facts(');
}
function narrowReferences(value){
 if(!value||typeof value!=='object')return;
 if(Array.isArray(value)){value.forEach(narrowReferences);return;}
 for(const key of ['oneOf','anyOf']){
  const branches=value[key];
  if(Array.isArray(branches)&&branches.length&&branches.every(branch=>branch.properties?.event_id&&
    ['span_id','quote','observation'].some(field=>branch.properties[field]))){
   value[key]=branches.filter(branch=>!branch.properties.quote);
   if(!value[key].length)throw Error('引用声明缺少可用的原文片段或元数据分支');
  }
 }
 Object.values(value).forEach(narrowReferences);
}
function explicitStage(schema){
 const fields=schema.properties;
 if(!fields?.person_stage)throw Error('事实提交缺少原有来源派生合同');
 delete fields.person_stage;
 fields.evidence_stage={type:'string',enum:stages,required:true};
}
function tools(directory,values){
 if(!enabled(directory))return values;
 const v116=JSON.parse(fs.readFileSync(path.join(directory,'candidate-policy.json'),'utf8')).version===
  'zhiyongli-evidence-candidate-20261210.116';
 return values.map(original=>{
  const tool=JSON.parse(JSON.stringify(original));narrowReferences(tool.parameters);
  if(tool.name==='save_task_process')explicitStage(tool.parameters.task.properties.process.items);
  if(tool.name==='revise_unscored_fact')explicitStage(tool.parameters.replacement);
  if(v116&&['save_task_criteria','save_task_criteria_batch'].includes(tool.name))tool.description+=
   ' 原文依据scope_refs/behavior_refs/support_refs按各字段Schema选择已交付原文或{fact_id,ref_index}；'
   +'fact_ids/context_fact_ids只用已保存事实编号字符串。capability_cases内的事实编号字段按Schema使用事实编号字符串或{fact_id,ref_index}，不能填{event_id,span_id}。'
   +'数组字段必须提交真正的JSON数组，不是序列化后的字符串。原文引用不提交quote，不自行拼写片段编号；需要更窄原句时先补读对应窗口。';
  else if(/^(save_|revise_|freeze_|finish_)/.test(tool.name))tool.description+=
   ' 引用对象只复制本次已交付的{event_id,span_id}或适用的原始元数据观察，不在引用对象里提交quote，不自行拼写片段编号；需要更窄原句时先补读对应窗口。';
  if(tool.name==='save_task_process'||tool.name==='revise_unscored_fact')tool.description+=
   ' 每条事实给id、text、refs、evidence_stage；本人行为按真实阶段填写，AI或工具处理填agent_execution，平台辅助与历史背景填background，未知填unresolved。subject由程序按来源派生，不能把AI/工具改成本人。';
  if(sourceLinksEnabled(directory)){
   const savedFile=path.join(directory,'task-agent-staged.json');
   const ids=fs.existsSync(savedFile)?JSON.parse(fs.readFileSync(savedFile)).analysis.tasks.map(task=>task.id):[];
   if(tool.name==='freeze_evidence_selection'){
    const fields=tool.parameters.tasks.items.properties;
    delete fields.stages;
    fields.source_candidate_ids={type:'array',items:{type:'string'},required:true,
     description:'显式声明与本任务目标关联的导航候选编号；read_selection_candidates提供共享本人输入的位置选项，但位置不证明语义等价或全部覆盖。每个候选须被明确关联或说明未取证。可多对多，不按ID相同或前缀猜测。'};
    if(ids.length)fields.task_id.enum=ids;
    tool.description+=' stages由程序按已存事实派生，不再填写。任务编号直接复制已存枚举，source_candidate_ids按真实目标关联填写；每个未关联候选仍在unselected_candidates说明。';
   }
   if(tool.name==='read_selection_candidates')tool.description+=' 本版本返回已存任务的source_candidate_options及精确共享输入位置，须自行核对语义关联；来源候选与已存任务编号不同不代表未取证。';
  }
  if(nestedScopeEnabled(directory)&&tool.name==='freeze_evidence_selection'){
   tool.parameters.execution_checks.required=false;
   tool.description+=' 本版本execution_checks为针对实际疑点的可选检索声明；已存真实工具事实继续沿原引用核验，不要求为每个任务重复查询。未声明查询不表示无执行，也不能据此给执行结果补分。';
  }
  if(derivedClaimsEnabled(directory)&&tool.name==='save_task_claim'){
   for(const branch of tool.parameters.claim.oneOf){
    if(!branch.properties.content_kind.enum.includes('assertion'))continue;
    delete branch.properties.artifact_refs;
    for(const part of branch.properties.parts.items.oneOf){
     part.properties.assertion.description=
      '优先填@artifact:0、@artifact:1或@artifact:2，明确选择本部分artifact_refs中已经实际交付的原文，不重复手抄日志转义；所选整段不超过700字。仍须自己判断目标、来源、属性和支持关系；也可逐字填写实际原句。';
     const quote=part.properties.support_check.properties.source_property_quote;
     const note='优先填@source:0、@source:1或@source:2，明确选择本部分source_refs中的已读原句（最多700字），不重复抄写转义。尚无对应证明资料时仍填null并保留uncertain，选择器不证明属性相同或结论成立。';
     quote.description=note;
     for(const field of quote.oneOf||[])if(field.type==='string')field.description=note;
    }
   }
   tool.description=tool.description.replace('claim填id、label、artifact_refs、limitations、content_kind、classification_reason、parts',
    'assertion组填id、label、limitations、content_kind、classification_reason、parts；组artifact_refs由各部分明确引用的并集派生，不另填扩大窗口。context组仍填写自己的artifact_refs')+
    ' assertion组的总产物范围由parts[].artifact_refs派生，只代表明确声明核对的关键原句，不冒称引用上下文或整份产物均已核查。assertion可用@artifact:0/1/2选择该部分原文，选择器不证明内容正确。';
  }
  if(nestedScopeEnabled(directory)&&tool.name==='save_task_claim'){
   for(const branch of tool.parameters.claim.oneOf){
    for(const part of branch.properties.parts.items.oneOf){
     const fields=part.properties,refs=fields.scope_refs;
     delete fields.scope_status;delete fields.scope_refs;
     fields.scope={required:true,description:'一起声明范围状态与依据；无法确定时明确unresolved，不虚构匹配或来源。',oneOf:[
      {type:'object',required:true,additionalProperties:false,properties:{status:{type:'string',enum:['unresolved'],required:true},refs}},
      {type:'object',required:true,additionalProperties:false,properties:{status:{type:'string',enum:['matched','mismatched'],required:true},refs:{...refs,minItems:1}}}
     ]};
    }
   }
   tool.description+=' 范围只填scope:{status,refs}，不另填scope_status/scope_refs。没有足以确认对象、版本或条件范围的原文时填status=unresolved；确认matched或mismatched时同时给至少一条实际范围依据。';
  }
  return tool;
 });
}
function prompt(directory,value){
 if(!enabled(directory))return value;
 let result=value.replaceAll('background事实保留、person_stage=null','background事实保留、evidence_stage=background')
  .replaceAll('已选任务覆盖全部24判据，不能按子项提前排除。',
   '八子项24种判据均保留，各项只覆盖counter_checks.task_ids声明采用的任务；未采用范围不伪造为不适用或不可观察。')
  .replaceAll('可直接选择已保存任务中与本项相关的代表性任务，每项通常选择2至3个完整代表任务，最多4个任务；',
   '本期各子项取证任务已冻结，只处理counter_checks.task_ids声明范围，不重新按任务数量增删；')+
  '\n当前提交字段：任务process每条为{id,text,refs,evidence_stage}，不再填写person_stage或subject。AI、工具处理用agent_execution，平台辅助/历史背景用background；本人阶段仍按实际行为，未知用unresolved。程序独立核对来源并派生主体，阶段不能改变归属。原文引用对象复制已交付event_id/span_id，已有事实仍可用工具允许的{fact_id,ref_index}选择原引用；元数据仍不能证明正文。引用对象中不填quote，不猜行号。断言assertion和突出改善的excellence.quote仍按声明逐字填写，解释另写explanation；@source选择器只减少重复抄写，不改变来源用途或支持关系。';
 if(sourceLinksEnabled(directory))result=result
  .replaceAll('每个已存任务记录scene、事实支持的stages、selected布尔值和选择或未选原因。',
   '每个已存任务记录scene、selected、reason及source_candidate_ids；stages由程序按已存事实派生，不手填。')
  .replaceAll('冻结前用read_saved_tasks按已存task_ids合并核对全部任务事实原文及工具终态，按next_cursor和batch_sha256续页；本会话已完整交付的内容不重复逐任务读取，必要时留痕更正；',
   '冻结前不强制重读全部已存事实；来源关联、已存阶段及引用资格由程序核对。发现具体疑点时用read_saved_tasks补读并留痕更正；新评分或复核会话仍须实际读取用于判断的原文，不继承历史交付；')+
  '\n来源候选与已存任务是不同身份：read_selection_candidates给出source_candidate_options，只表示共享已核本人输入的位置。根据真实目标，在tasks[].source_candidate_ids显式关联一个或多个候选，支持多对多；未关联候选仍逐一说明未选原因。不能按编号或共享输入自动认定语义等价、全部目标覆盖或代表性正确。程序保存精确关联，独立复核继续核查任务目标和取证范围。';
 if(derivedClaimsEnabled(directory))result=result
  .replaceAll('parts须完整覆盖本组artifact_refs','组范围由parts的明确引用派生，不另把周围上下文要求为已核断言')
  .replaceAll('断言assertion和突出改善的excellence.quote仍按声明逐字填写','突出改善的excellence.quote仍须逐字填写；断言assertion按本版本的选择器或原句声明填写')+
  '\n关键产出核查：assertion组不再重复填写顶层artifact_refs，由程序从你明确提交的各部分artifact_refs去重派生。只核所指关键原句，不把周围上下文冒称已核；必要目标与反证仍须覆盖。part.assertion可填@artifact:0/1/2选择本部分对应引用的完整原句（最多700字，过长先补读较窄窗口），也可逐字填写原句。该选择器只定位待核内容，不能代替来源与范围判断。context组仍须明确填写顶层artifact_refs且parts为空，不能支持任何目标。\n同一任务的评分、关键产出核查及继续评分可在当前会话推进，成功回执next_step和实际工具枚举是更新后的阶段说明；不要将本段初始阶段说明当作整段会话的永久限制。已在当前会话交付的原文不重复读取；只有新任务、新会话或实际缺失的必要窗口才补读。独立复核仍使用新会话。';
 if(nestedScopeEnabled(directory))result=result
  .replaceAll('同一任务同一维度','同一任务当前P/M/J或E阶段')
  .replaceAll('不跨维度、任务或重复已存项','不跨任务、不混合P/M/J与E阶段或重复已存项')
  .replaceAll('不跨维度或重复提交','不混合P/M/J与E阶段或重复提交')
  .replaceAll('可在同一响应按枚举顺序分别调用保存两项，也可只保存一项','可一次合交当前枚举全部尚未保存的P/M/J子项，也可分批')
  .replaceAll('可按枚举顺序各调用一次save_task_criteria，在同一响应保存相邻两项，也可只保存一项','可用save_task_criteria_batch一次合交本阶段枚举内全部未存子项，也可分批')
  .replaceAll('冻结选材前每个已选任务先search_execution_results检索实际工具回执，相关回执先保存成任务事实，再登记execution_checks：',
  '先核已存任务事实中的实际工具回执及其原文；已有依据不重复查询。只有具体执行疑点需要补核时才search_execution_results并登记execution_checks：')+
  '\n断言范围使用合并对象scope:{status,refs}。无法确认时status=unresolved，可保留空refs；matched/mismatched必须同时提供实际范围依据。程序只展开你明确填写的字段，不替你选择状态、来源或支持关系。\n本版本不强制每个任务另做一次执行检索。execution_checks可省略，已存工具事实仍由原文资格和独立任务复核校验；有实际疑点才补查。未查询不表示无执行，纯文本交付不要求工具，AI自报或调用意图仍不能证明外部执行成功，实际作用仍须依据当前判据核查。\n评分以实际工具枚举为准：同一任务的P/M/J可一次合交全部未存子项，E单独阶段，仍逐项保留三个判据、证据与适用性判断，不删除差异或反证。';
 return instructions(directory,result);
}
module.exports={enabled,sourceLinksEnabled,derivedClaimsEnabled,nestedScopeEnabled,tools,prompt,instructions};
