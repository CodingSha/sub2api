/** 冻结声明使用实际任务编号；阶段由程序派生，旧冻结接口保持。 */
const assert=require('node:assert/strict'),fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const candidate=require('./candidate_contract.cjs'),formal=require('./quality_agent_contract.cjs');
const directory=fs.mkdtempSync(path.join(os.tmpdir(),'candidate-source-links-'));
function marker(revision){fs.writeFileSync(path.join(directory,'candidate-policy.json'),JSON.stringify({version:`zhiyongli-evidence-candidate-20261210.${revision}`}));}
try{
 const production=JSON.stringify(formal.tools);
 fs.writeFileSync(path.join(directory,'task-agent-staged.json'),JSON.stringify({analysis:{tasks:[{id:'actual-task-name',process:[]}]}}));
 marker(109);const old=candidate.toolsFor(directory),before=JSON.stringify(old);
 const legacy=old.find(t=>t.name==='freeze_evidence_selection').parameters.tasks.items.properties;
 assert(legacy.stages&&!legacy.source_candidate_ids);
 marker(110);const tools=candidate.toolsFor(directory);
 const fields=tools.find(t=>t.name==='freeze_evidence_selection').parameters.tasks.items.properties;
 assert(!fields.stages);assert.equal(fields.source_candidate_ids.required,true);
 assert.deepEqual(fields.task_id.enum,['actual-task-name']);
 assert.equal(JSON.stringify(formal.tools),production);assert.equal(JSON.stringify(old),before);
 const submissions=require('./candidate_submission_contract.cjs');
 const prompt=submissions.prompt(directory,'每个已存任务记录scene、事实支持的stages、selected布尔值和选择或未选原因。冻结前用read_saved_tasks按已存task_ids合并核对全部任务事实原文及工具终态，按next_cursor和batch_sha256续页；本会话已完整交付的内容不重复逐任务读取，必要时留痕更正；');
 assert(!prompt.includes('合并核对全部任务'));assert(prompt.includes('不强制重读全部已存事实'));
 assert(prompt.includes('新评分或复核会话仍须实际读取'));
 assert(prompt.includes('source_candidate_ids'));assert(prompt.includes('不按编号')||prompt.includes('不能按编号'));
 marker(109);assert.deepEqual(candidate.toolsFor(directory),old);
 console.log('110来源关联声明、阶段派生、新会话阅读及109/生产隔离通过');
}finally{fs.rmSync(directory,{recursive:true,force:true});}
