/** 仅对齐六份试评的解释口径，共用一次模型请求，不重新评分。 */
const {execFileSync}=require('node:child_process');const path=require('node:path');
const s={type:'string',required:true};const arr={type:'array',items:{type:'string'},required:true};
const item={type:'object',additionalProperties:false,properties:{item_code:{...s,enum:['E1','E2']},summary:s,band_reason:s,limitations:arr}};
const report={type:'object',additionalProperties:false,properties:{id:s,summary:s,items:{type:'array',items:item,required:true},
 cases:{type:'array',required:true,items:{type:'object',additionalProperties:false,properties:{id:s,trigger:s,capability_name:s}}}}};
function call(directory,operation,args){return execFileSync(process.env.ZHIYONGLI_REBUILD_PYTHON||'python3',['-B','-m','tools.zhiyongli.rebuild.efficiency_alignment',directory],{
 cwd:path.join(directory,'implementation'),input:JSON.stringify({operation,args}),encoding:'utf8',timeout:30000,maxBuffer:256000,stdio:['pipe','pipe','pipe']}).trim();}
module.exports={MODEL:'deepseek-v4.1-flash-local',...require('./exposure.cjs'),api:'openai-completions',contextWindow:131072,
 maxOutputTokens:32768,minimumOutputTokens:32768,maxRequests:1,maxElapsedMs:300000,maxToolErrors:1,phase:'efficiency_wording_alignment',
 tools:[{name:'finish_analysis',description:'提交六份说明对齐；程序禁止改分、改P/M/J、增删案例或原文。',parameters:{reports:{type:'array',items:report,required:true}}}],
 dispatch:(name,args,directory)=>{if(name!=='finish_analysis')throw new Error('未知工具');return call(directory,'finish',args);},
 promptFor:directory=>call(directory,'packet',{}),
 systemPrompt:`你只对齐六份已核对报告的解释口径，不重新评分、取证或重复分析，不输出内部思维链。用finish_analysis一次提交全部六份。
保留可核正面事实与现有分数。summary和band_reason每段控制在120字以内；band_reason只说明本档已有质量依据，删除所有“未达90/100”等相邻档推演，不以未记录的额外步骤、主动选型、原创、本人沉淀、人工触发作为上限。AI自动选择、采用外部既有Skill、AI本次组织均可形成有效使用，不是本人不足。limitations只写影响事实范围的真实限制，不把“自动使用/并非原创”列为缺陷；最多三条。
案例trigger只改触发解释，不改事实。trigger_mode=activation_observed必须写“已观察到能力激活，具体触发措辞未证实”，不能再断言用户以某句话触发；agent_selected明确AI按任务自动选用；standing_delegation写已有持续委托；其他方式沿用既有证据。本人既定、外部既有、AI本次组织只是来源区别，不能作为评分高低理由。
capability_name使用准确简短的实际能力名。实际只执行交付包组装时，名称应为交付包组装流程，不能用包内清洗、评分等整条业务链名称冒充已执行的工作流。不得增加新事实、改变执行状态、声称完成未确认的步骤或写成功通知。读者应能从明确正证理解80等已评档位，毋需编造未获更高分的原因。所有说明用自然中文，别输出路径、内部编号或英文枚举。`
};
