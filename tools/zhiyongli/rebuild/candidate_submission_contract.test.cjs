/** 新工具只改变表达，旧合同和正式工具保持。 */
const assert=require('node:assert/strict'),fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const submissions=require('./candidate_submission_contract.cjs'),candidate=require('./candidate_contract.cjs');
const production=require('./quality_agent_contract.cjs');
const directory=fs.mkdtempSync(path.join(os.tmpdir(),'candidate-submission-'));
function version(revision){fs.writeFileSync(path.join(directory,'candidate-policy.json'),JSON.stringify({version:`zhiyongli-evidence-candidate-20261210.${revision}`}));}
function rawQuotes(value){
 if(!value||typeof value!=='object')return 0;
 return (value.properties?.event_id&&value.properties.quote?1:0)+Object.values(value).reduce((n,v)=>n+rawQuotes(v),0);
}
try{
 version(116);
 const contexts=candidate.toolsFor(directory).find(tool=>tool.name==='read_request_contexts');
 assert.equal(contexts.parameters.event_ids.maxItems,40);
 assert(!production.tools.some(tool=>tool.name==='read_request_contexts'));
 assert(!require('./candidate_review_contract.cjs').tools.some(tool=>tool.name==='read_request_contexts'));
 version(115);assert(!candidate.toolsFor(directory).some(tool=>tool.name==='read_request_contexts'));
 version(108);const old=candidate.toolsFor(directory);const before=JSON.stringify(old),formal=JSON.stringify(production.tools);
 assert(rawQuotes(old)>0);
 assert(old.find(t=>t.name==='save_task_process').parameters.task.properties.process.items.properties.person_stage);
 version(109);const tools=candidate.toolsFor(directory),task=tools.find(t=>t.name==='save_task_process');
 const fields=task.parameters.task.properties.process.items.properties;
 assert(!fields.person_stage&&!fields.subject);assert(fields.evidence_stage.enum.includes('agent_execution'));
 assert(fields.evidence_stage.enum.includes('background'));assert(fields.evidence_stage.enum.includes('feedback_response'));
 assert.equal(fields.evidence_stage.required,true);assert.equal(rawQuotes(tools),0);
 const revision=tools.find(t=>t.name==='revise_unscored_fact').parameters.replacement.properties;
 assert(revision.evidence_stage&&!revision.person_stage);
 assert.equal(fields.refs.maxItems,2);assert.equal(JSON.stringify(production.tools),formal);
 assert.equal(JSON.stringify(old),before);version(108);assert.deepEqual(candidate.toolsFor(directory),old);
 version(109);
 const claim=require('./candidate_task_claims_schema.cjs').tools.find(t=>t.name==='save_task_claim');
 const revised=submissions.tools(directory,[claim])[0];assert.equal(rawQuotes(revised.parameters),0);
 assert.deepEqual(revised.parameters.claim.oneOf[0].properties.parts.items.oneOf[1].properties.relation.enum,['direct']);
 assert(revised.parameters.claim.oneOf[0].properties.parts.items.oneOf[1].properties.source_refs.minItems);
 const prompt=submissions.prompt(directory,'background事实保留、person_stage=null\n已选任务覆盖全部24判据，不能按子项提前排除。\n可直接选择已保存任务中与本项相关的代表性任务，每项通常选择2至3个完整代表任务，最多4个任务；');
 assert(!prompt.includes('person_stage=null'));assert(prompt.includes('evidence_stage=background'));
 assert(prompt.includes('excellence.quote'));assert(prompt.includes('阶段不能改变归属'));
 assert(!prompt.includes('已选任务覆盖全部24判据'));assert(!prompt.includes('每项通常选择2至3'));
 assert(prompt.includes('counter_checks.task_ids'));assert(prompt.includes('{fact_id,ref_index}'));
 const grading=require('./candidate_grading_contract.cjs');
 version(111);assert.deepEqual(grading.pendingCodes(directory,grading.codes),['P1']);
 assert.equal(candidate.toolsFor(directory).find(t=>t.name==='freeze_evidence_selection').parameters.execution_checks.required,true);
 version(112);assert.deepEqual(grading.pendingCodes(directory,grading.codes),['P1','P2','M1','M2','J1','J2']);
 assert.deepEqual(grading.pendingCodes(directory,['E1','E2']),['E1','E2']);
 assert.equal(candidate.toolsFor(directory).find(t=>t.name==='freeze_evidence_selection').parameters.execution_checks.required,false);
 assert.equal(JSON.stringify(production.tools),formal);
 console.log('109显式阶段、片段引用及旧工具隔离通过');
}finally{fs.rmSync(directory,{recursive:true,force:true});}
