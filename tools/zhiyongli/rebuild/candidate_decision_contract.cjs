/** 候选的先行为、后条件合同；语义说明从本次冻结Python实现读取。 */
const path=require('node:path');
const {execFileSync}=require('node:child_process');
const s={type:'string',minLength:1,pattern:'\\S',required:true};
const choice=values=>({...s,enum:values});
const object=properties=>({type:'object',additionalProperties:false,properties,required:true});
const refs={...require('./process_schema.cjs').properties.tasks.items.properties.goal_refs,maxItems:3,required:true};
const explanation={...s,maxLength:500};
const materialNeed=object({basis:choice(['task_specific_content','provided_input_content','no_existing_content_needed','unclear']),
 explanation:{...explanation,description:'只核当前任务要什么具体内容及为何需要，不先问由谁准备。型号、版本、当前数据或文件内容等实际需要不因AI检索或本人未上传而消失；仅目标名称不是已提供背景。普通常识或原创任务确无需既有内容时说明依据。'},refs:{...refs,minItems:1}});
const decision=object({applicability:choice(['applicable','not_applicable','unknown']),applicability_reason:explanation,scope_refs:refs,
 behavior_status:choice(['observed','unobserved']),behavior_kind:s,
 behavior_description:{...explanation,description:'不适用或unobserved也须说明当前没有哪类行为或为何不适用，不能留空；不编造行为'},behavior_refs:refs,
 requirements:{type:'array',maxItems:3,required:true,items:object({condition:{...s,maxLength:300},need_basis:choice(['criterion','user_requirement','observed_context']),
  assessment:choice(['met','observed_partial','unknown']),support_refs:refs,explanation})},
 performance:choice(['ordinary','attributable_gap','exceptional']),gap_level:{oneOf:[{type:'null'},{type:'integer',enum:[0,1]}],required:true}});
const selector=object({fact_id:s,ref_index:{type:'integer',minimum:0,required:true,description:'该事实refs数组的从0开始的索引；只取本条实际引用'}});
const factRefs={type:'array',required:true,maxItems:3,description:'每个对象只引用一条原文；复制reference_selectors中的{fact_id,ref_index}或已读event_id/span_id。不接受整条事实编号字符串，不隐式展开其多个引用。',items:{oneOf:[
 selector,
 require('./process_schema.cjs').properties.tasks.items.properties.goal_refs.items
]}};
const wireDecision=JSON.parse(JSON.stringify(decision));
wireDecision.properties.material_need={...JSON.parse(JSON.stringify(materialNeed)),required:false,
 description:'仅P22必填的独立机会核对，其他判据不提交。task_specific_content/provided_input_content对应applicable；no_existing_content_needed对应not_applicable；unclear对应unknown。本人是否提供材料由behavior_status另核，不据此反推任务无资料需要。'};
wireDecision.properties.material_need.properties.refs={...factRefs,minItems:1};
wireDecision.properties.scope_refs=factRefs;wireDecision.properties.behavior_refs=factRefs;
wireDecision.properties.requirements.items.properties.support_refs=factRefs;
wireDecision.properties.requirements.items.properties.condition={...s,maxLength:300,description:'need_basis=criterion时填写@core，程序原样展开本判据完整required_core；其他条件仍写当前实际要求'};
// 工具只接收有意义的字段组合；内部仍保留原gap_level=null合同。
const regular=JSON.parse(JSON.stringify(wireDecision));
regular.properties.performance=choice(['ordinary','exceptional']);delete regular.properties.gap_level;
const attributable=JSON.parse(JSON.stringify(wireDecision));
attributable.properties.performance={const:'attributable_gap',required:true};
attributable.properties.gap_level={type:'integer',enum:[0,1],required:true};
const toolDecision={oneOf:[regular,attributable],required:true};
function policyText(directory,selection=false){
 const implementation=path.join(directory,'implementation');
 const pythonPath=[implementation,path.resolve(__dirname,'../../..'),process.env.PYTHONPATH||'']
  .filter(Boolean).join(path.delimiter);
 return execFileSync(process.env.ZHIYONGLI_REBUILD_PYTHON||'python3',['-B','-m','tools.zhiyongli.rebuild.candidate_decision',...(selection?['--selection-scope']:[])],{
  cwd:implementation,env:{...process.env,PYTHONPATH:pythonPath},encoding:'utf8',timeout:60000,maxBuffer:64000,stdio:['ignore','pipe','pipe']}).trim();
}
module.exports={decision,wireDecision,toolDecision,caseFactSelector:{oneOf:[s,selector]},policyText,selectionText:directory=>policyText(directory,true)};
