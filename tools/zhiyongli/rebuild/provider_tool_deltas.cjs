/** 只记录SDK拼接前的工具参数片段，不保存响应头、不修复或替换模型参数。 */
const fs=require('node:fs');
const path=require('node:path');
const {createHash}=require('node:crypto');

const VERSION='zhiyongli-provider-tool-deltas-20261209.1';
function recorder(directory,request){
 if(!Number.isSafeInteger(request)||request<1)throw Error('工具参数片段缺少有效请求编号');
 const file=`provider-tool-deltas-${request}.ndjson`;
 const fd=fs.openSync(path.join(directory,file),'wx',0o600),hash=createHash('sha256');
 let events=0,records=0,bytes=0,closed=false,receipt,responseId=null;
 return {
  append(event){
   if(closed)throw Error('工具参数片段记录已经结束');
   events++;
   // SDK同样保留首个响应ID；ID只出现在开场块时，不能因未记录普通文本而丢失身份。
   responseId=responseId||event?.id||null;
   const choices=(Array.isArray(event?.choices)?event.choices:[]).flatMap((choice,position)=>{
    const calls=choice?.delta?.tool_calls,finish=choice?.finish_reason;
    if(!Array.isArray(calls)&&finish==null)return [];
    return [{position,index:choice.index??null,
     ...(Array.isArray(calls)?{tool_calls:calls}:{}),...(finish!=null?{finish_reason:finish}:{})}];
   });
   if(!choices.length)return;
   // 立即序列化，SDK随后修改原事件也不改变已收片段；原文仅在本次私有运行目录。
   const line=Buffer.from(JSON.stringify({event_number:events,response_id:responseId,choices})+'\n');
   fs.writeFileSync(fd,line);hash.update(line);bytes+=line.length;records++;
  },
  finish(closure,assistantStopReason=null){
   if(closed)return receipt;
   try{fs.fsyncSync(fd);}finally{fs.closeSync(fd);closed=true;}
   receipt={version:VERSION,request_number:request,file,sha256:hash.digest('hex'),bytes,records,
    provider_events_seen:events,closure,assistant_stop_reason:assistantStopReason,
    captured_before_sdk_tool_assembly:true,network_bytes_captured:false};
   fs.writeFileSync(path.join(directory,`provider-tool-deltas-${request}.json`),JSON.stringify(receipt),{mode:0o600,flag:'wx'});
   return receipt;
  },
 };
}
module.exports={VERSION,recorder};
