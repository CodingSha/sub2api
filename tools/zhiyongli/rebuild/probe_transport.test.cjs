/** 空闲超时不截断持续流；停止及未知终态不得借活动续命或重复回调。 */
const test=require('node:test');
const assert=require('node:assert/strict');
const {setTimeout:pause}=require('node:timers/promises');
const {idleGuard}=require('./probe_transport.cjs');

test('持续活动跨过空闲时限后仍可正常结束，停止后不会误报超时',async()=>{
 let failures=0;const guard=idleGuard(1000,()=>failures++);guard.activity();
 try{
  for(let i=0;i<6;i++){await pause(240);guard.activity();}
  assert.equal(guard.signal.aborted,false);assert.equal(failures,0);
 }finally{guard.dispose();}
 await pause(1100);assert.equal(failures,0);
});
test('连续无活动只停止一次，后来的活动不能重启或重复超时',async()=>{
 let failures=0;const guard=idleGuard(1000,()=>failures++);guard.activity();
 try{
  await pause(1150);assert.equal(guard.signal.aborted,true);assert.equal(failures,1);
  guard.activity();await pause(1100);assert.equal(failures,1);
 }finally{guard.dispose();}
});
test('无请求时不计空闲，非法配置在发送前拒绝',async()=>{
 let failures=0;const guard=idleGuard(1000,()=>failures++);
 await pause(1100);assert.equal(guard.signal.aborted,false);assert.equal(failures,0);guard.dispose();
 for(const value of [undefined,NaN,999,1800001,1000.1])assert.throws(()=>idleGuard(value),/空闲时限/);
});
