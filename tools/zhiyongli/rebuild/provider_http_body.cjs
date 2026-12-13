/** 在HTTP正文交给SSE解析器前逐块落盘；不解码、不修复，也不读取认证或响应头。 */
const fs=require('node:fs'),path=require('node:path');
const {createHash}=require('node:crypto');
const VERSION='zhiyongli-http-body-20261209.1';

function captureFetch(directory,requestNumber,fetchImpl,onActivity){
 let active=null,started=false;
 const finish=(closure)=>active?.finish(closure);
 const fetch=async(resource,init)=>{
  const number=requestNumber();
  if(started||!Number.isSafeInteger(number)||number<1)throw Error('HTTP取证缺少唯一已登记请求，禁止隐式重发');
  started=true;
  const file=`http-body-${number}.bin`,receiptFile=`http-body-${number}.json`;
  if(fs.existsSync(path.join(directory,receiptFile)))throw Error('HTTP取证原回执已存在，禁止隐式重发');
  const fd=fs.openSync(path.join(directory,file),'wx',0o600),hash=createHash('sha256');
  let bytes=0,chunks=0,closed=false,receipt,response;
  active={finish(closure){
   if(closed)return receipt;
   try{fs.fsyncSync(fd);}finally{fs.closeSync(fd);closed=true;}
   receipt={version:VERSION,request_number:number,file,sha256:hash.digest('hex'),bytes,chunks,
    status:response?.status??null,closure,captured_before_sse_decode:true,
    http_decoded_body_bytes:true,network_bytes_captured:false};
   fs.writeFileSync(path.join(directory,receiptFile),JSON.stringify(receipt),{mode:0o600,flag:'wx'});
   return receipt;
  }};
  try{response=await fetchImpl(resource,init);}catch(error){finish('fetch_error');throw error;}
  const reader=response.body?.getReader();
  if(!reader){finish('no_body');return response;}
  // 不tee或预读整个响应，保持消费端背压，内存中只持有当前块。
  const body=new ReadableStream({
   async pull(controller){
    try{
     const row=await reader.read();
     if(row.done){finish('eof');controller.close();return;}
     if(closed)throw Error('HTTP取证已结束，不能继续消费未登记字节');
     fs.writeFileSync(fd,row.value);hash.update(row.value);bytes+=row.value.byteLength;chunks++;
     onActivity?.();controller.enqueue(row.value);
    }catch(error){finish('read_error');controller.error(error);}
   },
   async cancel(reason){try{await reader.cancel(reason);}finally{finish('consumer_cancelled');}},
  },{highWaterMark:0});
  const captured=new Response(body,{status:response.status,statusText:response.statusText,headers:response.headers});
  for(const key of ['url','redirected','type'])Object.defineProperty(captured,key,{value:response[key]});
  return captured;
 };
 return {fetch,finish};
}
module.exports={VERSION,captureFetch};
