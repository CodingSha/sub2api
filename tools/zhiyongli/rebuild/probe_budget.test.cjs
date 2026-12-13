/** 验证原生运行器发送前的累计额度，而非用新目录重置请求数。 */
const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const os=require('node:os');
const path=require('node:path');
const {createHash}=require('node:crypto');
const {pathToFileURL}=require('node:url');
const {resolveBudget,guardOutputBudget,guardElapsedBudget,outputTokens,effectiveToolErrors}=require('./probe_budget.cjs');

test('候选时限只在下一发送前停止，原生产默认保持',t=>{
 const directory=fs.mkdtempSync(path.join(os.tmpdir(),'zhiyongli-time-budget-'));
 t.after(()=>fs.rmSync(directory,{recursive:true,force:true}));
 const state={started_at:1000,execution_timeout_ms:1000,requests:3,resume_requests:52};
 guardElapsedBudget({},state,directory,3000);
 assert(!fs.existsSync(path.join(directory,'time-boundary.json')));
 const contract={deadlinePolicy:'checkpoint_before_request'};
 guardElapsedBudget(contract,state,directory,1999);
 assert.throws(()=>guardElapsedBudget(contract,{...state,pending_request:3},directory,2000),/在途/);
 assert(!fs.existsSync(path.join(directory,'time-boundary.json')));
 assert.throws(()=>guardElapsedBudget(contract,state,directory,2001),{name:'ElapsedBudgetError'});
 const proof=JSON.parse(fs.readFileSync(path.join(directory,'time-boundary.json')));
 assert.equal(proof.request_sent,false);assert.equal(proof.cumulative_requests,55);assert.equal(proof.requests,3);
 assert.equal(state.requests,3);
 assert.throws(()=>resolveBudget({deadlinePolicy:'unknown'},directory),/未登记/);
});

function fixture(t,state){
 const root=fs.mkdtempSync(path.join(os.tmpdir(),'zhiyongli-budget-'));
 t.after(()=>fs.rmSync(root,{recursive:true,force:true}));
 const parent=path.join(root,'parent'),child=path.join(root,'child');fs.mkdirSync(parent);fs.mkdirSync(child);
 const raw=JSON.stringify(state);fs.writeFileSync(path.join(parent,'run-state.json'),raw);
 const note={directory:parent,cumulative_requests:state.cumulative_requests??state.requests,
  files:{'run-state.json':createHash('sha256').update(raw).digest('hex')}};
 fs.writeFileSync(path.join(child,'resume-parent.json'),JSON.stringify(note));
 return {parent,child,note};
}

test('历史短引文合同恢复只增加12次且不丢弃100次旧用量',t=>{
 const budget=JSON.stringify({case_id:'fixture',phase:'task_analysis',max_requests:100});
 const staged=JSON.stringify({items:['P1','P2','M1','M2','J1','J2']});
 const sha=v=>createHash('sha256').update(v).digest('hex');
 const {parent,child,note}=fixture(t,{state:'budget_exhausted',requests:4,resume_requests:96,cumulative_requests:100,request_limit:100,execution_budget_sha256:sha(budget)});
 fs.writeFileSync(path.join(parent,'execution-budget.json'),budget);note.files['execution-budget.json']=sha(budget);
 fs.writeFileSync(path.join(parent,'task-agent-staged.json'),staged);note.files['task-agent-staged.json']=sha(staged);
 const proof={kind:'saved_fact_quote_contract_20261130',previous_limit:100,used:100,additional_requests:12,
  parent_run_sha256:note.files['run-state.json'],parent_budget_sha256:sha(budget),parent_staged_sha256:sha(staged)};
 Object.assign(note,{administrator_authorized:true,budget_revision_count:1,budget_revision:{kind:'explicit_production_contract_repair',automatic:false,
  previous_limit:100,new_limit:112,used:100,previous_budget_sha256:sha(budget),contract_repair:proof}});
 fs.writeFileSync(path.join(child,'resume-parent.json'),JSON.stringify(note));
 fs.writeFileSync(path.join(child,'execution-budget.json'),JSON.stringify({max_requests:112,contract_repair:proof}));
 assert.equal(resolveBudget({maxRequests:112},child).resume_requests,100);
 assert.throws(()=>resolveBudget({maxRequests:113},child),/仅增加12次/);
 note.administrator_authorized=false;fs.writeFileSync(path.join(child,'resume-parent.json'),JSON.stringify(note));
 assert.throws(()=>resolveBudget({maxRequests:112},child),/仅增加12次/);
});

test('明确正式恢复可将80上限调整到100但累计不清零',t=>{
 const raw=JSON.stringify({case_id:'fixture',phase:'task_analysis',max_requests:80});
 const sha=createHash('sha256').update(raw).digest('hex');
 const {parent,child,note}=fixture(t,{state:'budget_exhausted',requests:80,request_limit:80,execution_budget_sha256:sha});
 fs.writeFileSync(path.join(parent,'execution-budget.json'),raw);note.files['execution-budget.json']=sha;
 Object.assign(note,{administrator_authorized:true,budget_revision_count:1,budget_revision:{kind:'explicit_production_budget_revision',automatic:false,previous_limit:80,new_limit:100,used:80,previous_budget_sha256:sha}});
 fs.writeFileSync(path.join(child,'resume-parent.json'),JSON.stringify(note));
 const value=resolveBudget({maxRequests:100},child);assert.equal(value.resume_requests,80);assert.equal(value.request_limit,100);
 note.administrator_authorized=false;fs.writeFileSync(path.join(child,'resume-parent.json'),JSON.stringify(note));
 assert.throws(()=>resolveBudget({maxRequests:100},child),/明确授权/);
});

test('ESM运行器可加载同一个预算实现',async()=>{
 const module=await import(pathToFileURL(path.join(__dirname,'probe_budget.cjs')).href);
 assert.equal(typeof module.resolveBudget,'function');
 assert.throws(()=>resolveBudget({maxRequests:0},os.tmpdir()),/正整数/);
});

test('续跑继承已用请求并禁止扩大原额度',t=>{
 const {child}=fixture(t,{requests:7,cumulative_requests:7,request_limit:12});
 const result=resolveBudget({maxRequests:99},child);
 assert.equal(result.resume_requests,7);assert.equal(result.request_limit,12);
});

test('修改累计计数或父状态必须在发送前拒绝',t=>{
 const {parent,child,note}=fixture(t,{requests:7,request_limit:12});
 fs.writeFileSync(path.join(child,'resume-parent.json'),JSON.stringify({...note,cumulative_requests:0}));
 assert.throws(()=>resolveBudget({maxRequests:99},child),/累计请求数不符/);
 fs.writeFileSync(path.join(child,'resume-parent.json'),JSON.stringify(note));
 fs.writeFileSync(path.join(parent,'run-state.json'),JSON.stringify({requests:0,request_limit:99}));
 assert.throws(()=>resolveBudget({maxRequests:99},child),/父预算.*已变化/);
});

test('额度耗尽后不能换更大的合同继续发送',t=>{
 const {child}=fixture(t,{requests:12,request_limit:12});
 assert.throws(()=>resolveBudget({maxRequests:99},child),/已耗尽/);
});

test('事实试跑预算必须绑定冻结范围与具体原因',t=>{
 const {parent}=fixture(t,{requests:0,request_limit:40});
 const contract=require('./evidence_contract.cjs');
 fs.writeFileSync(path.join(parent,'manifest.json'),JSON.stringify({case_id:'fixture'}));
 const budget={case_id:'fixture',phase:'process_evidence',max_requests:40,reason:'完整周的正常事实整理步骤'};
 fs.writeFileSync(path.join(parent,'execution-budget.json'),JSON.stringify(budget));
 assert.equal(resolveBudget(contract,parent).request_limit,40);
 fs.writeFileSync(path.join(parent,'execution-budget.json'),JSON.stringify({...budget,case_id:'another'}));
 assert.throws(()=>resolveBudget(contract,parent),/冻结范围不符/);
});

test('SDK把完整输出额度压成1token时在HTTP发送前保留边界',t=>{
 const {child}=fixture(t,{requests:13,request_limit:40});
 const contract={minimumOutputTokens:4096};
 assert.doesNotThrow(()=>guardOutputBudget(contract,'openai-completions',{max_completion_tokens:4096},child));
 assert.throws(()=>guardOutputBudget(contract,'openai-completions',{max_completion_tokens:1},child),{name:'ContextBudgetError'});
 const boundary=JSON.parse(fs.readFileSync(path.join(child,'context-boundary.json'),'utf8'));
 assert.equal(boundary.request_sent,false);assert.equal(boundary.available_output_tokens,1);
 assert.equal(resolveBudget({maxRequests:40},child).resume_requests,13);
});

test('high周期输出预留覆盖推理与提交，不能回退4K发送',t=>{
 const {child}=fixture(t,{requests:0,request_limit:28});
 const contract=require('./period_contract.cjs');
 fs.writeFileSync(path.join(child,'period-packet.json'),'{}');
 assert.equal(outputTokens(contract),16384);
 assert.equal(resolveBudget(contract,child).execution_timeout_ms,600000);
 assert.doesNotThrow(()=>guardOutputBudget(contract,'openai-completions',{max_completion_tokens:16384},child));
 assert.throws(()=>guardOutputBudget(contract,'openai-completions',{max_completion_tokens:4096},child),{name:'ContextBudgetError'});
 assert.equal(JSON.parse(fs.readFileSync(path.join(child,'context-boundary.json'))).request_sent,false);
 assert.throws(()=>outputTokens({maxOutputTokens:4096,minimumOutputTokens:16384}),/最低预留/);
 assert.throws(()=>outputTokens({maxOutputTokens:65537,contextWindow:65536}),/上下文/);
 assert.equal(outputTokens({}),4096);
 assert.equal(resolveBudget({maxRequests:28},child).execution_timeout_ms,180000);
 assert.throws(()=>resolveBudget({maxElapsedMs:Infinity},child),/阶段总时限/);
});

test('续跑前一并核验已有读取证明',t=>{
 const {parent,child,note}=fixture(t,{requests:3,request_limit:40});
 const raw='{"evidence":"fixture"}';fs.writeFileSync(path.join(parent,'read.json'),raw);
 note.files['read.json']=createHash('sha256').update(raw).digest('hex');
 fs.writeFileSync(path.join(child,'resume-parent.json'),JSON.stringify(note));
 fs.writeFileSync(path.join(parent,'read.json'),'changed');
 assert.throws(()=>resolveBudget({maxRequests:40},child),/读取证明已变化/);
});

test('同一候选阶段换上下文保留工具错误次数，到10次不得续接',t=>{
 const contract={maxRequests:100,maxToolErrors:10,carryToolErrors:true,phase:'candidate_assessment'};
 const {child}=fixture(t,{requests:8,request_limit:100,phase:'candidate_assessment',tool_errors:9});
 const result=resolveBudget(contract,child);
 assert.equal(result.tool_errors,9);assert.equal(result.inherited_tool_errors,9);assert.equal(result.new_tool_errors,0);
 assert.equal(result.resume_requests,8);
 assert.equal(resolveBudget({...contract,phase:'candidate_independent_review'},child).tool_errors,undefined);
 const stopped=fixture(t,{requests:8,request_limit:100,phase:'candidate_assessment',tool_errors:10});
 assert.throws(()=>resolveBudget(contract,stopped.child),/已达止损/);
});

test('程序容量修复保留41次和10条原错误，仅按验证归因抵扣止损',t=>{
 const proof={version:'zhiyongli-attribution-capacity-recovery-20261210.1',corrected_program_tool_errors:6,proof_sha256:'a'.repeat(64)};
 const contract={maxRequests:100,maxToolErrors:10,carryToolErrors:true,phase:'candidate_assessment',toolErrorAllowanceFor:()=>proof};
 const {child}=fixture(t,{requests:13,resume_requests:28,cumulative_requests:41,request_limit:100,phase:'candidate_assessment',tool_errors:10});
 const result=resolveBudget(contract,child);
 assert.equal(result.resume_requests,41);assert.equal(result.request_limit,100);
 assert.equal(result.tool_errors,10);assert.equal(result.inherited_tool_errors,10);assert.equal(result.new_tool_errors,0);
 assert.equal(result.corrected_program_tool_errors,6);assert.equal(effectiveToolErrors(result),4);
 assert.equal(effectiveToolErrors({...result,tool_errors:16}),10);
 assert.throws(()=>resolveBudget({...contract,toolErrorAllowanceFor:undefined},child),/已达止损/);
 assert.equal(resolveBudget({...contract,maxRequests:101},child).request_limit,100);
 for(const invalid of [{...proof,corrected_program_tool_errors:11},{...proof,proof_sha256:'invalid'},{...proof,corrected_program_tool_errors:0}]){
  assert.throws(()=>resolveBudget({...contract,toolErrorAllowanceFor:()=>invalid},child),/修复证明无效/);
 }
 for(const credit of [undefined,5,7]){
  const inherited=fixture(t,{requests:1,resume_requests:41,cumulative_requests:42,request_limit:100,phase:'candidate_assessment',tool_errors:10,corrected_program_tool_errors:6});
  assert.throws(()=>resolveBudget({...contract,toolErrorAllowanceFor:()=>credit===undefined?undefined:{...proof,corrected_program_tool_errors:credit}},inherited.child),/丢弃或重复增加/);
 }
 const stopped=fixture(t,{requests:6,resume_requests:41,cumulative_requests:47,request_limit:100,phase:'candidate_assessment',tool_errors:16,corrected_program_tool_errors:6});
 assert.throws(()=>resolveBudget(contract,stopped.child),/已达止损/);
 assert.throws(()=>effectiveToolErrors({tool_errors:4,corrected_program_tool_errors:6}),/归因无效/);
});

test('显式研究增额保留累计数并拒绝自动增额、未知请求和不绑定旧预算',t=>{
 const budget='{"max_requests":40}';
 const signature=createHash('sha256').update(budget).digest('hex');
 const state={requests:3,cumulative_requests:40,request_limit:40,state:'budget_exhausted',execution_budget_sha256:signature};
 const {parent,child,note}=fixture(t,state);
 fs.writeFileSync(path.join(parent,'execution-budget.json'),budget);
 fs.writeFileSync(path.join(parent,'execution-ledger.json'),JSON.stringify({unknown_requests:0,known_failures:0}));
 note.files['execution-budget.json']=signature;
 note.budget_revision_count=1;
 note.budget_revision={kind:'explicit_research_budget_revision',automatic:false,previous_limit:40,new_limit:64,previous_budget_sha256:signature};
 const persist=()=>fs.writeFileSync(path.join(child,'resume-parent.json'),JSON.stringify(note));persist();
 const resolved=resolveBudget({maxRequests:64},child);
 assert.equal(resolved.resume_requests,40);assert.equal(resolved.request_limit,64);
 note.budget_revision.automatic=true;persist();
 assert.throws(()=>resolveBudget({maxRequests:64},child),/研究预算修订/);
 note.budget_revision.automatic=false;note.budget_revision.previous_budget_sha256='changed';persist();
 assert.throws(()=>resolveBudget({maxRequests:64},child),/研究预算修订/);
 note.budget_revision.previous_budget_sha256=signature;persist();
 fs.writeFileSync(path.join(parent,'execution-ledger.json'),JSON.stringify({unknown_requests:1,known_failures:0}));
 assert.throws(()=>resolveBudget({maxRequests:64},child),/研究预算修订/);
});
