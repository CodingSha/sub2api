/** 仅提示真实持久进度；不产生事实、不改变工具准入或评分合同。 */
const fs=require('node:fs'),path=require('node:path');
const VERSION='zhiyongli-evidence-candidate-20261210.116';
const reads=new Set(['task_overview','read_source_batch','read_source_group','read_request_contexts',
 'read_task_context','read_records','read_record','search_all_sources','search_task_sources',
 'search_execution_results','read_selection_candidates','save_source_dispositions','save_source_page']);
function load(directory,name,fallback){
 const file=path.join(directory,name);
 return fs.existsSync(file)?JSON.parse(fs.readFileSync(file,'utf8')):fallback;
}
function enabled(directory){return load(directory,'candidate-policy.json',{}).version===VERSION;}
function selection(directory){
 const saved=load(directory,'task-agent-staged.json',{});
 const pending=load(directory,'task-reading-progress.json',[]);
 const dispositions=load(directory,'source-dispositions.json',{});
 const state=load(directory,'run-state.json',{});
 const used=(state.resume_requests||0)+(state.requests||0);
 return `持久检查点：已存导航处置${Object.keys(dispositions).length}组，已存任务${(saved.analysis?.tasks||[]).length}个，未保存阅读锚点${pending.length}个，累计已发送${used}/100次模型请求（不表示全部成功）。`
  +'先保存当前已核的本人要求、实际反馈及结果边界，再补能改变判断的必要原文；不要等全期所有目标读完才save_task_process。'
  +'恢复时以这些已存事实及实际剩余导航为准，不从全期目录重新开始。阅读不自动形成事实；未读不能冒称缺证，不为节省请求编造事实、代表性或评分。';
}
function afterRead(directory,name){
 return enabled(directory)&&!fs.existsSync(path.join(directory,'candidate-selection.json'))&&reads.has(name)
  ? selection(directory):'';
}
function decorate(tool,directory){
 const hint=afterRead(directory,tool.name);
 // 动态工具说明不属于证据读取回执，不能把进度提示拼进已签名的原文结果。
 return hint?{...tool,description:tool.description+'\n'+hint}:tool;
}
function forPrompt(directory,grading,pendingClaim){
 if(!enabled(directory))return '';
 if(!fs.existsSync(path.join(directory,'candidate-selection.json')))return selection(directory);
 if(pendingClaim)return '';
 const next=grading.pending(directory);
 if(!next)return '';
 const codes=grading.pendingCodes(directory,next.codes);
 return `当前实际提交批次：task_id=${JSON.stringify(next.task_id)}，item_code仅${JSON.stringify(codes)}，最多${codes.length}项。`
  +'只提交当前枚举，不加入尚未开放的E项、其他任务或已保存项；当前批次完成后按更新枚举继续，其他判据并未删除。';
}
module.exports={afterRead,decorate,forPrompt};
