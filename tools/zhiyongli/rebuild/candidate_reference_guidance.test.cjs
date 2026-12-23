/** 评分事实选择器与原文引用分开说明，不能靠提示修复放宽实际参数校验。 */
const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const submissions=require('./candidate_submission_contract.cjs');

test('116评分工具区分原文引用、事实编号和能力案例选择器，参数合同不变',()=>{
 const directory=fs.mkdtempSync(path.join(os.tmpdir(),'v116-reference-guidance-'));
 try{
  const version=revision=>fs.writeFileSync(path.join(directory,'candidate-policy.json'),
   JSON.stringify({version:`zhiyongli-evidence-candidate-20261210.${revision}`}));
  const parameters={task_id:{type:'string'},items:{type:'array',items:{type:'object'}}};
  for(const name of ['save_task_criteria','save_task_criteria_batch']){
   const original={name,description:'只保存当前评分子项。',parameters};
   const frozen=JSON.stringify(original);
   version(115);
   const previous=submissions.tools(directory,[original])[0];
   assert(previous.description.includes('引用对象只复制本次已交付的{event_id,span_id}'));
   version(116);
   const current=submissions.tools(directory,[original])[0];
   assert(!current.description.includes('引用对象只复制本次已交付的{event_id,span_id}'));
   assert(current.description.includes('scope_refs/behavior_refs/support_refs'));
   assert(current.description.includes('fact_ids/context_fact_ids只用已保存事实编号字符串'));
   assert(current.description.includes('capability_cases'));
   assert(current.description.includes('{fact_id,ref_index}'));
   assert(current.description.includes('不能填{event_id,span_id}'));
   assert(current.description.includes('不是序列化后的字符串'));
   assert.deepEqual(current.parameters,previous.parameters);
   assert.equal(JSON.stringify(original),frozen);
  }
  const raw={name:'save_source_dispositions',description:'保存导航处置。',parameters:{items:{type:'array'}}};
  version(115);const previous=submissions.tools(directory,[raw]);
  version(116);assert.deepEqual(submissions.tools(directory,[raw]),previous);
 }finally{fs.rmSync(directory,{recursive:true,force:true});}
});
