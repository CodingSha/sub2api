/** 固定SDK校验后仍须保持原始JSON参数，拒绝类型转换、默认补写及删除字段。 */
const {isDeepStrictEqual}=require('node:util');
const copy=value=>value===undefined?undefined:JSON.parse(JSON.stringify(value));
function argumentGuard(){
 const calls=new Map();
 return {
  capture(message){
   if(message?.role!=='assistant')return;
   // 工具顺序执行；下一轮助手消息到达时，上轮参数已无执行用途。
   calls.clear();
   for(const call of message.content||[]){
    if(call.type!=='toolCall')continue;
    if(calls.has(call.id)){calls.get(call.id).ambiguous=true;continue;}
    calls.set(call.id,{name:call.name,args:copy(call.arguments)});
   }
  },
  assertUnchanged(name,id,args){
   const original=calls.get(id);
   if(!original||original.name!==name)throw new Error('TOOL_EXECUTION_FAILURE:CONTRACT:没有对应的原始工具参数');
   if(original.ambiguous)throw new Error('同一助手消息的工具编号重复，无法唯一绑定原始提交');
   if(!isDeepStrictEqual(original.args,copy(args)))throw new Error('工具参数与原始模型提交不一致，拒绝SDK隐式类型转换或默认补写；请按字段类型重新提交，原参数保持不变');
  },
 };
}
module.exports={argumentGuard};
