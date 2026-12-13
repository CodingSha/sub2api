/** 只省去重复引用和原句抄写，不改变产物角色或支持判断。 */
const assert=require('node:assert/strict'),fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const submissions=require('./candidate_submission_contract.cjs'),claims=require('./candidate_task_claims_schema.cjs');
const directory=fs.mkdtempSync(path.join(os.tmpdir(),'candidate-claim-refs-'));
const raw=claims.tools.find(tool=>tool.name==='save_task_claim'),unchanged=JSON.stringify(raw);
function marker(revision){fs.writeFileSync(path.join(directory,'candidate-policy.json'),JSON.stringify({version:`zhiyongli-evidence-candidate-20261210.${revision}`}));}
try{
 marker(110);const old=submissions.tools(directory,[raw])[0];
 assert(old.parameters.claim.oneOf.every(branch=>branch.properties.artifact_refs));
 marker(111);const current=submissions.tools(directory,[raw])[0];
 for(const branch of current.parameters.claim.oneOf){
  const fields=branch.properties;
  if(fields.content_kind.enum.includes('assertion')){
   assert(!fields.artifact_refs);
   assert(fields.parts.items.oneOf.every(part=>part.properties.assertion.description.includes('@artifact:0')));
   assert(fields.parts.items.oneOf.every(part=>part.properties.source_refs));
  }else{assert(fields.artifact_refs);assert.equal(fields.parts.maxItems,0);}
 }
 assert(current.description.includes('并集派生'));assert.equal(JSON.stringify(raw),unchanged);
 const prompt=submissions.prompt(directory,'parts须完整覆盖本组artifact_refs');
 assert(!prompt.includes('parts须完整覆盖本组artifact_refs'));
 assert(!prompt.includes('断言assertion和突出改善的excellence.quote仍按声明逐字填写'));
 assert(prompt.includes('@artifact:0/1/2'));assert(prompt.includes('必要目标与反证仍须覆盖'));
 assert(prompt.includes('成功回执next_step'));assert(prompt.includes('独立复核仍使用新会话'));
 assert(submissions.instructions(directory,'先read_saved_task_facts(task_id="t1",cursor=0)').startsWith('如果必要原文尚未在本会话实际交付'));
 marker(112);const nested=submissions.tools(directory,[raw])[0];
 for(const branch of nested.parameters.claim.oneOf){
  for(const part of branch.properties.parts.items.oneOf){
   const fields=part.properties;
   assert(!fields.scope_status&&!fields.scope_refs);
   const [unknown,known]=fields.scope.oneOf;
   assert.deepEqual(unknown.properties.status.enum,['unresolved']);
   assert.equal(unknown.properties.refs.minItems,undefined);
   assert.deepEqual(known.properties.status.enum,['matched','mismatched']);
   assert.equal(known.properties.refs.minItems,1);
  }
 }
 marker(111);assert.deepEqual(submissions.tools(directory,[raw])[0],current);
 marker(110);assert.deepEqual(submissions.tools(directory,[raw])[0],old);
 assert.equal(submissions.instructions(directory,'先read_saved_task_facts('),'先read_saved_task_facts(');
 console.log('111关键原句引用、派生组范围、context及110隔离声明通过');
}finally{fs.rmSync(directory,{recursive:true,force:true});}
