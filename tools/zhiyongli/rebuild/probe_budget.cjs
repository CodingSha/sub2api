/** 两个原生执行器共用累计预算，续跑不能通过新目录或新上限重置额度。 */
const fs=require('node:fs');
const path=require('node:path');
const {createHash}=require('node:crypto');

function outputTokens(contract){
 const tokens=contract.maxOutputTokens??4096;
 if(!Number.isSafeInteger(tokens)||tokens<1||tokens>(contract.contextWindow||32768)
   ||tokens<(contract.minimumOutputTokens||0))throw new Error('输出额度与上下文或最低预留不符');
 return tokens;
}

function resolveBudget(contract,directory){
 const elapsedLimit=contract.maxElapsedMs??180000;
 if(!Number.isSafeInteger(elapsedLimit)||elapsedLimit<1000||elapsedLimit>1800000)throw new Error('阶段总时限须在1秒至30分钟内');
 if(contract.deadlinePolicy!==undefined&&contract.deadlinePolicy!=='checkpoint_before_request')throw new Error('未登记的阶段时限策略');
 let requestLimit=contract.maxRequestsFor?.(directory)??contract.maxRequests??8;
 if(!Number.isSafeInteger(requestLimit)||requestLimit<1)throw new Error('请求预算须为正整数');
 let previous=0,inheritedErrors,correctedErrors=0;
 const parentFile=path.join(directory,'resume-parent.json');
 if(fs.existsSync(parentFile)){
  const parent=JSON.parse(fs.readFileSync(parentFile,'utf8'));
  for(const [name,signature] of Object.entries(parent.files)){
   const source=path.resolve(parent.directory,name);
   if(!source.startsWith(path.resolve(parent.directory)+path.sep))throw new Error('续跑父阶段文件超出范围');
   if(createHash('sha256').update(fs.readFileSync(source)).digest('hex')!==signature)throw new Error('续跑父预算或读取证明已变化');
  }
  const bytes=fs.readFileSync(path.join(parent.directory,'run-state.json'));
  if(createHash('sha256').update(bytes).digest('hex')!==parent.files['run-state.json'])throw new Error('续跑父预算记录已变化');
  const state=JSON.parse(bytes);
  if(contract.carryToolErrors&&state.phase===contract.phase){
   inheritedErrors=state.tool_errors||0;
   const repair=contract.toolErrorAllowanceFor?.(directory);
   if(repair!==undefined){
    const repairVersion=contract.toolErrorRepairVersionFor?.(directory)||contract.toolErrorRepairVersion||'zhiyongli-attribution-capacity-recovery-20261210.1';
    if(repair.version!==repairVersion||!Number.isSafeInteger(repair.corrected_program_tool_errors)
      ||repair.corrected_program_tool_errors<=0||repair.corrected_program_tool_errors>inheritedErrors||!/^[a-f0-9]{64}$/.test(repair.proof_sha256||''))throw new Error('程序容量错误的原生修复证明无效');
    correctedErrors=repair.corrected_program_tool_errors;
   }
   if(state.corrected_program_tool_errors!==undefined&&state.corrected_program_tool_errors!==correctedErrors)throw new Error('程序错误归因不能在后续上下文丢弃或重复增加');
   if(!Number.isSafeInteger(inheritedErrors)||inheritedErrors<0||inheritedErrors-correctedErrors>=(contract.maxToolErrors||Infinity))throw new Error('原阶段工具错误已达止损或次数无效，不能借新上下文重置');
  }
  previous=state.cumulative_requests??((state.resume_requests||0)+state.requests);
  if(!Number.isSafeInteger(previous)||previous<0||parent.cumulative_requests!==previous)throw new Error('续跑累计请求数不符');
  if(state.request_limit!==undefined){
   if(!Number.isSafeInteger(state.request_limit)||state.request_limit<1)throw new Error('父阶段请求预算无效');
   const revision=parent.budget_revision;
   if(revision?.kind==='explicit_production_contract_repair'){
    const proof=revision.contract_repair;
    if(revision.automatic!==false||parent.administrator_authorized!==true||parent.budget_revision_count!==1
      ||state.state!=='budget_exhausted'||state.request_limit!==100||previous!==100||requestLimit!==112
      ||revision.previous_limit!==100||revision.new_limit!==112||revision.used!==100
      ||proof?.kind!=='saved_fact_quote_contract_20261130'||proof.previous_limit!==100||proof.used!==100||proof.additional_requests!==12
      ||proof.parent_run_sha256!==parent.files['run-state.json']||proof.parent_budget_sha256!==parent.files['execution-budget.json']
      ||proof.parent_staged_sha256!==parent.files['task-agent-staged.json']
      ||revision.previous_budget_sha256!==state.execution_budget_sha256)throw new Error('历史引用合同恢复须保留100次用量且仅增加12次');
    const budget=JSON.parse(fs.readFileSync(path.join(directory,'execution-budget.json'),'utf8'));
    if(JSON.stringify(budget.contract_repair)!==JSON.stringify(proof))throw new Error('历史合同恢复证明与预算不符');
   }else if(revision?.kind==='explicit_production_budget_revision'){
    if(revision.automatic!==false||parent.administrator_authorized!==true||parent.budget_revision_count!==1
      ||revision.previous_limit!==state.request_limit||revision.new_limit!==requestLimit||revision.used!==previous
      ||requestLimit<=state.request_limit||requestLimit>Math.min(100,state.request_limit*2)
      ||revision.previous_budget_sha256!==parent.files['execution-budget.json']
      ||revision.previous_budget_sha256!==state.execution_budget_sha256)throw new Error('正式预算修订须明确授权、保留累计次数且不超过100');
   }else if(revision){
    const ledger=JSON.parse(fs.readFileSync(path.join(parent.directory,'execution-ledger.json'),'utf8'));
    if(revision.kind!=='explicit_research_budget_revision'||revision.automatic!==false||parent.budget_revision_count!==1
      ||state.state!=='budget_exhausted'||ledger.unknown_requests||ledger.known_failures
      ||revision.previous_limit!==state.request_limit||revision.new_limit!==requestLimit
      ||requestLimit<=state.request_limit||requestLimit>Math.min(100,state.request_limit*2)
      ||revision.previous_budget_sha256!==parent.files['execution-budget.json']
      ||revision.previous_budget_sha256!==state.execution_budget_sha256)throw new Error('研究预算修订与原额度或已知终态不符');
   }else requestLimit=Math.min(requestLimit,state.request_limit);
  }
 }
 if(previous>=requestLimit)throw new Error('累计请求预算已耗尽，不能自动续跑');
 const budgetFile=path.join(directory,'execution-budget.json');
 return {request_limit:requestLimit,resume_requests:previous,execution_timeout_ms:elapsedLimit,
  ...(inheritedErrors!==undefined?{tool_errors:inheritedErrors,inherited_tool_errors:inheritedErrors,new_tool_errors:0}:{}),
  ...(correctedErrors?{corrected_program_tool_errors:correctedErrors,effective_tool_errors:inheritedErrors-correctedErrors}:{}),
  ...(contract.deadlinePolicy?{execution_deadline_policy:contract.deadlinePolicy}:{}),
  execution_budget_sha256:fs.existsSync(budgetFile)?createHash('sha256').update(fs.readFileSync(budgetFile)).digest('hex'):null};
}
function effectiveToolErrors(state){
 const total=state.tool_errors??0,corrected=state.corrected_program_tool_errors??0;
 if(!Number.isSafeInteger(total)||!Number.isSafeInteger(corrected)||corrected<0||corrected>total)throw new Error('工具错误总数或程序故障归因无效');
 return total-corrected;
}
function guardElapsedBudget(contract,state,directory,now=Date.now()){
 if(contract.deadlinePolicy!=='checkpoint_before_request')return;
 const elapsed=now-state.started_at;
 if(elapsed<state.execution_timeout_ms)return;
 if(state.pending_request)throw new Error('时限边界不能中断仍在途的请求');
 const proof={version:'zhiyongli-request-boundary-20261207.1',policy:'checkpoint_before_request',request_sent:false,
  limit_ms:state.execution_timeout_ms,elapsed_ms:elapsed,requests:state.requests,
  cumulative_requests:state.requests+(state.resume_requests||0)};
 fs.writeFileSync(path.join(directory,'time-boundary.json'),JSON.stringify(proof),{mode:0o600,flag:'wx'});
 const error=new Error('已到阶段时限；上次请求已收口，在下一次发送前保留检查点');
 error.name='ElapsedBudgetError';throw error;
}
function guardOutputBudget(contract,api,payload,directory){
 if(!contract.minimumOutputTokens)return;
 const field={'openai-completions':'max_completion_tokens','openai-responses':'max_output_tokens'}[api];
 if(!field||!Number.isSafeInteger(payload[field]))throw new Error('SDK输出预算字段与已登记API合同不符');
 if(payload[field]>=contract.minimumOutputTokens)return;
 fs.writeFileSync(path.join(directory,'context-boundary.json'),JSON.stringify({
  state:'context_budget_exhausted',api,field,available_output_tokens:payload[field],reserved_output_tokens:contract.minimumOutputTokens,
  request_sent:false}),{mode:0o600,flag:'wx'});
 const error=new Error('上下文已无法预留完整输出额度，停止发送并保留已保存进度');
 error.name='ContextBudgetError';throw error;
}
exports.resolveBudget=resolveBudget;
exports.guardOutputBudget=guardOutputBudget;
exports.guardElapsedBudget=guardElapsedBudget;
exports.outputTokens=outputTokens;
exports.effectiveToolErrors=effectiveToolErrors;
