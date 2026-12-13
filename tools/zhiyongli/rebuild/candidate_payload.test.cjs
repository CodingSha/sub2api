/** 重复参数回显须逐值相同；原调用、来源、错误及不明确形状均保留。 */
const assert=require('node:assert/strict');
const {compact}=require('./candidate_payload.cjs');
const args={items:[{content:'来源正文'.repeat(100),decision:{unknown:null}}]};
const call={role:'assistant',tool_calls:[{id:'call_a',type:'function',function:{name:'save_quality_batch',arguments:JSON.stringify(args)}}]};
const error={role:'tool',tool_call_id:'call_a',content:'Validation failed for tool "save_quality_batch":\n  - task_id: missing\n  - extra: unknown field\n\nReceived arguments: '+JSON.stringify(args,null,2)};
const source={role:'tool',tool_call_id:'read_a',content:JSON.stringify({records:[{text:'Received arguments: '+JSON.stringify(args)}]})};
const payload={model:'fixed',messages:[call,error,source],max_completion_tokens:32768};
const original=JSON.stringify(payload),result=compact(payload);
assert.equal(JSON.stringify(payload),original);
assert.equal(result.removed.length,1);
assert.equal(result.payload.messages[0],call);
assert.equal(result.payload.messages[2],source);
assert(result.payload.messages[1].content.includes('- task_id: missing\n  - extra: unknown field'));
assert.equal(result.payload.max_completion_tokens,payload.max_completion_tokens);
assert.deepEqual(compact(result.payload),{payload:result.payload,removed:[]});
for(const changed of [
 {...error,tool_call_id:'missing'},
 {...error,content:error.content.replace('save_quality_batch','read_record')},
 {...error,content:error.content.replace('"unknown": null','"unknown": false')},
 {...error,content:error.content+' extra'},
 {...error,content:error.content.replace('  - task_id: missing','原文中的业务结果')},
])assert.deepEqual(compact({...payload,messages:[call,changed]}).removed,[]);
assert.deepEqual(compact({...payload,messages:[call,call,error]}).removed,[]);
assert.deepEqual(compact({input:[error]}),{payload:{input:[error]},removed:[]});
console.log('候选重复错误回显的保留与拒绝合同通过');
