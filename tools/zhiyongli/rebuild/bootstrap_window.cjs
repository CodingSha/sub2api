/** 单次首周补跑许可与Python入口遵循相同期限及目录边界。 */
const fs=require('node:fs'),path=require('node:path');
function allowed(state,output,stamp=Date.now()){
 try{
  const permit=path.join(state,'control/daytime-once.json'),info=fs.lstatSync(permit);
  if(!info.isFile()||info.size>2048||info.uid!==process.getuid()||![0o400,0o600].includes(info.mode&0o777))return false;
  const value=JSON.parse(fs.readFileSync(permit,'utf8'));
  if(Object.keys(value).sort().join()!==['expires_at','not_before','scope','version','week_start'].join()||value.version!==1||value.scope!=='first-week-preparation')return false;
  if(![value.not_before,value.expires_at].every(s=>typeof s==='string'&&/(Z|[+-]\d{2}:\d{2})$/.test(s)))return false;
  const start=Date.parse(value.not_before),end=Date.parse(value.expires_at),local=new Date(stamp+8*3600000);
  local.setUTCDate(local.getUTCDate()-(local.getUTCDay()+6)%7);
  if(value.week_start!==local.toISOString().slice(0,10)||!(end>start&&end-start<=86400000&&stamp>=start&&stamp<end))return false;
  const root=path.join(fs.realpathSync(state),'preparation','week-'+value.week_start+'-r1');
  if(fs.realpathSync(root)!==root)return false;
  const target=fs.realpathSync(output);
  return target===root||target.startsWith(root+path.sep);
 }catch{return false;}
}
module.exports={allowed};
