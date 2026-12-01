const test = require('node:test');
const assert = require('node:assert/strict');
const {traceEvent} = require('./native_events.cjs');

test('流式日志不随完整消息快照重复增长', () => {
  const event = length => ({type:'message_update',message:{content:'x'.repeat(length)},
    assistantMessageEvent:{type:'thinking_delta',delta:'abc',contentIndex:0,partial:{content:'x'.repeat(length)}}});
  const small = traceEvent(event(10)),large = traceEvent(event(1_000_000));
  assert.deepEqual(small,large);
  assert.equal(large.delta_chars,3);
  assert.ok(JSON.stringify(large).length<150);
});
test('终态关联和工具结果保留，完整消息不复制到事件日志', () => {
  const row=traceEvent({type:'message_end',message:{role:'assistant',responseId:'r1',stopReason:'length',content:'原始正文'}});
  assert.equal(row.response_id,'r1');assert.equal(row.stop_reason,'length');assert.ok(!('content' in row));
  const tool={type:'tool_execution_end',toolName:'finish_analysis',isError:false,result:{state:'saved'}};
  assert.deepEqual(traceEvent(tool),tool);
});
