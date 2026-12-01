/** 交付评分工具：一个分项一次提交，复用既有来源、判据与算分校验。 */
const base=require('./period_contract.cjs');
function toolsFor(directory){
 const tools=base.toolsFor(directory);
 const behaviors=tools.find(tool=>tool.name==='save_period_behaviors');
 const item=tools.find(tool=>tool.name==='save_period_item');
 return [...tools.filter(tool=>!['save_period_behaviors','save_period_item'].includes(tool.name)),
  {name:'assess_period_item',description:'一次保存当前分项的质量主张与分项结论，成功后回执提供下一项。没有可评依据时behaviors为空，item保留无数值状态。',
   parameters:{behaviors:behaviors?{...behaviors.parameters.items,minItems:0}:{type:'array',items:{type:'json'},maxItems:0,required:true},item:item.parameters.item}},
  ];
}
function dispatch(name,args,directory){
 if(name!=='assess_period_item')return base.dispatch(name,args,directory);
 return base.dispatch('assess_period_item',args,directory);
}
const promptFor=()=>`先read_period读取当前分项、判据和已保存结果；再read_period_facts逐页读齐材料。恢复时也重新读取事实，已保存分项保持原样，只继续remaining_items。
仅评价当前active_item_code，调用assess_period_item一次提交{behaviors,item}。behaviors最多3条，每条{id,item_code,fact_ids,effect,reason,context_fact_ids,counter_fact_ids,responsibility,limitations}；item按工具schema填写，behavior_ids对应本项主张ID。fact_ids只能选工具允许的本人事实；AI结果与条件放context_fact_ids，不能代替本人行为。争议事实已从可选菜单排除，原争议仍保留供核对。
同一事实可说明不同质量属性，但不能跨项复制同一理由或同一因果作用。每条reason一两句说明实际质量；未来功能不是已发生反馈、采用或复用，AI自主执行不归本人。不为填满四维编造行为。
70为相称有效，80有贴合条件的明确优势，90/100须有更强可核质量。60及以下须有可知、可控、替代方案及具体影响的归责依据；责任字段选择对应事实，无不足时null。缺少高档正证不是缺陷。
scored须有合规本人主张及固定档位；无依据用unobservable、归属未决unattributed、争议needs_review、技术未完data_pending，均无score，不补零。不能以没出错或AI已完成凑70。summary、band_reason简明说明表现与依据，不比较想象中的额外工作。正常澄清、合理探索、成熟方法、来源缺失不算本人缺陷。
assess_period_item成功回执已提供下一项，直接继续，不重复读取规则或事实。校验失败时本次行为与分项均未保存，按具体错误修正后完整重发当前项；不能跳过。next_item_code为null后finish_analysis给全期可读结论及真实限制。总分与月评级由程序计算，不输出思维链。`;
module.exports={...base,toolsFor,dispatch,promptFor};
