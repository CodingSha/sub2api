/** 统一校准最高等级；不改变分值映射，不传旧等级给模型。 */
const base=require('./quality_contract.cjs');
const s={type:'string',required:true};const arr={type:'array',items:{type:'string'},maxItems:8,required:true};
const excellence={oneOf:[{type:'null'},{type:'object',additionalProperties:false,properties:{
 baseline:s,baseline_refs:arr,improvement:s,why_exceptional:s,source_id:s,quote:{...s,minLength:8,maxLength:300}}}],required:true};
const tools=base.tools.map(tool=>({...tool,parameters:{observations:{...tool.parameters.observations,
 items:{...tool.parameters.observations.items,properties:{...tool.parameters.observations.items.properties,excellence}}}}}));
module.exports={...base,tools,phase:'quality_top_anchor_calibration',maxRequests:2,maxToolErrors:2,
 systemPrompt:base.systemPrompt+`\n本次使用20261130.2校准后的规则，必须以用户消息rubric为准。没有旧分数或旧等级，不猜测谁应升降。统一重判checks，完成一次即结束。
最关键的边界：准确、充分、相称地完成当前要求是等级3（良好），不自动达到等级4。等级4是有原文证明的突出实际改善；简单任务也可有突出改善，但工具多、步骤完整、有独立校验、正常返回、检查通过、零偏差均不能单独证明卓越。
每条观察必须带excellence。非等级4时excellence=null。等级4须填写：baseline说明本任务常规相称做法或已有做法，并给baseline_refs；improvement说明实际发生的突出改善；why_exceptional说明为何超出正常完成及为何属于当前判据；source_id与quote给出改善的决定性原句。quote须逐字复制sources.text中唯一出现的8至300字原文，不写评审摘要，不猜省时/成本/基线实验。
同一任务的一项突出改善只主归一个判据。不要把“独立校验”或“解决OOM”等同一优点换词后在六项都给最高。程序会拒绝同一任务重复使用同一改善原句；同一事实的其他属性仍可按其普通质量评到等级3。只有独立、不同的实际改善才可分别支撑多个最高等级。
不要因为看不到后续交付、案例少或原文部分缺失而扣表现分。只评价当前有据阶段，覆盖另行展示。用户及时纠正AI误用不算用户选型不当；打包任务不要求运行包内业务流程。最高改善无法证明时按已证普通质量判断，不以缺证当低分，也不为了避免同分编造差异。`
};
