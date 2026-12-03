/** 单次白天补跑许可与Python入口遵循相同期限及目录边界。 */
const fs=require('node:fs'),path=require('node:path');
function allowed(state,output,stamp=Date.now()){
 try{
  const permit=path.join(state,'control/daytime-once.json'),info=fs.lstatSync(permit);
  if(!info.isFile()||info.size>2048||info.uid!==process.getuid()||![0o400,0o600].includes(info.mode&0o777))return false;
  const value=JSON.parse(fs.readFileSync(permit,'utf8'));
  const keys=['expires_at','not_before','scope','version','week_start'];
  if(value.version===1){if(value.scope!=='first-week-preparation')return false;}
  else if(value.version===2){
   keys.push('round','scope_version','user_ids');
   if(value.scope!=='preparation-recovery'||!Number.isInteger(value.round)||value.round<1||value.round>7)return false;
   if(typeof value.scope_version!=='string'||!(/^[a-zA-Z0-9][a-zA-Z0-9._-]{0,79}$/).test(value.scope_version))return false;
   if(!Array.isArray(value.user_ids)||!value.user_ids.length||value.user_ids.some(id=>typeof id!=='string'||!(/^[1-9][0-9]{0,17}$/).test(id))||new Set(value.user_ids).size!==value.user_ids.length)return false;
  }else return false;
  if(Object.keys(value).sort().join()!==keys.sort().join())return false;
  if(![value.not_before,value.expires_at].every(s=>typeof s==='string'&&/(Z|[+-]\d{2}:\d{2})$/.test(s)))return false;
  const start=Date.parse(value.not_before),end=Date.parse(value.expires_at),local=new Date(stamp+8*3600000);
  local.setUTCDate(local.getUTCDate()-(local.getUTCDay()+6)%7);
  if(value.week_start!==local.toISOString().slice(0,10)||!(end>start&&end-start<=86400000&&stamp>=start&&stamp<end))return false;
  const bucket='week-'+value.week_start+'-r'+(value.round||1)+(value.version===2?'-'+value.scope_version:'');
  const root=path.join(fs.realpathSync(state),'preparation',bucket);
  if(fs.realpathSync(root)!==root)return false;
  const target=fs.realpathSync(output);
  if(!(target===root||target.startsWith(root+path.sep)))return false;
  if(value.version===1)return true;
  const user=path.relative(root,target).split(path.sep)[0];
  return value.user_ids.includes(user)&&fs.realpathSync(path.join(root,user))===path.join(root,user);
 }catch{return false;}
}
module.exports={allowed};
