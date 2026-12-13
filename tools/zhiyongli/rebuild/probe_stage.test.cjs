const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const {guardStage}=require('./probe_stage.cjs');
test('业务阶段检查点在HTTP发送前绑定事实，不影响原生产合同',t=>{
 const root=fs.mkdtempSync(path.join(os.tmpdir(),'stage-boundary-'));t.after(()=>fs.rmSync(root,{recursive:true}));
 const state={requests:3,resume_requests:10,business_stage:{name:'selection'}};
 const contract={stageFor:()=>({name:'claims',task_id:'t1'})};
 for(const name of ['candidate-selection.json','task-agent-staged.json'])fs.writeFileSync(path.join(root,name),'{}');
 assert.doesNotThrow(()=>guardStage({},state,root));
 assert.doesNotThrow(()=>guardStage({stageFor:()=>state.business_stage},state,root));
 assert.throws(()=>guardStage(contract,{...state,pending_request:3},root),/已收口/);
 assert(!fs.existsSync(path.join(root,'stage-boundary.json')));
 assert.throws(()=>guardStage(contract,state,root),{name:'StageCheckpointError'});
 const proof=JSON.parse(fs.readFileSync(path.join(root,'stage-boundary.json')));
 assert.equal(proof.request_sent,false);assert.equal(proof.requests,3);assert.equal(proof.cumulative_requests,13);
 assert.equal(Object.keys(proof.files).length,2);assert.deepEqual(proof.before,state.business_stage);
 assert.deepEqual(proof.after,contract.stageFor());assert.equal(state.requests,3);
});
test('复核阶段切换绑定原输入及已存判断，不能重置或发送下一请求',t=>{
 const root=fs.mkdtempSync(path.join(os.tmpdir(),'review-boundary-'));t.after(()=>fs.rmSync(root,{recursive:true}));
 for(const name of ['candidate-review-input.json','candidate-review-staged.json'])fs.writeFileSync(path.join(root,name),'{}');
 const before={name:'review_context',kind:'observation',task_id:'t1',item_code:'P1'};
 const after={...before,item_code:'P2'},state={requests:3,resume_requests:49,business_stage:before};
 assert.throws(()=>guardStage({phase:'candidate_independent_review',stageFor:()=>after},state,root),{name:'StageCheckpointError'});
 const proof=JSON.parse(fs.readFileSync(path.join(root,'stage-boundary.json')));
 assert.equal(proof.version,'zhiyongli-review-checkpoint-20261209.1');assert.equal(proof.cumulative_requests,52);
 assert.equal(proof.request_sent,false);assert.deepEqual(Object.keys(proof.files).sort(),['candidate-review-input.json','candidate-review-staged.json']);
});
test('111同任务阶段已刷新工具后保留检查点和实际会话，不重读或清零预算',t=>{
 const root=fs.mkdtempSync(path.join(os.tmpdir(),'same-task-stage-'));t.after(()=>fs.rmSync(root,{recursive:true}));
 for(const name of ['candidate-selection.json','task-agent-staged.json','candidate-task-claims.json'])fs.writeFileSync(path.join(root,name),'{}');
 fs.writeFileSync(path.join(root,'candidate-policy.json'),JSON.stringify({version:'zhiyongli-evidence-candidate-20261210.111'}));
 const state={requests:5,resume_requests:40,business_stage:{name:'task_grades',task_id:'t1'},
  tool_loadout_transitions:[{request:5,after:['save_task_claim','finish_task_claims']}]};
 const contract={phase:'candidate_assessment',stageFor:()=>({name:'task_claims',task_id:'t1'})};
 assert.doesNotThrow(()=>guardStage(contract,state,root));
 assert.deepEqual(state.business_stage,contract.stageFor());assert.equal(state.requests+state.resume_requests,45);
 assert.equal(state.business_stage_transitions.length,1);assert(!fs.existsSync(path.join(root,'stage-boundary.json')));
 const proof=JSON.parse(fs.readFileSync(path.join(root,state.business_stage_transitions[0].file)));
 assert.equal(proof.cumulative_requests,45);assert.equal(proof.same_context,true);assert.equal(proof.source_read_qualification_granted,false);
 assert.equal(Object.keys(proof.files).length,3);
 state.requests=6;state.tool_loadout_transitions.push({request:6,after:['save_task_criteria_batch']});
 contract.stageFor=()=>({name:'task_grades',task_id:'t1'});
 assert.doesNotThrow(()=>guardStage(contract,state,root));assert.equal(state.business_stage_transitions.length,2);
 assert.equal(state.requests+state.resume_requests,46);
});
test('旧版、不同任务、独立复核或工具未刷新仍保存原上下文切换边界',t=>{
 for(const kind of ['legacy','different-task','independent-review','not-refreshed']){
  const root=fs.mkdtempSync(path.join(os.tmpdir(),'stage-isolation-'));t.after(()=>fs.rmSync(root,{recursive:true}));
  for(const name of ['candidate-selection.json','task-agent-staged.json','candidate-review-input.json','candidate-review-staged.json'])fs.writeFileSync(path.join(root,name),'{}');
  fs.writeFileSync(path.join(root,'candidate-policy.json'),JSON.stringify({version:`zhiyongli-evidence-candidate-20261210.${kind==='legacy'?110:111}`}));
  const state={requests:5,resume_requests:40,business_stage:{name:'task_grades',task_id:'t1'},
   tool_loadout_transitions:[{request:kind==='not-refreshed'?4:5,after:['save_task_claim','finish_task_claims']}]};
  const contract={phase:kind==='independent-review'?'candidate_independent_review':'candidate_assessment',
   stageFor:()=>({name:'task_claims',task_id:kind==='different-task'?'t2':'t1'})};
  assert.throws(()=>guardStage(contract,state,root),{name:'StageCheckpointError'});
  assert(!state.business_stage_transitions);assert.equal(state.requests+state.resume_requests,45);
 }
});
