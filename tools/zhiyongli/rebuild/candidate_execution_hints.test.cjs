/** 只核进度提示和实际工具枚举一致，不调用模型，不改动检查点。 */
const assert=require('node:assert/strict'),fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const hints=require('./candidate_execution_hints.cjs');
const grading=require('./candidate_grading_contract.cjs');
const directory=fs.mkdtempSync(path.join(os.tmpdir(),'v116-execution-hints-'));
const save=(name,value)=>fs.writeFileSync(path.join(directory,name),JSON.stringify(value));
try{
 save('candidate-policy.json',{version:'zhiyongli-evidence-candidate-20261210.116'});
 save('task-agent-staged.json',{analysis:{tasks:[]},items:[]});
 save('task-reading-progress.json',['r1','r2','r3']);
 save('source-dispositions.json',{g1:{},g2:{}});
 save('run-state.json',{requests:17,resume_requests:14});
 const before=fs.readdirSync(directory).map(n=>[n,fs.readFileSync(path.join(directory,n),'utf8')]);
 const text=hints.afterRead(directory,'read_task_context');
 assert(text.includes('已存任务0个'));assert(text.includes('未保存阅读锚点3个'));
 assert(text.includes('累计已发送31/100次'));assert(text.includes('已存导航处置2组'));
 assert(text.includes('未读不能冒称缺证'));assert.equal(hints.afterRead(directory,'save_task_process'),'');
 assert.equal(hints.forPrompt(directory,grading,null),text);
 const tool={name:'read_task_context',description:'读取真实原文',parameters:{event_id:{type:'string'}}};
 const decorated=hints.decorate(tool,directory);
 assert(decorated.description.includes(text));assert.equal(tool.description,'读取真实原文');
 assert.equal(decorated.parameters,tool.parameters);
 assert.deepEqual(fs.readdirSync(directory).map(n=>[n,fs.readFileSync(path.join(directory,n),'utf8')]),before);
 save('candidate-selection.json',{tasks:[{task_id:'t1',selected:true}],
  counter_checks:['P1','M1','M2','J1','P2'].map(item_code=>({item_code,task_ids:['t1']}))});
 const next=grading.pending(directory),codes=grading.pendingCodes(directory,next.codes);
 const prompt=hints.forPrompt(directory,grading,null);
 assert(prompt.includes('item_code仅'+JSON.stringify(codes)));assert(prompt.includes('最多'+codes.length+'项'));
 assert(!codes.includes('E1'));assert(!codes.includes('E2'));
 assert.equal(hints.afterRead(directory,'read_record'),'');
 assert.equal(hints.decorate(tool,directory),tool);
 assert.equal(hints.forPrompt(directory,grading,'t1'),'');
 save('candidate-policy.json',{version:'zhiyongli-evidence-candidate-20261210.115'});
 assert.equal(hints.afterRead(directory,'read_task_context'),'');assert.equal(hints.forPrompt(directory,grading,null),'');
}finally{fs.rmSync(directory,{recursive:true,force:true});}
console.log('v116进度与实际提交批次提示检查通过');
