/** 分阶段只改变可见工具，注册表保留后续所需定义，防止恢复后无法切换阶段。 */
function loadout(contract,directory){
 const active=contract.toolsFor?.(directory)||contract.tools;
 const registered=contract.tools||active;
 if(!registered)return {registered,active};
 const names=new Set();
 for(const tool of registered){
  if(!tool?.name||names.has(tool.name))throw new Error('工具注册表缺少名称或重复');
  names.add(tool.name);
 }
 const selected=new Set();
 for(const tool of active){
  if(!names.has(tool.name)||selected.has(tool.name))throw new Error('当前阶段工具不在注册表或重复');
  selected.add(tool.name);
 }
 const definitions=new Map(active.map(tool=>[tool.name,tool]));
 const initial=registered.map(tool=>definitions.get(tool.name)||tool);
 return {registered:initial.some((tool,index)=>tool!==registered[index])?initial:registered,active};
}
function scopeLoadout(available,active,parametersFor){
 const byName=new Map(available.map(tool=>[tool.name,tool]));
 return active.map(spec=>{
  const tool=byName.get(spec.name);
  if(!tool)throw new Error('SDK当前上下文缺少阶段工具：'+spec.name);
  // 保留SDK包装的执行函数，只更新下一次请求及参数校验所用的声明。
  return {...tool,description:spec.description,parameters:parametersFor(spec)};
 });
}
module.exports={loadout,scopeLoadout};
