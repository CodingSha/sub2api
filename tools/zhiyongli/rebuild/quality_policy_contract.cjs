/** 每份仅一次规则一致性检查；继承累计请求额度，保留初评。 */
const fs=require('node:fs');const path=require('node:path');const base=require('./quality_contract.cjs');
const args=process.argv.slice(2);const output=args[args.indexOf('--output')+1];
const initial=JSON.parse(fs.readFileSync(path.join(output,'policy-input.json'),'utf8'));
module.exports={...base,phase:'quality_rule_check',
 systemPrompt:base.systemPrompt+`\n本次是唯一一次规则一致性检查。下面是上一阶段观察草稿，不是事实真值；仍以用户消息中的原文及判据为准。一次提交全部checks，程序重算，不增加案例、不扩展取证、不追求分差。
重点检查：
1. reason里不把资料缺失、最终交付尚未记录、额外文档或额外核验当压低等级的理由。先按当前已观察阶段的适用要求判断。将资料限制写到evidence_note/limitations；仅因资料不足而不能判断时用unobservable，不用较低等级替代。已有正证只能支持某级时，正面说明该级的具体表现即可，不推演“没做更多所以未到更高级”。
2. 用户明确要求正确能力、AI自行误用且用户及时纠正，不能据此称用户的使用方式不当。核对本人可控的要求、纠正及当前真实作用。外部编码错误和模型执行失败不直接算用户不足；实际已证的用户不足仍需归责。
3. 实际只是组装交付包时，不要求运行包内整套评分流程；控制判断针对组装任务真正需要的内容。Skill编写/打包也不等于实际运行Skill。
4. 单次检索及一组命中本身不是多步工作流。根据任务真实需要和已执行的衔接判断；确无多步需要时E2可以not_applicable，只有没读到流程不能推断不适用。
5. 等级4不要求复杂任务、多个工具或额外步骤。等级2/3也不因要制造分差而保留。原判据与等级刻度冻结，按证据可保留、升、降或改缺证，不预设结果。
每条reason只保留本判据已证的实际质量，不复制泛泛“有优势”。检查一次即结束。
原草稿：\n`+JSON.stringify(initial.observations)
};
