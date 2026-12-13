/** 当前页交付具体判据，旧冻结提示与全部通用规则保持。 */
const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const {execFileSync}=require('node:child_process');
const compact=require('./candidate_compact_contract.cjs');

test('115不提前展开其他判据，全部通用规则与当前页核心锚点保留',()=>{
 const directory=fs.mkdtempSync(path.join(os.tmpdir(),'zy-review-page-'));
 try{
  fs.mkdirSync(path.join(directory,'implementation'));
  const policy=JSON.parse(execFileSync(process.env.ZHIYONGLI_REBUILD_PYTHON||'python3',
   ['-B','-m','tools.zhiyongli.rebuild.candidate_decision'],{encoding:'utf8'}));
  const focus={target_id:'task:t1',stage:{kind:'task',task_id:'t1'},criterion_codes:['P11','M11','J11','E12']};
  const write=version=>fs.writeFileSync(path.join(directory,'candidate-policy.json'),JSON.stringify({version}));
  write('zhiyongli-evidence-candidate-20261210.114');
  const old=compact.reviewPrompt(directory,focus,'来源边界。');
  const oldStart='当前任务本会话可能处理的判据合同摘录（全部通用规则保持，其他判据的锚点不在本次展开）：';
  assert.ok(old.includes(oldStart));
  assert.deepEqual(JSON.parse(old.split(oldStart)[1].split('\n')[0]).gates,
   Object.fromEntries(focus.criterion_codes.map(code=>[code,policy.gates[code]])));
  write('zhiyongli-evidence-candidate-20261210.115');
  const current=compact.reviewPrompt(directory,focus,'来源边界。');
  const common=JSON.parse(current.split('全部通用判定规则保持：')[1].split('\n')[0]);
  assert.deepEqual(common.rules,policy.rules);
  assert.equal(common.version,policy.version);
  assert.equal(common.gates,undefined);assert.equal(common.required_core,undefined);
  assert.ok(current.includes('criterion.anchors[3]'));assert.ok(!current.includes(oldStart));
  assert.ok(current.includes('已捕获的本人输入、反例或事实关系仍有实质未决'));
 }finally{fs.rmSync(directory,{recursive:true,force:true});}
});
