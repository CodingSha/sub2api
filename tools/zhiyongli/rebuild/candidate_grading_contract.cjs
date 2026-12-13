/** 一个稳定入口保存显式三个判据，避免重复schema和工具名轮换。 */
const fs=require('node:fs'),path=require('node:path');
const codes=['P1','P2','M1','M2','J1','J2','E1','E2'];
const names=['save_task_criteria','save_task_criteria_batch'];
function enabled(directory){
 const version=JSON.parse(fs.readFileSync(path.join(directory,'candidate-policy.json'))).version;
 if(!version)return false;
 const [date,revision]=version.replace('zhiyongli-evidence-candidate-','').split('.');
 return date>'20261209'||date==='20261209'&&Number(revision)>=101;
}
function bounded(directory){
 const version=JSON.parse(fs.readFileSync(path.join(directory,'candidate-policy.json'))).version;
 if(!version)return false;
 const [date,revision]=version.replace('zhiyongli-evidence-candidate-','').split('.');
 return date>'20261210'||date==='20261210'&&Number(revision)>=103;
}
function stageBatch(directory){
 const version=JSON.parse(fs.readFileSync(path.join(directory,'candidate-policy.json'))).version||'';
 const [date,revision]=version.replace('zhiyongli-evidence-candidate-','').split('.');
 return date>'20261210'||date==='20261210'&&Number(revision)>=112;
}
function pendingCodes(directory,codes){
 if(stageBatch(directory))return codes.filter(code=>code.startsWith('E')===codes[0].startsWith('E'));
 if(!bounded(directory))return codes.filter(code=>code.startsWith('E')===codes[0].startsWith('E'));
 // P22具有独立材料字段，分开P1/P2避免复制整套判据Schema；其余同维度最多两项。
 return codes.filter(code=>codes[0][0]==='P'?code===codes[0]:code[0]===codes[0][0]);
}
function forItems(parameters,items){
 const result=JSON.parse(JSON.stringify(parameters));
 for(const n of [1,2,3]){
  if(n===2&&items.includes('P2'))continue;
  for(const branch of result['criterion_'+n].oneOf)delete branch.properties.material_need;
 }
 return result;
}
function tools(parameters){
 const original=JSON.parse(JSON.stringify(parameters.observations.items));
 const evidence={...original.properties};delete evidence.facet_code;delete evidence.decision;
 const observation={oneOf:original.properties.decision.oneOf.map(branch=>({type:'object',additionalProperties:false,
  properties:{...evidence,...branch.properties}})),required:true};
 return [{name:'save_task_criteria',
  description:'按item_code保存本任务一个子项的三判据。criterion_1/2/3分别对应末位1/2/3。每个criterion直接填写fact_ids、context_fact_ids、evidence_state、evidence_note、limitations以及applicability、applicability_reason、scope_refs、behavior_status、behavior_kind、behavior_description、behavior_refs、requirements、performance；同层填写，不再嵌套decision，不提交state/level。material_need仅P2的criterion_2（P22）填写，其他判据禁止提交；必要的gap_level、responsibility、excellence仍按当前判据提供。证据充分性独立判断，不能因有行为而省略证据字段。task_id和item_code只在顶层；E1/E2的实际应用案例放顶层capability_cases。当前枚举限定同一任务同一维度，可分别调用保存两项，失败不部分保存、不重复已存项。',
  parameters:forItems({task_id:parameters.task_id||{type:'string',required:true},
   item_code:{type:'string',enum:codes,required:true},
   ...Object.fromEntries([1,2,3].map(n=>['criterion_'+n,observation])),
   capability_cases:{...parameters.capability_cases,required:false}},codes)
 }];
}
function batchTool(single,items=codes){
 const groups=[items.filter(code=>code!=='P2'&&!code.startsWith('E')),items.filter(code=>code==='P2'),items.filter(code=>code.startsWith('E'))].filter(group=>group.length);
 return {name:'save_task_criteria_batch',description:'合交当前单一任务的完整子项，优先一次提交本任务尚未保存的P/M/J；也可分批，不能因省请求省略判断或证据。每项仍独立填写三判据，程序逐项核验，任何一项错误整批不保存。P/M/J与E不得混批；先关键交付核查收口才评E1。task_id只在顶层。material_need仅item_code=P2的criterion_2填写，其余Schema禁止。',
  parameters:{task_id:single.parameters.task_id,items:{type:'array',minItems:1,maxItems:items.length,required:true,
   items:{oneOf:groups.map(group=>{
    const p=forItems(single.parameters,group);delete p.task_id;
    p.item_code={type:'string',enum:group,required:true};
    if(!group[0].startsWith('E'))delete p.capability_cases;
    return {type:'object',additionalProperties:false,properties:p};
   })}}}};
}
function pending(directory){
 const saved=JSON.parse(fs.readFileSync(path.join(directory,'task-agent-staged.json')));
 const chosen=JSON.parse(fs.readFileSync(path.join(directory,'candidate-selection.json')));
 const selected=chosen.tasks.filter(row=>row.selected);
 const actual=new Set(saved.items.flatMap(item=>item.quality_score.observations.map(row=>`${row.task_id}/${row.facet_code}`)));
 for(const task of selected){
  const remaining=require('./candidate_item_selection.cjs').forTask(chosen,task.task_id).filter(code=>[1,2,3].some(n=>!actual.has(`${task.task_id}/${code}${n}`)));
  if(remaining.length)return {task_id:task.task_id,codes:remaining};
 }
 return null;
}
module.exports={codes,names,tools,pending,forItems,batchTool,enabled,bounded,stageBatch,pendingCodes};
