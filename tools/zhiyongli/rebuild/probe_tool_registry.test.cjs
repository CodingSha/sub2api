const assert=require('node:assert/strict');
const test=require('node:test');
const {loadout,scopeLoadout}=require('./probe_tool_registry.cjs');
test('恢复于核查阶段时仍注册后续评分工具，阶段仅切换可见集合',()=>{
 const tools=[{name:'read'},{name:'claim'},{name:'grade'}];let completed=false;
 const contract={tools,toolsFor:()=>completed?[tools[0],tools[2]]:[tools[0],tools[1]]};
 const before=loadout(contract,'fixture');assert.equal(before.registered,tools);assert.deepEqual(before.active.map(t=>t.name),['read','claim']);
 completed=true;const after=loadout(contract,'fixture');assert.equal(after.registered,tools);assert.deepEqual(after.active.map(t=>t.name),['read','grade']);
});
test('未登记或重复工具在发送前拒绝，静态生产合同保持原集合',()=>{
 const tools=[{name:'read'}];assert.equal(loadout({tools},'fixture').active,tools);
 for(const contract of [{tools:[...tools,...tools]},{tools,toolsFor:()=>[{name:'unknown'}]},{tools,toolsFor:()=>[...tools,...tools]}])assert.throws(()=>loadout(contract,'fixture'),/工具/);
 assert.deepEqual(loadout({},'fixture'),{registered:undefined,active:undefined});
});
test('动态范围保留SDK执行包装，不改注册表，缺失当前工具立即拒绝',()=>{
 const execute=()=>{};
 const registered=[{name:'grade',execute,parameters:{item_code:['P1','P2']}}];
 const active=[{name:'grade',description:'当前子项',parameters:{item_code:['P1']}}];
 const result=scopeLoadout(registered,active,spec=>structuredClone(spec.parameters));
 assert.equal(result[0].execute,execute);
 assert.deepEqual(result[0].parameters,{item_code:['P1']});
 assert.deepEqual(registered[0].parameters,{item_code:['P1','P2']});
 assert.throws(()=>scopeLoadout([],active,spec=>spec.parameters),/SDK当前上下文/);
 const initial=loadout({tools:registered,toolsFor:()=>active},'fixture');
 assert.deepEqual(initial.registered[0].parameters,{item_code:['P1']});
 assert.deepEqual(registered[0].parameters,{item_code:['P1','P2']});
});
