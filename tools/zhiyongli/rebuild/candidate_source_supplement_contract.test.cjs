/** 补充来源只注册来源工具，并沿原99次及4错误收口，不新开预算。 */
const assert=require('node:assert/strict'),fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const {createHash}=require('node:crypto');
const contract=require('./candidate_source_supplement_contract.cjs');
const {loadout}=require('./probe_tool_registry.cjs'),{resolveBudget}=require('./probe_budget.cjs');
const directory=fs.mkdtempSync(path.join(os.tmpdir(),'source-supplement-'));
try{
 fs.writeFileSync(path.join(directory,'semantic-input.json'),JSON.stringify({mode:'source',sources:[{event_id:'s',spans:[{span_id:'S0'}]}],queries:[{id:'c1'},{id:'c2'}]}));
 fs.writeFileSync(path.join(directory,'manifest.json'),JSON.stringify({case_id:'fixture'}));
 fs.writeFileSync(path.join(directory,'execution-budget.json'),JSON.stringify({case_id:'fixture',phase:contract.phase,max_requests:100}));
 const view=loadout(contract,directory);assert.equal(view.registered.length,1);
 const tool=view.registered[0];assert.equal(tool.name,'finish_analysis');assert(tool.parameters.entries.items.properties.source_quote.required);
 assert.deepEqual(tool.parameters.query_outcomes.items.properties.query_id.enum,['c1','c2']);
 assert(!tool.parameters.units);assert(!tool.parameters.findings);
 const parent=path.join(directory,'parent');fs.mkdirSync(parent);
 function used(requests){
  const bytes=JSON.stringify({phase:contract.phase,state:'completed',requests,request_limit:100,tool_errors:4});
  fs.writeFileSync(path.join(parent,'run-state.json'),bytes);
  fs.writeFileSync(path.join(directory,'resume-parent.json'),JSON.stringify({directory:parent,files:{'run-state.json':createHash('sha256').update(bytes).digest('hex')},cumulative_requests:requests}));
 }
 used(99);const budget=resolveBudget(contract,directory);assert.equal(budget.resume_requests,99);assert.equal(budget.request_limit,100);assert.equal(budget.inherited_tool_errors,4);
 used(100);assert.throws(()=>resolveBudget(contract,directory),/累计请求预算已耗尽/);
 console.log('来源追加查询Schema及99次预算继承检查通过');
}finally{fs.rmSync(directory,{recursive:true,force:true});}
