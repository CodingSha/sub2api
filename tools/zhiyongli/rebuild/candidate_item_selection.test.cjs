/** 子项声明驱动真实工具范围，旧候选继续全任务评分。 */
const assert=require('node:assert/strict'),fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const selection=require('./candidate_item_selection.cjs'),candidate=require('./candidate_contract.cjs');
const codes=['P1','P2','M1','M2','J1','J2','E1','E2'];
const chosen={version:'zhiyongli-evidence-candidate-20261210.108',tasks:[1,2,3,4].map(n=>({task_id:'t'+n,selected:true})),
 counter_checks:codes.map((code,n)=>({item_code:code,task_ids:['t'+(Math.floor(n/2)+1)],reason:'合成范围，不评员工'}))};
for(let n=1;n<=4;n++)assert.deepEqual(selection.forTask(chosen,'t'+n),codes.slice((n-1)*2,n*2));
const directory=fs.mkdtempSync(path.join(os.tmpdir(),'zhiyongli-item-selection-'));
const put=(name,value)=>fs.writeFileSync(path.join(directory,name),JSON.stringify(value));
try{
 put('candidate-policy.json',{version:chosen.version});
 const before=candidate.toolsFor(directory).find(t=>t.name==='freeze_evidence_selection');
 assert.equal(before.parameters.counter_checks.items.properties.task_ids.required,true);
 put('candidate-selection.json',chosen);const saved={items:[]};put('task-agent-staged.json',saved);
 for(let i=0;i<codes.length;i++){
  const code=codes[i],owner=chosen.counter_checks[i].task_ids[0];
  if(code==='E1'){
   assert(candidate.toolsFor(directory).some(t=>t.name==='finish_task_claims'));
   put('candidate-task-claims.json',{t4:{completion:{saved:true}}});
  }
  const tool=candidate.toolsFor(directory).find(t=>t.name==='save_task_criteria_batch');assert(tool);
  assert.deepEqual(tool.parameters.task_id.enum,[owner]);
  const declared=tool.parameters.items.items.oneOf.flatMap(branch=>branch.properties.item_code.enum);
  assert(declared.includes(code));assert(declared.every(c=>selection.forTask(chosen,owner).includes(c)));
  saved.items.push({item_code:code,quality_score:{observations:[1,2,3].map(n=>({task_id:owner,facet_code:code+n}))}});
  put('task-agent-staged.json',saved);
 }
 assert(candidate.toolsFor(directory).some(t=>t.name==='finish_analysis'));
 chosen.version='zhiyongli-evidence-candidate-20261210.107';put('candidate-policy.json',{version:chosen.version});put('candidate-selection.json',chosen);
 assert.deepEqual(selection.forTask(chosen,'t1'),codes);
 assert.deepEqual(candidate.toolsFor(directory).find(t=>t.name==='save_task_criteria_batch').parameters.task_id.enum,['t1']);
}finally{fs.rmSync(directory,{recursive:true,force:true});}
console.log('按子项声明取证与旧全任务范围检查通过');
