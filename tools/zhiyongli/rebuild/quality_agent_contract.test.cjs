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
