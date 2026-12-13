/** 原字节取证不能改变流内容、预读、吞掉中断或隐式重发。 */
const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const {createHash}=require('node:crypto');
const {captureFetch}=require('./provider_http_body.cjs');
function directory(t){const root=fs.mkdtempSync(path.join(os.tmpdir(),'http-body-'));
 t.after(()=>fs.rmSync(root,{recursive:true,force:true}));return root;}

test('跨UTF8字节块原样交付并保存，保留状态和URL但不记录头部或认证',async t=>{
 const root=directory(t),expected=Buffer.from('data: {"text":"中文😀\\n"}\r\n\r\ndata: [DONE]\n\n');
 const pieces=[expected.subarray(0,18),expected.subarray(18,19),expected.subarray(19)];let pulls=0,calls=0;
 const upstream=new Response(new ReadableStream({pull(c){pulls++;
  if(pieces.length)c.enqueue(pieces.shift());else c.close();}},{highWaterMark:0}),
  {headers:{'x-secret':'response-secret'},status:200,statusText:'OK'});
 Object.defineProperty(upstream,'url',{value:'https://example.invalid/v1/chat/completions'});
 const init={headers:{authorization:'request-secret'}};
 const capture=captureFetch(root,()=>1,async(resource,actual)=>{
  calls++;assert.equal(actual,init);return upstream;});
 const response=await capture.fetch('https://example.invalid/v1/chat/completions',init);
 assert.equal(pulls,0);assert.equal(response.url,upstream.url);assert.equal(response.statusText,'OK');
 assert.equal(response.headers.get('x-secret'),'response-secret');
 assert.deepEqual(Buffer.from(await response.arrayBuffer()),expected);
 const receipt=JSON.parse(fs.readFileSync(path.join(root,'http-body-1.json')));
 assert.equal(receipt.sha256,createHash('sha256').update(expected).digest('hex'));
 assert.equal(receipt.closure,'eof');assert.equal(receipt.chunks,3);assert.equal(receipt.network_bytes_captured,false);
 assert.deepEqual(fs.readFileSync(path.join(root,receipt.file)),expected);
 assert(!JSON.stringify(receipt).includes('secret'));assert.equal(calls,1);
 await assert.rejects(capture.fetch('any',init),/禁止隐式重发/);assert.equal(calls,1);
});
test('消费端取消只记录已交付前缀，不预读或追认EOF',async t=>{
 const root=directory(t);let pulls=0,cancelled=0;
 const capture=captureFetch(root,()=>2,async()=>new Response(new ReadableStream({
  pull(c){pulls++;c.enqueue(Buffer.from('prefix'));},cancel(){cancelled++;}},{highWaterMark:0})));
 const response=await capture.fetch('unused'),reader=response.body.getReader();
 assert.equal(Buffer.from((await reader.read()).value).toString(),'prefix');await reader.cancel();
 assert.equal(pulls,1);assert.equal(cancelled,1);
 assert.equal(capture.finish('interrupted').closure,'consumer_cancelled');
 assert.equal(fs.readFileSync(path.join(root,'http-body-2.bin'),'utf8'),'prefix');
});
test('读流异常保留前缀并向SDK原样抛出，不自动补齐或重试',async t=>{
 const root=directory(t);let n=0;const failure=new Error('synthetic-disconnect');
 const capture=captureFetch(root,()=>3,async()=>new Response(new ReadableStream({pull(c){
  if(n++===0)c.enqueue(Buffer.from('partial'));else c.error(failure);}},{highWaterMark:0})));
 const response=await capture.fetch('unused');await assert.rejects(response.text(),e=>e===failure);
 const receipt=capture.finish('interrupted');assert.equal(receipt.closure,'read_error');
 assert.equal(fs.readFileSync(path.join(root,receipt.file),'utf8'),'partial');
});
test('HTTP失败正文仍原样返回；已存原件不可覆盖，发送失败不制造成功回执',async t=>{
 const root=directory(t),capture=captureFetch(root,()=>4,async()=>new Response('{"error":"synthetic"}',{status:502}));
 const response=await capture.fetch('unused');assert.equal(response.status,502);
 assert.equal(await response.text(),'{"error":"synthetic"}');assert.equal(capture.finish().status,502);
 let repeated=0;const duplicate=captureFetch(root,()=>4,async()=>{repeated++;return new Response('replacement');});
 await assert.rejects(duplicate.fetch('unused'),/禁止隐式重发/);assert.equal(repeated,0);
 const failure=new Error('fetch-failed'),absent=captureFetch(root,()=>5,async()=>{throw failure;});
 await assert.rejects(absent.fetch('unused'),e=>e===failure);
 assert.equal(absent.finish('interrupted').closure,'fetch_error');assert.equal(absent.finish().status,null);
});
