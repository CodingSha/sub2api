/** 将真实候选与仓库阅读组件编译为本地可审查页面；不模拟业务接口。 */
import fs from 'node:fs/promises';
import path from 'node:path';
import { createRequire } from 'node:module';
import { createHash } from 'node:crypto';
import { fileURLToPath } from 'node:url';

const options=Object.fromEntries(process.argv.slice(2).reduce((items,value,index,all)=>{
  if(index%2===0)items.push([value.replace(/^--/,''),all[index+1]]);return items;
},[]));
for(const key of ['report','output'])if(!options[key]||!path.isAbsolute(options[key]))throw new Error(`缺少绝对路径：${key}`);
const directory=path.dirname(fileURLToPath(import.meta.url));
const repository=path.resolve(directory,'../../..');
const frontend=path.join(repository,'frontend');
const require=createRequire(path.join(frontend,'package.json'));
const tooling=createRequire(require.resolve('vite'));
const esbuild=tooling('esbuild');
const {parse,compileScript,compileStyle}=tooling('@vue/compiler-sfc');
const report=JSON.parse(await fs.readFile(options.report,'utf8'));
if(!['zhiyongli-process-report-20261127.1','zhiyongli-process-report-20261128.2','zhiyongli-process-report-20261129.3'].includes(report.version)||!['research_candidate','validated'].includes(report.status)){
  throw new Error('预览只接受已登记的真实报告合同');
}
const styles=[];
const result=await esbuild.build({
  stdin:{contents:`import {createApp} from 'vue';import Reader from ${JSON.stringify(path.join(frontend,'src/features/zhiyongli/ProcessReportReader.vue'))};
    const report=JSON.parse(document.getElementById('report-data').textContent);createApp(Reader,{report}).mount('#app');`,
    resolveDir:frontend,loader:'js'},
  bundle:true,write:false,format:'iife',platform:'browser',target:'es2022',minify:true,
  define:{'process.env.NODE_ENV':'"production"',__VUE_OPTIONS_API__:'true',__VUE_PROD_DEVTOOLS__:'false',__VUE_PROD_HYDRATION_MISMATCH_DETAILS__:'false'},
  plugins:[{name:'real-report-vue',setup(build){build.onLoad({filter:/\.vue$/},async({path:filename})=>{
    const source=await fs.readFile(filename,'utf8');const {descriptor,errors}=parse(source,{filename});
    if(errors.length)throw new Error(String(errors[0]));
    const id=createHash('sha256').update(filename).digest('hex').slice(0,10);
    const script=compileScript(descriptor,{id,genDefaultAs:'__sfc__',inlineTemplate:true,
      templateOptions:{compilerOptions:{scopeId:'data-v-'+id}}});
    for(const style of descriptor.styles){
      const compiled=compileStyle({source:style.content,filename,id:'data-v-'+id,scoped:style.scoped});
      if(compiled.errors.length)throw new Error(String(compiled.errors[0]));styles.push(compiled.code);
    }
    return{contents:script.content+`\n__sfc__.__scopeId=${JSON.stringify('data-v-'+id)};export default __sfc__;`,loader:'ts',resolveDir:path.dirname(filename)};
  });}}],
});
// 展示副本等长隐藏短口令，保持Unicode引用坐标与原始报告不变。
const payload=JSON.stringify(report,(_key,value)=>typeof value==='string'
  ? value.replace(/\b(password|passwd|pwd)(["']?\s*[:=]\s*["']?)([A-Za-z0-9+/=_-]+)/gi,
    (_match,name,separator,secret)=>name+separator+'*'.repeat(secret.length)) : value).replace(/</g,'\\u003c');
const script=result.outputFiles[0].text.replace(/<\/script/gi,'<\\/script');
const html=`<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>智用力 · ${report.status==='validated'?'评审报告':'研究候选报告'}</title><style>
*{box-sizing:border-box}html{scroll-behavior:smooth}body{margin:0;background:#fff;color:#1f2937;font-family:-apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif}#app{max-width:1240px;margin:0 auto;padding:36px 40px 80px}h1,h2,h3,h4,p,ol,ul,blockquote{margin:0}a{color:inherit;text-decoration:none}button,input{font:inherit}summary{cursor:pointer}@media(prefers-reduced-motion:reduce){html{scroll-behavior:auto}}
${styles.join('\n')}</style></head><body><div id="app"></div><script id="report-data" type="application/json">${payload}</script><script>${script}</script></body></html>`;
await fs.writeFile(options.output,html,{mode:0o600});
console.log(JSON.stringify({output:options.output,bytes:Buffer.byteLength(html),report_sha256:report.sha256,
  limitation:'真实离线候选阅读页；正式后端导入、权限及页面联调仍待完成。'}));
