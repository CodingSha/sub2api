/** 新旧入口隔离、预算及程序错误止损，不请求模型。 */
const assert=require('node:assert/strict');
const child=require('node:child_process');
const fs=require('node:fs');
const os=require('node:os');
const path=require('node:path');
const original=child.execFileSync;
let error,claimPending=false,reviewFocus='observation:P1:t1:P11',reviewTargets=['observation:P1:t1:P11','observation:P1:t1:P12','observation:P1:t1:P13','observation:P2:t1:P21','observation:P2:t1:P22','observation:P2:t1:P23'];
child.execFileSync=(_command,args)=>{if(error===null)return args.includes('tools.zhiyongli.rebuild.candidate_agent')?JSON.stringify({saved:'program-only'}):args.includes('--tool-focus')?
 JSON.stringify({target_id:reviewFocus,target_ids:reviewFocus?reviewTargets:[],claim_check_pending:claimPending,total_targets:31,saved_findings:4,remaining_targets:27,
 stage:reviewFocus?{name:'review_context',kind:'observation',task_id:'t1',item_code:'P1'}:{name:'review_finish'}}):'合成固定判据，仅验证提示状态';throw error;};
try{
 const candidate=require('./candidate_contract.cjs');
 const review=require('./candidate_review_contract.cjs');
 const production=require('./quality_agent_contract.cjs');
 const {outputTokens,guardOutputBudget}=require('./probe_budget.cjs');
 assert.equal(outputTokens(production),16384);
 assert.equal(production.minimumOutputTokens,16384);
 assert.equal(outputTokens(candidate),32768);
 assert.equal(candidate.minimumOutputTokens,32768);
 assert.equal(outputTokens(review),32768);
 assert.equal(candidate.maxRequests,100);
 assert.equal(candidate.recordProviderToolDeltas,true);
 assert.equal(review.recordProviderToolDeltas,true);
 assert.equal(production.recordProviderToolDeltas,undefined);
 assert.equal(candidate.recordHttpBody,true);
 assert.equal(review.recordHttpBody,true);
 assert.equal(production.recordHttpBody,undefined);
 assert.equal(candidate.deadlinePolicy,'checkpoint_before_request');
 assert.equal(candidate.requestIdleTimeout,true);
 assert.equal(review.requestIdleTimeout,true);
 assert.equal(production.requestIdleTimeout,undefined);
 assert.equal(review.deadlinePolicy,'checkpoint_before_request');
 assert.equal(production.deadlinePolicy,undefined);
 assert.equal(review.maxRequests,100);
 assert(candidate.tools.some(tool=>tool.name==='read_source_batch'));
 assert(!production.tools.some(tool=>tool.name==='read_source_batch'));
 assert(!candidate.tools.some(tool=>tool.name==='read_cached_tasks'));
 assert(!candidate.tools.some(tool=>tool.name==='search_tasks'));
 assert(candidate.tools.some(tool=>tool.name==='search_task_sources'&&!('item_code' in tool.parameters)));
 assert(candidate.tools.some(tool=>tool.name==='search_execution_results'));
 assert(candidate.tools.some(tool=>tool.name==='read_prior_source_windows'));
 assert(!production.tools.some(tool=>tool.name==='read_prior_source_windows'));
 assert(!review.tools.some(tool=>tool.name==='read_prior_source_windows'));
 const namedCodes=['P1','P2','M1','M2','J1','J2','E1','E2'];
 const namedTools=['save_task_criteria'];
 const parameters=candidate.tools.find(tool=>tool.name==='save_task_criteria').parameters;
 assert.deepEqual(parameters.item_code.enum,namedCodes);
 for(const n of [1,2,3]){const row=parameters['criterion_'+n];assert.equal(row.required,true);assert(row.oneOf.every(branch=>!branch.properties.facet_code&&!branch.properties.task_id&&!branch.properties.decision));}
 assert.equal(parameters.task_id.required,true);assert.equal(parameters.item_code.required,true);assert(!parameters.observations);
 assert.equal(parameters.capability_cases.required,false);
 assert(!candidate.tools.some(tool=>tool.name.startsWith('save_quality_')&&tool.name!=='save_quality_item'));
 assert(!candidate.tools.some(tool=>tool.name==='save_quality_batch'));
 assert.equal(candidate.tools.find(tool=>tool.name==='save_quality_item').parameters.observations.maxItems,0);
 assert.equal(typeof review.toolsFor,'function');
 assert.equal(typeof review.stageFor,'function');assert.equal(production.stageFor,undefined);
 assert.equal(candidate.carryToolErrors,true);assert.equal(review.carryToolErrors,true);
 assert.equal(production.carryToolErrors,undefined);
 assert.deepEqual(candidate.refreshToolsAfter,['read_task_context','save_task_process','save_input_attributions','discard_context','freeze_evidence_selection','finish_task_claims',...namedTools,'save_task_criteria_batch']);
 assert(review.refreshToolsAfter.includes('save_review_findings'));
 assert.equal(production.refreshToolsAfter,undefined);
 assert.equal(production.payloadFor,undefined);
 assert.equal(production.toolsFor,undefined);
 assert(!parameters.capability_cases.items.properties.task_id);
 assert(parameters.capability_cases.items.properties.capability_kind.enum.includes('tool'));
 assert(!production.tools.find(tool=>tool.name==='save_quality_item').parameters.capability_cases.items.properties.capability_kind.enum.includes('tool'));
 assert(candidate.sourceBoundary.includes('不能单独证明本人再次提出'));
 assert(candidate.sourceBoundary.includes('协议类型未核明'));
 const revision=candidate.tools.find(tool=>tool.name==='revise_unscored_fact').parameters;
 for(const field of ['task_id','fact_id','expected_fact_sha256','replacement','reason','correction_refs'])assert(revision[field]);
 assert(!production.tools.some(tool=>['save_quality_batch','revise_unscored_fact'].includes(tool.name)));
 assert(review.tools.some(tool=>tool.name==='search_execution_results'));
 for(const contract of [candidate,review]){
  const search=contract.tools.find(tool=>tool.name==='search_record_text');
  assert(search&&search.parameters.event_id&&search.parameters.cursor.required);
  assert.equal(search.parameters.terms.maxItems,5);
 }
 assert(!production.tools.some(tool=>tool.name==='search_record_text'));
 for(const name of ['save_task_claim','finish_task_claims','read_task_claims','read_task_claim_sources','read_task_claim_source_overview']){
  assert(review.tools.some(tool=>tool.name===name));
  assert(!production.tools.some(tool=>tool.name===name));
 }
 for(const contract of [candidate,review]){
  const shape=contract.tools.find(tool=>tool.name=== (contract===candidate?'save_task_criteria':'save_review_findings'));
  const props=contract===candidate?shape.parameters.criterion_1.oneOf.find(row=>row.properties).properties:
   shape.parameters.findings.items.properties.decision.oneOf.find(row=>row.properties).properties;
  for(const field of ['applicability_reason','behavior_description']){
   assert.equal(props[field].minLength,1);
   assert.equal(props[field].maxLength,500);
   assert(!new RegExp(props[field].pattern).test('  '));
   assert(new RegExp(props[field].pattern).test('当前没有该行为'));
  }
  assert.equal(props.requirements.items.properties.condition.maxLength,300);
  assert.equal(props.requirements.items.properties.explanation.maxLength,500);
  assert(!props.gap_level);
 }
 const toolDecision=require('./candidate_decision_contract.cjs').toolDecision;
 const atomicRefs=toolDecision.oneOf[0].properties.scope_refs;
 assert.equal(atomicRefs.maxItems,3);assert.equal(atomicRefs.items.oneOf.length,2);
 const materialNeed=toolDecision.oneOf[0].properties.material_need;
 assert.equal(materialNeed.required,false);
 assert.equal(materialNeed.properties.refs.minItems,1);
 assert.deepEqual(materialNeed.properties.basis.enum,['task_specific_content','provided_input_content','no_existing_content_needed','unclear']);
 for(const contract of [candidate,review]){
  const parts=contract.tools.find(tool=>tool.name==='save_task_claim').parameters.claim.oneOf[0].properties.parts.items.oneOf;
  assert(parts[0].properties.support_check.required);
  assert.deepEqual(parts[1].properties.support_check.properties.alternative_status.enum,['excluded']);
  assert.equal(parts[1].properties.support_check.properties.refs.minItems,1);
 }
 assert(atomicRefs.items.oneOf[0].properties.ref_index);
 assert(!atomicRefs.items.oneOf.some(row=>row.type==='string'));
 assert.deepEqual(toolDecision.oneOf[0].properties.performance.enum,['ordinary','exceptional']);
 assert.equal(toolDecision.oneOf[1].properties.performance.const,'attributable_gap');
 assert.deepEqual(toolDecision.oneOf[1].properties.gap_level.enum,[0,1]);
 for(const field of ['trigger_fact_ids','definition_fact_ids','execution_fact_ids']){
  const refs=parameters.capability_cases.items.properties[field].items;
  assert.equal(refs.oneOf.length,2);assert(refs.oneOf[1].properties.ref_index);
 }
 assert(!production.tools.some(tool=>tool.name==='search_execution_results'));
 assert(candidate.tools.some(tool=>tool.name==='freeze_evidence_selection'&&tool.parameters.execution_checks));
 const selection=candidate.tools.find(tool=>tool.name==='freeze_evidence_selection').parameters;
 const checks=selection.counter_checks.items.properties;
 const receiptName=kind=>`candidate-${kind}-search-${'a'.repeat(64)}.json`;
 assert(new RegExp(checks.search_receipt.pattern).test(receiptName('task')));
 assert(new RegExp(checks.search_receipt.pattern).test('T'+'a'.repeat(12)));
 assert(new RegExp(checks.source_search_receipt.pattern).test('S'+'a'.repeat(12)));
 assert(!new RegExp(checks.source_search_receipt.pattern).test('E'+'a'.repeat(12)));
 assert(!new RegExp(checks.search_receipt.pattern).test('T'+'a'.repeat(11)));
 assert(!new RegExp(checks.search_receipt.pattern).test(receiptName('execution')));
 assert(!new RegExp(checks.source_search_receipt.pattern).test(receiptName('task')));
 assert(new RegExp(selection.execution_checks.items.oneOf[0].properties.execution_search_receipt.pattern).test(receiptName('execution')));
 assert.equal(selection.execution_checks.items.oneOf[0].properties.fact_ids.minItems,1);
 assert.equal(selection.execution_checks.items.oneOf[1].properties.fact_ids.maxItems,0);
 assert.equal(review.tools.find(tool=>tool.name==='save_review_findings').parameters.findings.maxItems,6);
 assert.equal(selection.counter_checks.minItems,8);
 assert.equal(selection.counter_checks.maxItems,8);
 assert(selection.tasks.items.properties.stages.items.enum.includes('agent_execution'));
 assert(production.tools.some(tool=>tool.name==='search_tasks'));
 assert(review.tools.some(tool=>tool.name==='save_review_page'));
 assert(review.tools.some(tool=>tool.name==='read_next_review_page'));
 assert(!production.tools.some(tool=>tool.name==='read_next_review_page'));
 assert.equal(candidate.tools.find(tool=>tool.name==='save_source_page').parameters.items.maxItems,undefined);
 assert.equal(candidate.tools.find(tool=>tool.name==='save_source_dispositions').parameters.items.maxItems,40);
 assert.equal(candidate.tools.find(tool=>tool.name==='save_source_dispositions').parameters.next_cursor.required,false);
 assert.equal(candidate.tools.find(tool=>tool.name==='save_task_process').parameters.task.properties.process.items.properties.refs.maxItems,2);
 const claimProperties=candidate.tools.find(tool=>tool.name==='save_task_claim').parameters.claim.oneOf[0].properties;
 assert(Object.keys(claimProperties).indexOf('limitations')<Object.keys(claimProperties).indexOf('parts'));
 assert.equal(claimProperties.limitations.required,true);
 const dispositionRows=candidate.tools.find(tool=>tool.name==='save_source_dispositions').parameters.items.items.oneOf;
 assert.equal(dispositionRows[0].properties.disposition.const,'task');
 assert.equal(dispositionRows[0].properties.task_id.type,'string');
 assert.equal(dispositionRows[0].properties.task_id.minLength,1);
 assert(!dispositionRows[1].properties.disposition.enum.includes('task'));
 assert.equal(dispositionRows[1].properties.task_id.type,'null');
 assert(review.tools.some(tool=>tool.name==='read_challenge_sources'));
 assert(review.tools.some(tool=>tool.name==='read_task_context'));
 assert(!production.tools.some(tool=>tool.name==='save_source_page'));
 for(const [contract,tool] of [[candidate,'task_overview'],[review,'read_review_page']]){
  for(const kind of ['ModuleNotFoundError','TypeError','FileNotFoundError','sqlite3.OperationalError']){
   error=Object.assign(new Error('synthetic'),{stderr:`trace\n${kind}: synthetic\n`});
   assert.throws(()=>contract.dispatch(tool,{},'/fixture'),/TOOL_EXECUTION_FAILURE:CONTRACT/);
  }
  error=Object.assign(new Error('synthetic'),{code:'ETIMEDOUT',stderr:''});
  assert.throws(()=>contract.dispatch(tool,{},'/fixture'),/TOOL_EXECUTION_FAILURE:ETIMEDOUT/);
  error=Object.assign(new Error('synthetic'),{stderr:'ValueError: 尚未完成来源处置\n'});
  assert.throws(()=>contract.dispatch(tool,{},'/fixture'),/ValueError: 尚未完成来源处置/);
 }
 error=Object.assign(new Error('synthetic'),{stderr:'ReviewCapacityError: 单个目标说明超过容量\n'});
 assert.throws(()=>review.dispatch('read_review_page',{},'/fixture'),/TOOL_EXECUTION_FAILURE:CAPACITY/);
 const directory=fs.mkdtempSync(path.join(os.tmpdir(),'zhiyongli-candidate-budget-'));
 try{
  for(const [name,value] of Object.entries({'manifest.json':{case_id:'fixture'},'candidate-policy.json':{production_import_allowed:false},
   'execution-budget.json':{case_id:'fixture',phase:'candidate_assessment',max_requests:100}}))fs.writeFileSync(path.join(directory,name),JSON.stringify(value));
  assert.equal(candidate.maxRequestsFor(directory),100);
  assert(candidate.toolsFor(directory).some(tool=>tool.name==='save_task_process'));
  for(const name of [...namedTools,'save_quality_item','save_task_claim','finish_task_claims','read_task_claims','finish_analysis']){
   assert(!candidate.toolsFor(directory).some(tool=>tool.name===name));
   assert(candidate.tools.some(tool=>tool.name===name));
  }
  assert.doesNotThrow(()=>guardOutputBudget(candidate,'openai-completions',{max_completion_tokens:32768},directory));
  assert.throws(()=>guardOutputBudget(candidate,'openai-completions',{max_completion_tokens:16384},directory),{name:'ContextBudgetError'});
  assert.equal(JSON.parse(fs.readFileSync(path.join(directory,'context-boundary.json'))).request_sent,false);
  fs.writeFileSync(path.join(directory,'execution-budget.json'),JSON.stringify({case_id:'fixture',phase:'candidate_assessment',max_requests:101}));
  assert.throws(()=>candidate.maxRequestsFor(directory),/100次累计预算/);
  error=null;
  const focused=review.toolsFor(directory);
  assert(!focused.some(tool=>tool.name==='finish_analysis'));
  assert.deepEqual(focused.find(tool=>tool.name==='save_review_findings').parameters.findings.items.properties.target_id.enum,reviewTargets);
  assert.equal(focused.find(tool=>tool.name==='save_review_findings').parameters.findings.maxItems,6);
  reviewFocus='observation:E1:t1:E11';reviewTargets=['observation:E1:t1:E11','observation:E1:t1:E12'];
  assert.equal(review.toolsFor(directory).find(tool=>tool.name==='save_review_findings').parameters.findings.maxItems,2);
  assert(!review.toolsFor(directory).some(tool=>tool.name==='save_task_claim'));
  reviewFocus='observation:E1:t1:E13';reviewTargets=[reviewFocus];
  assert.equal(review.toolsFor(directory).find(tool=>tool.name==='save_review_findings').parameters.findings.maxItems,1);
  assert(review.toolsFor(directory).some(tool=>tool.name==='save_task_claim'));
  assert.deepEqual(review.toolsFor(directory).find(tool=>tool.name==='save_task_claim').parameters.task_id.enum,['t1']);
  assert(!review.tools.find(tool=>tool.name==='save_review_findings').parameters.findings.items.properties.target_id.enum);
  reviewFocus=null;
  assert(review.toolsFor(directory).some(tool=>tool.name==='finish_analysis'));
  assert(!review.toolsFor(directory).some(tool=>tool.name==='save_review_findings'));
  const markerFile=path.join(directory,'candidate-policy.json'),legacyMarker=fs.readFileSync(markerFile);
  fs.writeFileSync(markerFile,JSON.stringify({version:'zhiyongli-evidence-candidate-20261210.116',production_import_allowed:false}));
  assert(candidate.promptFor(directory).includes('saved_attributions'));
  fs.writeFileSync(markerFile,legacyMarker);
  fs.writeFileSync(markerFile,JSON.stringify({version:'zhiyongli-evidence-candidate-20261210.102',production_import_allowed:false}));
  reviewFocus='observation:E1:t1:E13';reviewTargets=[reviewFocus];claimPending=true;
  assert(!review.toolsFor(directory).some(tool=>['save_review_findings','save_review_page'].includes(tool.name)));
  assert(review.toolsFor(directory).some(tool=>tool.name==='save_task_claim'));
  claimPending=false;
  assert(review.toolsFor(directory).some(tool=>tool.name==='save_review_findings'));
  assert(!review.toolsFor(directory).some(tool=>tool.name==='save_task_claim'));
  reviewFocus='observation:P2:t1:P22';reviewTargets=['observation:P2:t1:P21',reviewFocus];
  const decisions=review.toolsFor(directory).find(tool=>tool.name==='save_review_findings').parameters.findings.items.oneOf;
  assert(decisions.find(row=>row.properties.target_id.enum.includes(reviewFocus)).properties.decision.oneOf.every(branch=>branch.properties.material_need.required));
  assert(decisions.find(row=>!row.properties.target_id.enum.includes(reviewFocus)).properties.decision.oneOf.every(branch=>!branch.properties.material_need));
  fs.writeFileSync(markerFile,legacyMarker);
  reviewFocus='observation:P1:t1:P11';
  reviewTargets=['observation:P1:t1:P11','observation:P1:t1:P12','observation:P1:t1:P13','observation:P2:t1:P21','observation:P2:t1:P22','observation:P2:t1:P23'];
  assert(candidate.promptFor(directory).startsWith(candidate.sourceBoundary));
  const collecting=candidate.promptFor(directory);
  assert(!candidate.toolsFor(directory).some(tool=>tool.name==='read_task_claim_sources'));
  assert(candidate.sourceBoundary.includes('本阶段不read_task_claim_sources'));
  assert(candidate.sourceBoundary.includes('必须实际交付用于判断的原文'));
  assert(collecting.includes('本阶段完整取证范围'));
  assert(collecting.includes('不要求先save_task_process'));
  assert(collecting.includes('全部24判据'));
  for(const removed of ['decision先写','普通条件全met对应3','以下原评分事实和判据边界继续适用','选材冻结后，对E13准备出分'])assert(!collecting.includes(removed));
  assert(review.promptFor(directory).startsWith(candidate.sourceBoundary));
  const readingProgress=path.join(directory,'task-reading-progress.json');
  const contextTool=()=>candidate.toolsFor(directory).find(tool=>tool.name==='read_task_context');
  assert.equal(contextTool().parameters.event_id.enum,undefined);
  fs.writeFileSync(readingProgress,JSON.stringify(['r1']));
  assert.equal(contextTool().parameters.event_id.enum,undefined);
  fs.writeFileSync(readingProgress,JSON.stringify(['r1','r2']));
  assert.deepEqual(contextTool().parameters.event_id.enum,['r1','r2']);
  assert(contextTool().description.includes('尚未保存'));
  fs.writeFileSync(markerFile,JSON.stringify({version:'zhiyongli-evidence-candidate-20261210.106',production_import_allowed:false}));
  fs.writeFileSync(readingProgress,JSON.stringify(['r1','r2','r3']));
  assert.equal(contextTool().parameters.event_id.enum,undefined);
  assert(!contextTool().description.includes('最多打开两个'));
  assert(!candidate.promptFor(directory).includes('初评每次最多打开两个未保存目标'));
  assert.equal(candidate.toolsFor(directory).find(tool=>tool.name==='save_source_page').parameters.items.minItems,0);
  assert(candidate.promptFor(directory).includes('整页已存时items=[]'));
  fs.writeFileSync(markerFile,legacyMarker);
  assert.equal(candidate.toolsFor(directory).find(tool=>tool.name==='save_source_page').parameters.items.minItems,1);
  assert.equal(candidate.tools.find(tool=>tool.name==='read_task_context').parameters.event_id.enum,undefined);
  fs.writeFileSync(readingProgress,JSON.stringify([]));
  assert.equal(contextTool().parameters.event_id.enum,undefined);
  const codes=['P1','P2','M1','M2','J1','J2','E1','E2'];
  fs.writeFileSync(path.join(directory,'task-agent-staged.json'),JSON.stringify({items:[]}));
  fs.writeFileSync(path.join(directory,'candidate-selection.json'),JSON.stringify({tasks:[{task_id:'t1',selected:true}]}));
  assert(candidate.toolsFor(directory).some(tool=>tool.name==='save_task_criteria'));
  assert(!candidate.toolsFor(directory).some(tool=>tool.name==='save_task_claim'));
  fs.writeFileSync(path.join(directory,'task-agent-staged.json'),JSON.stringify({items:codes.slice(0,6).map(code=>({item_code:code,quality_score:{observations:[1,2,3].map(n=>({task_id:'t1',facet_code:code+n}))}}))}));
  assert.deepEqual(candidate.toolsFor(directory).map(tool=>tool.name).sort(),
   ['read_saved_progress','read_saved_task_facts','read_saved_tasks','read_record','search_record_text',
    'save_task_claim','finish_task_claims','read_task_claims','read_task_claim_sources','read_task_claim_source_overview'].sort());
  const claim=candidate.tools.find(tool=>tool.name==='save_task_claim').parameters.claim;
  assert.deepEqual(candidate.toolsFor(directory).find(tool=>tool.name==='save_task_claim').parameters.task_id.enum,['t1']);
  assert.equal(candidate.tools.find(tool=>tool.name==='save_task_claim').parameters.task_id.enum,undefined);
  assert.equal(claim.oneOf.length,3);
  assert(claim.oneOf.every(row=>row.additionalProperties===false));
  const assertion=claim.oneOf[0].properties,context=claim.oneOf[1].properties;
  assert(!('support_relation' in assertion));
  assert(!('level' in assertion));
  assert.deepEqual(assertion.content_kind.enum,['assertion']);
  assert.deepEqual(context.content_kind.enum,['context']);
  assert.equal(context.parts.maxItems,0);
  const constructed=claim.oneOf[2].properties;
  assert(constructed.construction.required);
  assert.equal(constructed.construction.properties.metadata_refs.minItems,2);
  assert(constructed.parts.items.oneOf.every(row=>JSON.stringify(row.properties.kind.enum)==='["artifact"]'));
  assert(!('construction' in assertion));
  assert(!('construction' in context));
  assert(context.classification_reason.required);
  assert.equal(assertion.parts.minItems,1);
  assert.equal(assertion.parts.maxItems,1);
  const alternatives=assertion.parts.items.oneOf;
  assert.equal(alternatives.length,3);
  assert(alternatives.every(row=>row.additionalProperties===false));
  assert.deepEqual(alternatives[0].properties.relation.enum,['unresolved']);
  assert.deepEqual(alternatives[1].properties.relation.enum,['direct']);
  assert.deepEqual(alternatives[2].properties.relation.enum,['entailed_inference','contradiction']);
  assert.equal(alternatives[1].properties.source_refs.minItems,1);
  assert.equal(candidate.preserveRawToolArguments,true);
  assert.equal(review.preserveRawToolArguments,true);
  assert.notEqual(production.preserveRawToolArguments,true);
  assert.deepEqual(alternatives[1].properties.support_check.properties.property_relation.enum,['same_property']);
  assert.deepEqual(alternatives[2].properties.support_check.properties.property_relation.enum,['same_property','entailed_property']);
  assert.equal(alternatives[1].properties.support_check.properties.source_property_quote.type,'string');
  assert(!production.tools.some(tool=>tool.name==='save_task_claim'));
  const coverage=candidate.tools.find(tool=>tool.name==='finish_task_claims').parameters.coverage.items.properties;
  assert.deepEqual(coverage.required_kind.enum,['artifact','external','execution','uncertain']);
  assert.equal(coverage.part_refs.items.type,'object');
  assert.equal(coverage.part_refs.items.properties.claim_id.type,'string');
  assert.equal(coverage.part_refs.items.properties.part_id.type,'string');
  assert(!coverage.claim_ids);
  assert.equal(coverage.part_refs.required,true);
  assert.throws(()=>candidate.dispatch('save_quality_item',{observations:[{}]},directory),/仅使用固定子项/);
  fs.writeFileSync(path.join(directory,'task-agent-staged.json'),JSON.stringify({items:[]}));
  assert(candidate.promptFor(directory).includes('不得将它换成artifact'));
  assert(review.promptFor(directory).includes('文本元描述'));
  fs.writeFileSync(path.join(directory,'task-agent-staged.json'),JSON.stringify({items:codes.slice(0,6).map(code=>({item_code:code,quality_score:{observations:[1,2,3].map(n=>({task_id:'t1',facet_code:code+n}))}}))}));
  const pending=candidate.promptFor(directory).split('当前执行状态（优先用于续接，只执行未完成阶段）：').at(-1);
  const claimsPrompt=candidate.promptFor(directory);
  assert(claimsPrompt.includes('本次固定的行为与必要条件合同：合成固定判据'));
  assert(claimsPrompt.includes('material_need仅用于P22'));
  assert(claimsPrompt.includes('不提交decision对象'));
  const nextClaim=JSON.parse(candidate.dispatch('read_saved_progress',{},directory));
  assert.equal(nextClaim.saved,'program-only');
  assert(nextClaim.next_step.includes('save_task_claim'));
  assert(nextClaim.next_step.includes('finish_task_claims'));
  assert(!claimsPrompt.includes('全部输出仍须逐处覆盖'));
  assert(!claimsPrompt.includes('独立数量、功能及型号属性分别核查'));
  assert(claimsPrompt.includes('不要求穷尽全部输出'));
  assert(claimsPrompt.includes('construction显式绑定对应回执'));
  assert(pending.includes('下一未完成任务为"t1"'));
  assert(pending.includes('先read_saved_task_facts'));
  assert(pending.includes('只为E13'));assert(pending.includes('不逐字核查全部AI过程'));
  fs.writeFileSync(path.join(directory,'candidate-task-claims.json'),JSON.stringify({t1:{claims:{g1:{},g2:{}}}}));
  const resumed=candidate.promptFor(directory).split('当前执行状态（优先用于续接，只执行未完成阶段）：').at(-1);
  assert(resumed.includes('已有2组原判断'));
  assert(resumed.indexOf('先read_task_claims')<resumed.indexOf('先read_saved_task_facts'));
  assert(resumed.includes('不能换组编号重复核查已有内容'));
  fs.writeFileSync(path.join(directory,'candidate-task-claims.json'),JSON.stringify({t1:{completion:{}}}));
  const grading=candidate.toolsFor(directory).map(tool=>tool.name);
  const nextGrade=JSON.parse(candidate.dispatch('read_saved_progress',{},directory));
  assert(nextGrade.next_step.includes('save_task_criteria'));
  assert.deepEqual(grading.filter(name=>namedTools.includes(name)),namedTools.slice(0,4));assert(!grading.includes('save_task_claim'));
  fs.writeFileSync(path.join(directory,'task-agent-staged.json'),JSON.stringify({items:[]}));
  assert(candidate.promptFor(directory).includes('再用稳定工具save_task_criteria'));
  assert.deepEqual(candidate.toolsFor(directory).find(tool=>tool.name==='save_task_criteria').parameters.item_code.enum,['P1','P2']);
  assert.deepEqual(candidate.toolsFor(directory).find(tool=>tool.name==='save_task_criteria').parameters.task_id.enum,['t1']);
  assert(candidate.promptFor(directory).includes('同一任务同一维度'));
  assert(candidate.promptFor(directory).includes('不跨维度'));
  const flatPrompt=candidate.promptFor(directory);
  assert(!flatPrompt.includes('全部位于criterion.decision内'));
  assert(!flatPrompt.includes('limitations、decision'));
  assert(flatPrompt.includes('material_need仅用于P22'));
  for(let count=1;count<8;count++){
   fs.writeFileSync(path.join(directory,'task-agent-staged.json'),JSON.stringify({items:codes.slice(0,count).map(item_code=>({item_code,quality_score:{observations:[1,2,3].map(n=>({task_id:'t1',facet_code:item_code+n}))}}))}));
   assert.deepEqual(candidate.toolsFor(directory).map(tool=>tool.name),grading);
   assert.deepEqual(candidate.toolsFor(directory).find(tool=>tool.name==='save_task_criteria').parameters.item_code.enum,codes.slice(count).filter(code=>code[0]===codes[count][0]));
   const active=candidate.toolsFor(directory).find(tool=>tool.name==='save_task_criteria').parameters;
   for(const n of [1,2,3])for(const branch of active['criterion_'+n].oneOf){
    assert.equal(Boolean(branch.properties.material_need),n===2&&active.item_code.enum.includes('P2'));
   }
  }
  assert.deepEqual(candidate.tools.find(tool=>tool.name==='save_task_criteria').parameters.item_code.enum,codes);

  fs.writeFileSync(path.join(directory,'task-agent-staged.json'),JSON.stringify({items:codes.map(item_code=>({item_code,quality_score:{observations:[1,2,3].map(n=>({task_id:'t1',facet_code:item_code+n}))}}))}));
  const prompt=candidate.promptFor(directory);
  assert(prompt.startsWith(candidate.sourceBoundary));
  assert(!prompt.includes('仍可补读和追加同一任务的新事实'));
  const finish=prompt.split('当前执行状态（优先用于续接，只执行未完成阶段）：').at(-1);
  assert(finish.includes('直接finish_analysis'));
  assert(!finish.includes('先read_saved_task_facts'));
  fs.writeFileSync(path.join(directory,'candidate-selection.json'),JSON.stringify({tasks:[{task_id:'t1',selected:true},{task_id:'t2',selected:true}]}));
  assert(candidate.toolsFor(directory).some(tool=>namedTools.includes(tool.name)));
  assert(!candidate.toolsFor(directory).some(tool=>tool.name==='save_task_claim'));
  assert.deepEqual(candidate.toolsFor(directory).find(tool=>tool.name==='save_task_criteria').parameters.task_id.enum,['t2']);
  fs.writeFileSync(path.join(directory,'candidate-selection.json'),JSON.stringify({tasks:[]}));
  assert(candidate.toolsFor(directory).some(tool=>tool.name==='save_quality_item'));
  assert(!candidate.toolsFor(directory).some(tool=>namedTools.includes(tool.name)));
  fs.writeFileSync(path.join(directory,'candidate-selection.json'),JSON.stringify({tasks:[]}));
  fs.writeFileSync(path.join(directory,'task-agent-staged.json'),JSON.stringify({items:[]}));
  const empty=candidate.promptFor(directory).split('当前执行状态（优先用于续接，只执行未完成阶段）：').at(-1);
  assert(empty.includes('仍须用save_quality_item逐项保存'));
  assert(!empty.includes('直接finish_analysis'));
  fs.writeFileSync(path.join(directory,'candidate-policy.json'),JSON.stringify({version:'zhiyongli-evidence-candidate-20261209.101',production_import_allowed:false}));
  fs.writeFileSync(path.join(directory,'candidate-selection.json'),JSON.stringify({tasks:[{task_id:'t1',selected:true}]}));
  fs.writeFileSync(path.join(directory,'task-agent-staged.json'),JSON.stringify({items:[]}));
  const batchTool=candidate.toolsFor(directory).find(tool=>tool.name==='save_task_criteria_batch');
  assert(batchTool);assert(!candidate.toolsFor(directory).some(tool=>tool.name==='save_task_criteria'));
  assert.equal(batchTool.parameters.items.maxItems,6);
  assert.deepEqual(batchTool.parameters.items.items.oneOf.flatMap(row=>row.properties.item_code.enum).sort(),codes.slice(0,6).sort());
  for(const row of batchTool.parameters.items.items.oneOf){
   const rowCodes=row.properties.item_code.enum;
   assert(!row.properties.task_id);assert(!row.properties.capability_cases);
   for(const n of [1,2,3])for(const branch of row.properties['criterion_'+n].oneOf){
    assert.equal(Boolean(branch.properties.material_need),rowCodes.length===1&&rowCodes[0]==='P2'&&n===2);
   }
  }
  assert(candidate.promptFor(directory).includes('同一任务的P/M/J可一次合交'));
  assert(!candidate.promptFor(directory).includes('E1/E2的能力案例只放顶层capability_cases'));
  assert(!candidate.promptFor(directory).includes('不再填写facet_code/items/observations'));
  assert(candidate.promptFor(directory).includes('每个item内的criterion_1/2/3'));
  fs.writeFileSync(path.join(directory,'candidate-policy.json'),JSON.stringify({version:'zhiyongli-evidence-candidate-20261210.103',production_import_allowed:false}));
  fs.writeFileSync(path.join(directory,'candidate-task-claims.json'),JSON.stringify({}));
  const savedItems=[],seen=[];
  for(const expected of [['P1'],['P2'],['M1','M2'],['J1','J2']]){
   fs.writeFileSync(path.join(directory,'task-agent-staged.json'),JSON.stringify({items:savedItems}));
   const bounded=candidate.toolsFor(directory).find(tool=>tool.name==='save_task_criteria_batch');
   assert(bounded);
   const branches=bounded.parameters.items.items.oneOf;
   assert.deepEqual(branches.flatMap(row=>row.properties.item_code.enum),expected);
   assert.equal(bounded.parameters.items.maxItems,expected.length);
   // 除任务与子项枚举外，证据、必要条件及低档/突出表现合同保持原样。
   for(const branch of branches){
    const prior=batchTool.parameters.items.items.oneOf.find(row=>row.properties.item_code.enum.includes(expected[0]));
    const withoutCode=row=>Object.fromEntries(Object.entries(row.properties).filter(([key])=>key!=='item_code'));
    assert.deepEqual(withoutCode(branch),withoutCode(prior));
   }
   assert(Buffer.byteLength(JSON.stringify(bounded.parameters))<Buffer.byteLength(JSON.stringify(batchTool.parameters)));
   seen.push(...expected);
   for(const code of expected)savedItems.push({item_code:code,quality_score:{observations:[1,2,3].map(n=>({task_id:'t1',facet_code:code+n}))}});
  }
  fs.writeFileSync(path.join(directory,'task-agent-staged.json'),JSON.stringify({items:savedItems}));
  assert(!candidate.toolsFor(directory).some(tool=>tool.name==='save_task_criteria_batch'));
  assert(candidate.toolsFor(directory).some(tool=>tool.name==='finish_task_claims'));
  fs.writeFileSync(path.join(directory,'candidate-task-claims.json'),JSON.stringify({t1:{completion:{program_only:true}}}));
  const eBatch=candidate.toolsFor(directory).find(tool=>tool.name==='save_task_criteria_batch');
  assert.deepEqual(eBatch.parameters.items.items.oneOf.flatMap(row=>row.properties.item_code.enum),['E1','E2']);
  assert.equal(eBatch.parameters.items.maxItems,2);
  assert(eBatch.parameters.items.items.oneOf[0].properties.capability_cases);
  {
   const policy=path.join(directory,'candidate-policy.json'),staged=path.join(directory,'task-agent-staged.json');
   const oldPolicy=fs.readFileSync(policy),oldStaged=fs.readFileSync(staged);
   fs.writeFileSync(policy,JSON.stringify({version:'zhiyongli-evidence-candidate-20261210.116',production_import_allowed:false}));
   const analysis={tasks:[{id:'t1',process:[{id:'f1'}]}]};
   fs.writeFileSync(staged,JSON.stringify({analysis,items:[]}));
   const intro=candidate.promptFor(directory);
   const receipt=JSON.parse(candidate.dispatch('read_saved_progress',{},directory));
   for(const text of [intro,receipt.next_step]){
    assert.doesNotMatch(text,/P1和P2分别提交|P1\/P2分别提交|不一次生成全部P\/M\/J|capability_cases留空即可/);
    assert.match(text,/优先一次合交/);
    assert.match(text,/无需读取空组/);
   }
   assert.match(intro,/不能引用本组任何产物记录/);
   assert.doesNotMatch(intro,/唯一的逐字quote/);
   const pmj=candidate.toolsFor(directory).find(tool=>tool.name==='save_task_criteria_batch');
   assert.equal(pmj.parameters.items.maxItems,6);
   for(const n of [1,2,3]){
    const fields=pmj.parameters.items.items.properties['criterion_'+n].properties;
    assert.equal(fields.scope_refs.minItems,1);
    assert.match(fields.requirements.description,/not_applicable时必须为\[\]/);
    assert.match(fields.fact_ids.description,/scored_primary_items/);
   }
   const efficiency_cases=['t1','t2'].map(task_id=>({id:'case-'+task_id,task_id,workflow_origin:'none',execution_state:'completed',
    trigger_refs:[{}],execution_refs:[{}],steps:[{state:'completed'},{state:'planned'},{state:'not_recorded'}]}));
   fs.writeFileSync(staged,JSON.stringify({analysis,items:[...savedItems,{item_code:'E1',efficiency_cases,quality_score:{observations:[1,2,3].map(n=>({task_id:'t1',facet_code:'E1'+n}))}}]}));
   const ePrompt=candidate.promptFor(directory);
   assert.match(ePrompt,/case-t1/);assert.doesNotMatch(ePrompt,/case-t2/);
   assert.match(ePrompt,/"actual_steps":1/);
   assert.match(ePrompt,/没有合格案例而要给分/);
   const only=candidate.toolsFor(directory).find(tool=>tool.name==='save_task_criteria_batch');
   assert.match(only.description,/至少两步实际承接/);
   assert.match(only.description,/capability_cases/);
   assert(!only.description.includes('P/M/J'));
   fs.writeFileSync(policy,oldPolicy);fs.writeFileSync(staged,oldStaged);
  }
  seen.push('E1','E2');assert.deepEqual(seen,codes);
  const boundedPrompt=candidate.promptFor(directory);
  assert(boundedPrompt.includes('P1和P2分别提交'));
  assert(!boundedPrompt.includes('同一任务的P/M/J可一次合交全部'));
  fs.writeFileSync(path.join(directory,'task-agent-staged.json'),JSON.stringify({items:[]}));
  fs.writeFileSync(path.join(directory,'candidate-policy.json'),JSON.stringify({version:'zhiyongli-evidence-candidate-20261210.102',production_import_allowed:false}));
  assert.deepEqual(candidate.toolsFor(directory).find(tool=>tool.name==='save_task_criteria_batch'),batchTool);
  fs.unlinkSync(path.join(directory,'candidate-selection.json'));
  const reads=path.join(directory,'reads');fs.mkdirSync(reads,{recursive:true});
  fs.writeFileSync(path.join(reads,'candidate-task_context-program.json'),JSON.stringify({result:{scope:'text_navigation_with_selected_occurrences',navigation_rows:Array.from({length:100},(_,i)=>['g'+i])}}));
  assert.equal(candidate.toolsFor(directory).find(tool=>tool.name==='save_source_dispositions').parameters.items.maxItems,40);
  fs.writeFileSync(path.join(directory,'candidate-policy.json'),JSON.stringify({version:'zhiyongli-evidence-candidate-20261210.103',production_import_allowed:false}));
  assert.equal(candidate.toolsFor(directory).find(tool=>tool.name==='save_source_dispositions').parameters.items.maxItems,100);
  fs.writeFileSync(path.join(directory,'candidate-selection.json'),JSON.stringify({tasks:[{task_id:'t1',selected:true}]}));
  fs.writeFileSync(path.join(directory,'task-agent-staged.json'),JSON.stringify({items:savedItems}));
  fs.writeFileSync(path.join(directory,'candidate-task-claims.json'),JSON.stringify({}));
  const assertionLimits=contract=>contract.toolsFor(directory).find(tool=>tool.name==='save_task_claim').parameters.claim.oneOf.map(branch=>branch.properties.parts.maxItems);
  assert.deepEqual(assertionLimits(candidate),[4,0,4]);
  assert(candidate.promptFor(directory).includes('assertion的parts为1至4项'));
  assert(!candidate.promptFor(directory).includes('assertion的parts恰好1项'));
  reviewFocus='observation:E1:t1:E13';reviewTargets=[reviewFocus];claimPending=true;
  assert.deepEqual(assertionLimits(review),[4,0,4]);
  assert(review.promptFor(directory).includes('及1至4项parts'));
  assert(!review.promptFor(directory).includes('及恰好1项parts'));
  fs.writeFileSync(path.join(directory,'candidate-policy.json'),JSON.stringify({version:'zhiyongli-evidence-candidate-20261210.102',production_import_allowed:false}));
  assert.deepEqual(assertionLimits(candidate),[1,0,1]);assert.deepEqual(assertionLimits(review),[1,0,1]);
  for(const contract of [candidate,review])assert(!contract.toolsFor(directory).some(tool=>tool.name==='read_records'));
  fs.writeFileSync(path.join(directory,'candidate-policy.json'),JSON.stringify({version:'zhiyongli-evidence-candidate-20261210.107',production_import_allowed:false}));
  for(const contract of [candidate,review]){
   const reader=contract.toolsFor(directory).find(tool=>tool.name==='read_records');
   assert(reader);assert.equal(reader.parameters.windows.maxItems,40);
   assert(contract.promptFor(directory).includes('@source:0'));
   assert(contract.toolsFor(directory).find(tool=>tool.name==='save_task_claim').description.includes('@source:0'));
  }
 }finally{fs.rmSync(directory,{recursive:true,force:true});}
}finally{child.execFileSync=original;}
console.log('隔离候选合同检查通过');
