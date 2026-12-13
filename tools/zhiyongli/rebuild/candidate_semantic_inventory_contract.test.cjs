/** 独立阶段实际注册的参数、累计预算和同研究阶段错误继承。 */
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),os=require('node:os');
const {createHash}=require('node:crypto');
const contract=require('./candidate_semantic_inventory_contract.cjs');
const {loadout}=require('./probe_tool_registry.cjs');
const {resolveBudget}=require('./probe_budget.cjs');
const root=fs.mkdtempSync(path.join(os.tmpdir(),'semantic-inventory-'));
try{
 fs.writeFileSync(path.join(root,'manifest.json'),JSON.stringify({case_id:'fixture'}));
 fs.writeFileSync(path.join(root,'execution-budget.json'),JSON.stringify({case_id:'fixture',phase:contract.phase,max_requests:100}));
 for(const [mode,field] of [['source','entries'],['artifact','units'],['compare','findings']]){
  fs.writeFileSync(path.join(root,'semantic-input.json'),JSON.stringify({mode,artifacts:[{event_id:'a'}],sources:[{event_id:'s',spans:[{span_id:'S0'}]}]}));
  const view=loadout(contract,root);
  assert.equal(view.registered.length,mode==='artifact'?2:1);assert.equal(view.active.length,view.registered.length);
  if(mode==='artifact'){
   assert.equal(view.registered[0].name,'save_units');
   assert.deepEqual(view.registered[0].parameters.units.items.properties.event_id.enum,['a']);
   assert.deepEqual(Object.keys(view.registered[1].parameters),['limitations']);
  }else{
   assert.equal(view.registered[0].name,'finish_analysis');assert(view.registered[0].parameters[field]);
  }
  if(mode==='source'){
   const properties=view.registered[0].parameters.entries.items.properties;
   assert(properties.source_quote.required);
   assert.equal(properties.refs.items.oneOf[0].properties.event_id.const,'s');
  }
  assert.equal(contract.maxRequestsFor(root),100);
 }
 assert.equal(contract.maxOutputTokens,32768);assert.equal(contract.contextWindow,131072);
 assert.equal(contract.maxToolErrors,10);assert.equal(contract.carryToolErrors,true);
 assert.equal(contract.preserveRawToolArguments,true);
 const parent=path.join(root,'parent');fs.mkdirSync(parent);
 function previous(phase,errors){
  const bytes=JSON.stringify({phase,state:'needs_review',requests:87,request_limit:100,tool_errors:errors});
  fs.writeFileSync(path.join(parent,'run-state.json'),bytes);
  fs.writeFileSync(path.join(root,'resume-parent.json'),JSON.stringify({directory:parent,
   files:{'run-state.json':createHash('sha256').update(bytes).digest('hex')},cumulative_requests:87}));
 }
 previous('candidate_assessment',10);
 assert.equal(resolveBudget(contract,root).resume_requests,87);
 assert.equal(resolveBudget(contract,root).request_limit,100);
 previous(contract.phase,4);
 assert.equal(resolveBudget(contract,root).inherited_tool_errors,4);
 previous(contract.phase,10);
 assert.throws(()=>resolveBudget(contract,root),/原阶段工具错误已达止损/);
 fs.writeFileSync(path.join(root,'execution-budget.json'),JSON.stringify({case_id:'fixture',phase:contract.phase,max_requests:101}));
 assert.throws(()=>contract.maxRequestsFor(root),/100次累计上限/);
 console.log('独立阶段Schema及研究预算检查通过');
}finally{fs.rmSync(root,{recursive:true,force:true});}
