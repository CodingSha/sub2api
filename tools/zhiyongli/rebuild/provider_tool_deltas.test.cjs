/** 分片先落盘再交SDK；不保存响应头、不覆盖原件、不自动修JSON。 */
const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),os=require('node:os');
const {createHash}=require('node:crypto');
const {recorder,VERSION}=require('./provider_tool_deltas.cjs');

test('交错工具分片逐字保留，SDK后续修改事件不改变原始记录',()=>{
 const root=fs.mkdtempSync(path.join(os.tmpdir(),'provider-tools-'));
 try{
  const trace=recorder(root,1);
  trace.append({id:'response1',choices:[{index:0,delta:{role:'assistant'}}]});
  const first={id:'response1',headers:{authorization:'must-not-be-recorded'},choices:[{index:0,delta:{
   reasoning_content:'not-recorded-thinking',tool_calls:[{index:0,id:'a',type:'function',function:{name:'save',arguments:'{"text":"中'}},
    {index:1,id:'b',type:'function',function:{name:'save',arguments:'{"text":"另'}}]}}]};
  const expected=JSON.parse(JSON.stringify(first.choices[0].delta.tool_calls));trace.append(first);
  first.choices[0].delta.tool_calls[0].function.arguments='modified-after-callback';
  trace.append({id:'response1',choices:[{index:0,delta:{tool_calls:[{index:1,function:{arguments:'一个"}'}},{index:0,function:{arguments:'文"}'}}]}}]});
  trace.append({id:'response1',choices:[{index:0,delta:{},finish_reason:'tool_calls'}]});
  const receipt=trace.finish('assistant_message','toolUse');
  assert.equal(receipt.version,VERSION);assert.equal(receipt.provider_events_seen,4);
  const bytes=fs.readFileSync(path.join(root,receipt.file)),lines=bytes.toString().trim().split('\n').map(JSON.parse);
  assert.deepEqual(lines[0].choices[0].tool_calls,expected);
  assert(!bytes.includes(Buffer.from('must-not-be-recorded')));assert(!bytes.includes(Buffer.from('not-recorded-thinking')));
  assert.equal(receipt.sha256,createHash('sha256').update(bytes).digest('hex'));
  assert.equal(receipt.bytes,bytes.length);assert.equal(receipt.records,3);
  assert.deepEqual(trace.finish('interrupted'),receipt);
  assert.throws(()=>trace.append({}),/已经结束/);
 }finally{fs.rmSync(root,{recursive:true,force:true});}
});
test('畸形参数保持原字节，未完整响应仍留有中断回执且不得覆盖',()=>{
 const root=fs.mkdtempSync(path.join(os.tmpdir(),'provider-tools-'));
 try{
  const trace=recorder(root,2),raw='{"claim":{"text":"broken" stray}}';
  trace.append({id:'response2',choices:[{index:0,delta:{tool_calls:[{index:0,id:'bad',function:{name:'save',arguments:raw}}]}}]});
  const receipt=trace.finish('interrupted'),bytes=fs.readFileSync(path.join(root,receipt.file));
  assert.equal(JSON.parse(bytes.toString()).choices[0].tool_calls[0].function.arguments,raw);
  assert.equal(receipt.assistant_stop_reason,null);assert.equal(receipt.closure,'interrupted');
  assert.throws(()=>recorder(root,2),/EEXIST/);assert.deepEqual(fs.readFileSync(path.join(root,receipt.file)),bytes);
  for(const n of [0,-1,1.1,undefined])assert.throws(()=>recorder(root,n),/请求编号/);
 }finally{fs.rmSync(root,{recursive:true,force:true});}
});
