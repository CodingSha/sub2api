/** 只声明当前子项范围，完整性由Python和Go各自核对。 */
const codes=['P1','P2','M1','M2','J1','J2','E1','E2'];
function enabled(version){
 const [date,revision]=(version||'').replace('zhiyongli-evidence-candidate-','').split('.');
 return date>'20261210'||date==='20261210'&&Number(revision)>=108;
}
function forTask(chosen,id){
 if(!enabled(chosen.version))return codes;
 if(!Array.isArray(chosen.counter_checks)||chosen.counter_checks.length!==codes.length)throw Error('子项取证任务范围缺失');
 const mapping=new Map(chosen.counter_checks.map(row=>[row.item_code,row.task_ids]));
 if(mapping.size!==codes.length||codes.some(code=>!Array.isArray(mapping.get(code))))throw Error('八子项取证范围不完整');
 return codes.filter(code=>mapping.get(code).includes(id));
}
module.exports={enabled,forTask};
