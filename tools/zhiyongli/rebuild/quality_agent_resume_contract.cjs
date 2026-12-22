/** 恢复只调整导航提示，保持正式质量工具、准则和旧封口复用指纹。 */
const base=require('./quality_agent_contract.cjs');
const freshStart='先task_overview获取本周期来源状态与最终规则。';
const resumedStart='从已保存检查点继续：先read_saved_progress';
const closeStart='八个子项都已保存，本次只做报告收口：';
const finishStart='全部八项保存后finish_analysis，';

module.exports={...base,promptFor(directory){
  const original=base.promptFor(directory);
  if(!original.startsWith(resumedStart)&&!original.startsWith(closeStart))return original;
  const lines=original.split('\n');
  // 只替换精确已知的开场；基准提示以后变更且结构不同则原样回退。
  if(!lines[1]?.startsWith(freshStart))return original;
  if(original.startsWith(closeStart)){
    const finish=original.lastIndexOf(finishStart);
    if(finish===-1)return original;
    return lines[0]+'必要时只定向补读核对摘要事实。\n'+original.slice(finish);
  }
  return lines[0]+'针对缺项才补看目录、来源变化、已核缓存或原文，核实本期反馈，不从头遍历。不继承旧分数，不降低下列取证要求。\n'+lines.slice(2).join('\n');
}};
