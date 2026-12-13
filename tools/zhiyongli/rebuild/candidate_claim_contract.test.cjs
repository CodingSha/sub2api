/** 断言研究不接受评分字段，继承用量，不触发正常生产分派。 */
const assert=require('node:assert/strict');
const fs=require('node:fs');
const os=require('node:os');
const path=require('node:path');
const {createHash}=require('node:crypto');
const c=require('./candidate_claim_contract.cjs');
const {resolveBudget}=require('./probe_budget.cjs');
assert.equal(c.phase,'candidate_claim_support');
assert.equal(c.maxOutputTokens,32768);
const row=c.tools.find(t=>t.name==='save_claim_support').parameters;
assert(!row.level&&!row.score&&!row.decision);
assert.deepEqual(row.support_relation.enum,['direct','bounded_inference','contradiction','unresolved']);
assert(!require('./quality_agent_contract.cjs').tools.some(t=>t.name==='save_claim_support'));
const root=fs.mkdtempSync(path.join(os.tmpdir(),'claim-contract-'));
try{
 const parent=path.join(root,'old');const current=path.join(root,'claim');fs.mkdirSync(parent);fs.mkdirSync(current);
 const state=JSON.stringify({requests:16,resume_requests:52,cumulative_requests:68,request_limit:100});
 fs.writeFileSync(path.join(parent,'run-state.json'),state);
 fs.writeFileSync(path.join(current,'manifest.json'),JSON.stringify({case_id:'fixture'}));
 fs.writeFileSync(path.join(current,'execution-budget.json'),JSON.stringify({case_id:'fixture',phase:'candidate_claim_support',max_requests:100}));
 fs.writeFileSync(path.join(current,'resume-parent.json'),JSON.stringify({directory:parent,cumulative_requests:68,files:{'run-state.json':createHash('sha256').update(state).digest('hex')}}));
 assert.equal(resolveBudget(c,current).resume_requests,68);
 fs.writeFileSync(path.join(current,'program-only.json'),'{}');assert.throws(()=>c.prepare(current),/程序夹具/);
}finally{fs.rmSync(root,{recursive:true,force:true});}
process.stdout.write('原文断言工具的字段、隔离和累计预算合同通过\n');
