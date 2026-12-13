/** 仅去除SDK校验错误中已在同一请求完整保留的参数回显，不压缩原文。 */
const {isDeepStrictEqual}=require('node:util');
const {createHash}=require('node:crypto');
const sha=value=>createHash('sha256').update(value).digest('hex');
function compact(payload){
 if(!Array.isArray(payload.messages))return {payload,removed:[]};
 const calls=new Map(),removed=[];
 const messages=payload.messages.map(message=>{
  if(message.role==='assistant')for(const call of message.tool_calls||[]){
   // 出现重复编号时不再信任该编号，不能拿另一调用的参数替代原回显。
   calls.set(call.id,calls.has(call.id)?null:call);
  }
  if(message.role!=='tool'||typeof message.content!=='string')return message;
  const call=calls.get(message.tool_call_id);
  if(!call||call.type!=='function')return message;
  const match=/^Validation failed for tool "([A-Za-z_][A-Za-z_0-9]*)":\n([\s\S]*?)\n\nReceived arguments:\s*([\s\S]+)$/.exec(message.content);
  if(!match||match[1]!==call.function?.name||!match[2].split('\n').every(line=>/^  - .+/.test(line)))return message;
  try{
   if(!isDeepStrictEqual(JSON.parse(match[3]),JSON.parse(call.function.arguments)))return message;
  }catch{return message;}
  const content=`Validation failed for tool "${match[1]}":\n${match[2]}\n\n参数原文保留在前述同一tool_call_id的调用中；此处仅省略完全相同的重复回显。`;
  if(content.length>=message.content.length)return message;
  removed.push({tool_call_id:message.tool_call_id,tool:match[1],before_sha256:sha(message.content),
   after_sha256:sha(content),removed_chars:message.content.length-content.length});
  return {...message,content};
 });
 return {payload:removed.length?{...payload,messages}:payload,removed};
}
module.exports={compact};
