/** 业务阶段变化只在下一请求发送前形成检查点，不中断在途请求。 */
const fs=require('node:fs');
const path=require('node:path');
const {createHash}=require('node:crypto');
function guardStage(contract,state,directory){
 if(!contract.stageFor)return;
 const next=contract.stageFor(directory);
 if(JSON.stringify(next)===JSON.stringify(state.business_stage))return;
 if(state.pending_request||!Number.isSafeInteger(state.requests)||state.requests<1)
  throw new Error('业务阶段检查点须在已收口请求之后');
 const files={};
 const review=contract.phase==='candidate_independent_review';
 const required=review?['candidate-review-input.json','candidate-review-staged.json']:['candidate-selection.json','task-agent-staged.json'];
 for(const name of [...required,'candidate-task-claims.json']){
  const target=path.join(directory,name);
  if(fs.existsSync(target))files[name]=createHash('sha256').update(fs.readFileSync(target)).digest('hex');
 }
 if(required.some(name=>!files[name]))throw new Error('业务阶段检查点缺少冻结事实、选材或复核判断');
 const before=state.business_stage,policy=path.join(directory,'candidate-policy.json');
 const version=fs.existsSync(policy)?JSON.parse(fs.readFileSync(policy)).version:'';
 const [date,revision]=(version||'').replace('zhiyongli-evidence-candidate-','').split('.');
 const enabled=version.startsWith('zhiyongli-evidence-candidate-')&&(date>'20261210'||date==='20261210'&&Number(revision)>=111);
 const refreshed=state.tool_loadout_transitions?.at(-1);
 const expected=next?.name==='task_claims'?['save_task_claim','finish_task_claims']:['save_task_criteria_batch'];
 if(enabled&&contract.phase==='candidate_assessment'&&before?.task_id&&before.task_id===next?.task_id&&before.name!==next.name&&
    ['task_claims','task_grades'].includes(before.name)&&['task_claims','task_grades'].includes(next.name)&&
    refreshed?.request===state.requests&&Array.isArray(refreshed.after)&&expected.every(name=>refreshed.after.includes(name))){
  if(before.name==='task_claims'&&!files['candidate-task-claims.json'])throw new Error('产出核查收口缺少持久检查点');
  state.business_stage_transitions??=[];
  const file='stage-transition-'+state.requests+'-'+(state.business_stage_transitions.length+1)+'.json';
  const proof={version:'zhiyongli-same-task-stage-20261210.1',request_sent:false,before,after:next,
   requests:state.requests,cumulative_requests:state.requests+(state.resume_requests||0),files,
   same_context:true,source_read_qualification_granted:false};
  fs.writeFileSync(path.join(directory,file),JSON.stringify(proof),{mode:0o600,flag:'wx'});
  state.business_stage_transitions.push({file,sha256:createHash('sha256').update(fs.readFileSync(path.join(directory,file))).digest('hex')});
  state.business_stage=next;
  return;
 }
 fs.writeFileSync(path.join(directory,'stage-boundary.json'),JSON.stringify({
  version:review?'zhiyongli-review-checkpoint-20261209.1':'zhiyongli-stage-checkpoint-20261208.1',request_sent:false,
  before:state.business_stage,after:next,requests:state.requests,
  cumulative_requests:state.requests+(state.resume_requests||0),files,
 }),{mode:0o600,flag:'wx'});
 const error=new Error('业务阶段已变更；下一请求发送前保留检查点，以当前阶段重新建立上下文');
 error.name='StageCheckpointError';throw error;
}
exports.guardStage=guardStage;
