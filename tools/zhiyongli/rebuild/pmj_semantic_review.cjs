/** 一次限定范围的语义复核；原始观察保留，其他任务不进入重判。 */
const base=require('./pmj_calibrated_contract.cjs');
const {execFileSync}=require('node:child_process');
const path=require('node:path');
const observation=base.tools[0].parameters.observations.items;
function call(directory,operation,args){
  try{return execFileSync(process.env.ZHIYONGLI_REBUILD_PYTHON||'python3',['-B','-m','tools.zhiyongli.rebuild.pmj_semantic_review',directory],{
    cwd:path.join(directory,'implementation'),input:JSON.stringify({operation,args}),encoding:'utf8',timeout:30000,maxBuffer:512000,stdio:['pipe','pipe','pipe']}).trim();
  }catch(error){throw new Error(String(error.stderr||'').trim().split('\n').at(-1)||'语义复核提交失败');}
}
module.exports={...base,maxRequests:1,phase:'pmj_semantic_review',
  tools:[{name:'finish_analysis',description:'一次提交targets中的七条观察，其余观察保持原样。',parameters:{observations:{type:'array',required:true,items:{...observation,properties:{...observation.properties,report_id:{type:'string',required:true}}}}}}],
  promptFor:directory=>call(directory,'packet',{}),
  dispatch:(name,args,directory)=>{if(name!=='finish_analysis')throw new Error('未知复核工具');return call(directory,'finish',args);},
  systemPrompt:base.systemPrompt+`\n这是一次独立的行为归属复核，仅检查targets中的七条疑点，不预设升降或保留。每个target给出current原观察和原文；返回相同report_id/task_id/facet_code，按该target的check.case_ids引用，并按rubric评判实际存在的行为。
重点区分：询问某个答案不等于本人已作出有依据的判断；要求AI查资料、追问流程或列举待选类别，不能自动证明本人提供了适配材料或已作出技术取舍。未来“截图我自己搞定”是分工安排，不能算截图已提供。未观察到对应行为属于unobservable，level=null；不能因没材料、没判断或没核验而补等级2。已经观察到的基本质量才可给2，不要求用户亲自完成AI可以承担的分析。核验设计可评设计本身，不要求执行后才有分；但普通检索或需求澄清不自动构成针对某个主张的核验设计。未要求用户额外检查、比较或自行提供本来无需提供的资料。若原判断成立，可以原样保留。
只核对这些归属和阶段问题，不对其他已评观察重新评分。一次提交后结束，不追加请求。`
};
