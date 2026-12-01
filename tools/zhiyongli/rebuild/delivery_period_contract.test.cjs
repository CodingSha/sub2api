const {test}=require('node:test');const assert=require('node:assert/strict');
const fs=require('node:fs');const os=require('node:os');const path=require('node:path');
const contract=require('./delivery_period_contract.cjs');
test('交付菜单排除争议事实，AI只能作情境，分项一次提交',()=>{
 const directory=fs.mkdtempSync(path.join(os.tmpdir(),'zhiyongli-delivery-'));
 try{
  fs.writeFileSync(path.join(directory,'period-packet.json'),JSON.stringify({coverage:{requires_sharding:false},
   rubric:{stage_owner:'facts_and_review',behavior_form:'fact_selection',band_explanation:'observed_quality_only'},
   tasks:[{id:'t1',process:[{id:'p1',subject:'person_instruction'},{id:'p2',subject:'person_instruction'},{id:'a1',subject:'assistant_claim'}]}],
   fact_constraints:{p2:{blocked:true}}}));
  const tools=contract.toolsFor(directory);const submit=tools.find(tool=>tool.name==='assess_period_item');
  assert.deepEqual(submit.parameters.behaviors.items.properties.fact_ids.items.enum,['p1']);
  assert.deepEqual(submit.parameters.behaviors.items.properties.context_fact_ids.items.enum,['p1','a1']);
  assert.equal(tools.some(tool=>tool.name==='save_period_behaviors'),false);
  assert.equal(tools.some(tool=>tool.name==='save_period_item'),false);
 }finally{fs.rmSync(directory,{recursive:true,force:true});}
});
