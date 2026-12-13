/** 候选请求按连续无数据时长停止；持续流式输出不受阶段总时长中断。 */
function idleGuard(milliseconds,onTimeout){
 if(!Number.isSafeInteger(milliseconds)||milliseconds<1000||milliseconds>1800000)
  throw new Error('请求空闲时限须在1秒至30分钟内');
 const controller=new AbortController();let timer;let disposed=false;
 const dispose=()=>{disposed=true;clearTimeout(timer);};
 const activity=()=>{
  if(disposed||controller.signal.aborted)return;
  clearTimeout(timer);
  timer=setTimeout(()=>{
   onTimeout?.();
   controller.abort(new Error('请求流连续无数据达到空闲时限；保留未知终态，不自动重发'));
  },milliseconds);
 };
 return {signal:controller.signal,activity,dispose};
}
module.exports={idleGuard};
