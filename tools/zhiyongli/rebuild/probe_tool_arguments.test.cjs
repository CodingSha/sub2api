const assert=require('node:assert/strict');
const {argumentGuard}=require('./probe_tool_arguments.cjs');
const message=args=>({role:'assistant',content:[{type:'toolCall',id:'c1',name:'save',arguments:args}]});

for(const [raw,changed] of [
 [{value:null},{value:'null'}],
 [{value:1},{value:'1'}],
 [{value:'false'},{value:false}],
 [{},{value:[]}],
 [{value:[]},{}],
 [{nested:{value:null}},{nested:{value:''}}],
]){
 const guard=argumentGuard();guard.capture(message(raw));
 assert.throws(()=>guard.assertUnchanged('save','c1',changed),/原始模型提交不一致/);
 assert.doesNotThrow(()=>guard.assertUnchanged('save','c1',raw));
}

const guard=argumentGuard(),original={b:85.0,a:[null,'完整原句']},event=message(original);
guard.capture(event);
assert.doesNotThrow(()=>guard.assertUnchanged('save','c1',{a:[null,'完整原句'],b:85}));
// SDK即便原位改写会话对象，原始参数快照也不能随之变化。
original.a[0]='null';
assert.throws(()=>guard.assertUnchanged('save','c1',original),/原始模型提交不一致/);
guard.capture({role:'user',content:[]});
assert.doesNotThrow(()=>guard.assertUnchanged('save','c1',{b:85,a:[null,'完整原句']}));
assert.throws(()=>guard.assertUnchanged('other','c1',{}),/TOOL_EXECUTION_FAILURE:CONTRACT/);
guard.capture({role:'assistant',content:[]});
assert.throws(()=>guard.assertUnchanged('save','c1',{}),/TOOL_EXECUTION_FAILURE:CONTRACT/);
const duplicate=message({value:1});duplicate.content.push({...duplicate.content[0]});
guard.capture(duplicate);
assert.throws(()=>guard.assertUnchanged('save','c1',{value:1}),/工具编号重复/);
process.stdout.write('原始工具参数保留与隐式转换拒绝检查通过\n');
