/** 只收拢重复参数声明；条件字段的跨项约束仍由原后端逐条核验。 */
const fs=require('node:fs'),path=require('node:path');
const clone=value=>JSON.parse(JSON.stringify(value));
function enabled(directory){
 const version=JSON.parse(fs.readFileSync(path.join(directory,'candidate-policy.json'))).version||'';
 const [date,revision]=version.replace('zhiyongli-evidence-candidate-','').split('.');
 return date>'20261210'||date==='20261210'&&Number(revision)>=114;
}
function pageScoped(directory){
 const [date,revision]=JSON.parse(fs.readFileSync(path.join(directory,'candidate-policy.json'))).version
  .replace('zhiyongli-evidence-candidate-','').split('.');
 return date>'20261210'||date==='20261210'&&Number(revision)>=115;
}
function decision(schema,material){
 const result=clone(schema),p=result.properties;
 p.performance={type:'string',enum:['ordinary','attributable_gap','exceptional'],required:true};
 p.gap_level={oneOf:[{type:'null'},{type:'integer',enum:[0,1]}],required:false,
  description:'仅attributable_gap提交0/1；ordinary及exceptional不填，内部null不用于计分。'};
 if(!material)delete p.material_need;
 else p.material_need.required=false;
 return result;
}
function restrictFacts(schema,ids){
 if(!schema||typeof schema!=='object')return;
 const p=schema.properties;
 if(p){
  if(p.fact_id)p.fact_id.enum=ids;
  for(const [key,value]of Object.entries(p)){
   if((key==='fact_ids'||key==='context_fact_ids'||key.endsWith('_fact_ids'))&&value.type==='array'){
    const items=value.items;
    if(items?.type==='string')items.enum=ids;
    for(const branch of items?.oneOf||[])if(branch.type==='string')branch.enum=ids;
   }
  }
 }
 for(const value of Object.values(schema)){
  if(Array.isArray(value))value.forEach(item=>restrictFacts(item,ids));
  else if(value&&typeof value==='object')restrictFacts(value,ids);
 }
}
function grading(tool,directory,task){
 const result=clone(tool),branches=result.parameters.items.items.oneOf;
 const codes=branches.flatMap(branch=>branch.properties.item_code.enum);
 const p=clone(branches[0].properties);
 const v116=JSON.parse(fs.readFileSync(path.join(directory,'candidate-policy.json'))).version==='zhiyongli-evidence-candidate-20261210.116';
 p.item_code.enum=codes;
 for(const n of [1,2,3]){
  const candidates=branches.map(branch=>branch.properties['criterion_'+n].oneOf[0]);
  const original=candidates.find(row=>row.properties.material_need)||candidates[0];
  p['criterion_'+n]=decision(original,n===2&&codes.includes('P2'));
  if(v116){
   const fields=p['criterion_'+n].properties;
   fields.scope_refs.minItems=1;
   fields.requirements.description='not_applicable时必须为[]，仍须用scope_refs证明当前确无需要；applicable且observed须核唯一完整@core。';
   fields.fact_ids.description='有分判断只用fact_usage_catalogue.scored_primary_items含本子项的事实；其他背景放context_fact_ids，不借AI行为冒充本人。';
  }
 }
 if(!codes.some(code=>code.startsWith('E')))delete p.capability_cases;
 result.parameters.items.items={type:'object',additionalProperties:false,properties:p};
 const saved=JSON.parse(fs.readFileSync(path.join(directory,'task-agent-staged.json')));
 const facts=saved.analysis.tasks.find(row=>row.id===task)?.process;
 if(!facts)throw Error('当前评分任务没有已保存事实');
 restrictFacts(result.parameters,facts.map(fact=>fact.id));
 return result;
}
function findings(schema,ids){
 const result=clone(schema),row=clone(schema.items),observations=ids.every(id=>id.startsWith('observation:'));
 row.properties.target_id.enum=ids;
 row.properties.decision=observations
  ? decision(require('./candidate_decision_contract.cjs').wireDecision,ids.some(id=>id.endsWith(':P22')))
  :{type:'null',required:true};
 result.items=row;result.maxItems=ids.length;
 return result;
}
function claim(tool){
 const result=clone(tool),branches=result.parameters.claim.oneOf;
 const p=clone(branches[0].properties);
 const context=branches.find(branch=>branch.properties.content_kind.enum.includes('context'));
 if(context?.properties.artifact_refs)p.artifact_refs={...clone(context.properties.artifact_refs),required:false};
 p.content_kind.enum=['assertion','context'];
 p.parts.minItems=0;p.parts.maxItems=4;
 p.parts.items=clone(p.parts.items.oneOf[0]);
 p.parts.items.properties.relation.enum=['direct','entailed_inference','contradiction','unresolved'];
 const construction=branches.find(branch=>branch.properties.construction)?.properties.construction;
 if(construction)p.construction={...clone(construction),required:false};
 p.parts.description='assertion须1至4部分，context须为空。direct/entailed_inference/contradiction必须有source_refs及已排除其他解释的依据；缺来源须unresolved，source_property_quote可为null。原后端逐项检查，不能靠省字段把未知改成支持。';
 result.parameters.claim={type:'object',additionalProperties:false,properties:p,required:true};
 return result;
}
function reviewPrompt(directory,focus,boundary){
 let text=boundary+'你是独立复核者，初评档位不提供。先read_next_review_page；每次只处理当前工具枚举中已交付的目标，可只保存一条，也可合交同任务同维度的多条。save_review_findings会直接返回下一待处理页，按更新枚举继续，targets为空才finish_analysis。原判断不覆盖，不以全意见一致为目标。\n'
  +'material_shared保存完整共享字段；先展开*_ref/fact_ref/citation_ref，再读取原文。span_columns是spans数组的列顺序，record_defaults是每条记录的默认元数据，单条显式值优先。这些编码不删除来源类型、角色、时间或未知状态。m编号仅本页有效，不作为输出引用。\n'
  +'目标evidence_cursor非null时先read_review_evidence并按next_cursor读完；多个明确窗口用read_records合读。原文须在当前会话实际交付，继承的阅读不代替本会话阅读。refs使用已读event_id/span_id；decision引用可用reference_selectors的{fact_id,ref_index}，不把记录编号当事实编号。\n'
  +'group核对来源发生及归属，challenge核对未选反馈是否有遗漏或反例；task核对task_inventory中的目标边界、主体、阶段和真实结果，首次制作、反馈修订与再核验不自动拆成不同任务。邻近、同文件名、目录或AI自报均不单独证明业务事实。非observation的decision严格为null。工具回显命令与真实Stdout/Stderr/终态分开；未捕获回执不推断现实成功或失败。\n';
 const currentPage=pageScoped(directory);
 if(currentPage){
  const {gates,required_core,...common}=JSON.parse(require('./candidate_decision_contract.cjs').policyText(directory));
  text+='全部通用判定规则保持：'+JSON.stringify(common)+'\n'
   +'具体判据只在当前observation页交付：behavior_gate是当前行为边界和机会，criterion.anchors[3]就是本判据完整required_core，stage_policy仍按本页原值。@core原样展开这个完整核心条件，不缩成子条件。非observation只核当前事实或来源，不预先评后续判据。\n'
   +'challenge核对已捕获证据是否足以把某项行为归给本人。只有AI转述、原始本人问句未捕获时，不补造该问句；若排除它符合当前可见证据范围，可以supported，并在reason和最终limitations写明具体采集局限。已捕获的本人输入、反例或事实关系仍有实质未决时继续uncertain/contradicted，不借采集局限掩盖遗漏。\n';
 }else if(focus.criterion_codes?.length){
  const policy=JSON.parse(require('./candidate_decision_contract.cjs').policyText(directory));
  policy.gates=Object.fromEntries(focus.criterion_codes.map(code=>[code,policy.gates[code]]));
  policy.required_core=Object.fromEntries(focus.criterion_codes.map(code=>[code,policy.required_core[code]]));
  text+='当前任务本会话可能处理的判据合同摘录（全部通用规则保持，其他判据的锚点不在本次展开）：'+JSON.stringify(policy)+'\n';
 }
 if(focus.criterion_codes?.length){
  text+='observation按当前阶段核适用性、实际行为和至多三个必要条件；criterion条件用@core完整展开。每条独立保存decision、理由和原文，不提交档位。未观察或必要条件不明保留unobserved/unknown，不补基本档；只有已观察的具体不足才observed_partial。确无当前需要才not_applicable，不能因缺记录就判无需要。material_need仅P22填写；gap_level仅attributable_gap填写0/1。\n'
   +'若当前原文无法排除两种合理适用性解释，直接保存uncertain及applicability=unknown，说明未决点；不在一个响应里循环比较所有备选解释。若原文充分支持不可观察或不适用结论，verdict可supported，不因无分数就标uncertain。来源、主体或阶段仍不清楚时uncertain；有明确反例时contradicted。之后由既有分歧处理收口。\n';
 }
 if(focus.target_id?.endsWith(':E13'))text+='E13独立核当前评分相关的关键交付：先read_task_claim_source_overview盘点捕获来源，必要时补读中段。save_task_claim中实质主张用assertion及1至4个parts，非断言上下文用context及parts=[]，均须分类理由。来源原句与产物原句分开；source_property_quote可用@source:0/1/2取本部分来源原句，@artifact:n仅在同一原句也被source_refs覆盖时可用。source_refs缺失时relation必须unresolved，不能填direct。先保存核查，再finish_task_claims按实际问题收口，随后保存E13判断。只处理当前目标必要的内容，不能把外部事实改评为“答案写了这些文字”，也不制造未来部署或验收要求。原反例与必要未知保留，不穷尽无关附带内容，不复制初评支持标签。\n';
 return text+'同任务的事实与普通判据保留本会话；切换任务或进入E13时重建上下文。保存已能判断的当前目标后继续，不预先推演后续维度或整份报告。';
}
function finalTools(directory,tools){
 return enabled(directory)?tools.map(tool=>tool.name==='save_task_claim'?claim(tool):tool):tools;
}
module.exports={enabled,pageScoped,grading,findings,claim,finalTools,reviewPrompt};
