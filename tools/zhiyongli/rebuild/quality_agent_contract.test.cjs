/** 程序故障保持明确错误码，普通校验错误保留原义。 */
const assert=require('node:assert/strict');
const child=require('node:child_process');
const original=child.execFileSync;
let error;
child.execFileSync=()=>{throw error;};
try {
  const contract=require('./quality_agent_contract.cjs');
  for(const code of ['ETIMEDOUT','ENOBUFS','ENOENT']) {
    error=Object.assign(new Error('合成程序故障'),{code,stderr:''});
    assert.throws(()=>contract.dispatch('finish_analysis',{},'/fixture'),new RegExp('TOOL_EXECUTION_FAILURE:'+code));
  }
  for(const type of ['ModuleNotFoundError','ImportError','KeyError','TypeError','AttributeError']) {
    error=Object.assign(new Error('合成程序故障'),{status:1,stderr:`trace\n${type}: synthetic failure\n`});
    assert.throws(()=>contract.dispatch('task_overview',{},'/fixture'),/TOOL_EXECUTION_FAILURE:CONTRACT:task_overview/);
  }
  error=Object.assign(new Error('合成校验失败'),{status:1,stderr:'trace\nValueError: 真实引用未交付\n'});
  assert.throws(()=>contract.dispatch('finish_analysis',{},'/fixture'),/ValueError: 真实引用未交付/);
} finally {child.execFileSync=original;}
console.log('质量工具执行错误分类通过');

const fs=require('node:fs');
const os=require('node:os');
const path=require('node:path');
const contract=require('./quality_agent_contract.cjs');
const recovery=require('./quality_agent_resume_contract.cjs');
const directory=fs.mkdtempSync(path.join(os.tmpdir(),'quality-prompt-'));
try {
  const fresh=contract.promptFor(directory);
  assert.match(fresh,/^先task_overview/);
  assert.equal(recovery.promptFor(directory),fresh);
  for(const key of Object.keys(contract).filter(key=>key!=='promptFor')) assert.equal(recovery[key],contract[key]);
  fs.writeFileSync(path.join(directory,'resume-parent.json'),'{}');
  const resumed=recovery.promptFor(directory);
  assert.match(resumed,/^从已保存检查点继续：先read_saved_progress/);
  assert.doesNotMatch(resumed,/先task_overview|read_source_changes\(cursor=0\)|read_cached_tasks\(cursor=0\)/);
  assert.match(resumed,/每次响应最多提交一个save_quality_item/);
  assert.match(resumed,/所需事实引用和判据处置不得省略/);
  assert.match(resumed,/输出截断不是员工缺证/);
  assert.equal(resumed.slice(resumed.indexOf('不是重评旧报告')),fresh.slice(fresh.indexOf('不是重评旧报告')));
  fs.writeFileSync(path.join(directory,'task-agent-staged.json'),JSON.stringify({items:Array.from(
    {length:8},(_,i)=>({item_code:['P1','P2','M1','M2','J1','J2','E1','E2'][i]}))}));
  const close=recovery.promptFor(directory);
  assert.match(close,/只做报告收口.*pending_facts.*finish_analysis/);
  assert.doesNotMatch(close,/先task_overview|read_source_changes|read_cached_tasks|save_quality_item/);
  assert.match(close,/未确认采纳不得写成已采纳或已纠正/);
  const bounded=recovery.promptFor(directory);
  assert.ok(!bounded.includes('整份报告合成一次输出'), '八项齐备只收口，不重评');
} finally {
  fs.rmSync(directory,{recursive:true,force:true});
}
console.log('质量评审新作业、续跑、八项齐备收口入口分流通过');
