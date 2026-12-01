/** DSH探针使用与Pi相同的案例和提交逻辑，只注册两个业务工具。 */
const fs = require('node:fs');
const path = require('node:path');
const { pathToFileURL } = require('node:url');
const contract = process.env.ZHIYONGLI_REBUILD_CONTRACT ? require(process.env.ZHIYONGLI_REBUILD_CONTRACT) : require('./probe_contract.cjs');

// DSH的值DSL不支持数值上下界；通过字段说明交付，Python边界仍执行同一严格校验。
function projectSchema(value) {
  if (Array.isArray(value)) return value.map(projectSchema);
  if (!value || typeof value !== 'object') return value;
  const result=Object.fromEntries(Object.entries(value).filter(([key])=>!['minimum','maximum','minItems','maxItems'].includes(key))
    .map(([key,item])=>[key,projectSchema(item)]));
  const bounds=[];
  if(value.minimum!==undefined)bounds.push(`最小值${value.minimum}`);
  if(value.maximum!==undefined)bounds.push(`最大值${value.maximum}`);
  if(value.minItems!==undefined)bounds.push(`最少${value.minItems}项`);
  if(value.maxItems!==undefined)bounds.push(`最多${value.maxItems}项`);
  if(bounds.length)result.description=[result.description,`允许范围：${bounds.join('，')}`].filter(Boolean).join('；');
  return result;
}
exports.projectSchema=projectSchema;

exports.name = 'zhiyongli-rebuild-probe';
exports.inject = ['tools', 'agents', 'systemPrompt'];
exports.apply = async ctx => {
  const { defineTool } = await import(pathToFileURL(path.join(process.env.ZHIYONGLI_REBUILD_RUNTIME,
    'node_modules/@deepseek-ai/dsh-tools/lib/index.js')).href);
  const root = process.env.ZHIYONGLI_REBUILD_OUTPUT;
  const businessTools=contract.toolsFor?.(root) || contract.tools;
  const budget=require('./probe_budget.cjs').resolveBudget(contract,root);
  if (contract.systemPrompt) ctx.systemPrompt.section({ name: 'zhiyongli:complete-system', order: 0,
    text: contract.systemPrompt, complete: true, interpolate: false });
  ctx.on('llm/stream', async function* (options, next) {
    if (options.provider !== 'zhiyongli' || options.model !== contract.MODEL) throw new Error('模型漂移');
    if (options.reasoningEffort !== 'high') throw new Error(`推理强度未按合同发送：期望high，实际${options.reasoningEffort || '空白'}`);
    const allowed = new Set((businessTools || []).map(tool => tool.name));
    if (businessTools && (options.tools || []).some(tool => !allowed.has(tool.name))) {
      throw new Error('运行时暴露了业务合同以外的工具，禁止发送');
    }
    const number = fs.readFileSync(path.join(root, 'requests.ndjson'), 'utf8').trim().split('\n').filter(Boolean).length;
    fs.writeFileSync(path.join(root, `llm-request-${number}.json`), JSON.stringify({ provider: options.provider,
      model: options.model, messages: options.messages, system: options.system, tools: options.tools,
      maxTokens: options.maxTokens, temperature: options.temperature, reasoningEffort: options.reasoningEffort }), { mode: 0o600, flag: 'wx' });
    contract.expose?.(root, options.messages, number);
    let reason;
    let usage;
    try {
      for await (const chunk of next()) {
        if (chunk.type === 'usage') usage = chunk.usage;
        if (chunk.type === 'finish') reason = chunk.reason;
        yield chunk;
      }
    } finally {
      fs.writeFileSync(path.join(root, `llm-receipt-${number}.json`), JSON.stringify({ reason: reason || null,
        usage: usage || null }), { mode: 0o600, flag: 'wx' });
      const state = !reason ? 'needs_receipt_review' : reason.kind === 'max-tokens' ? 'output_limit'
        : ['error', 'aborted'].includes(reason.kind) ? 'provider_failure' : null;
      if (state) fs.writeFileSync(path.join(root, 'runtime-stop.json'), JSON.stringify({ state, request: number }), { mode: 0o600 });
    }
  });
  ctx.on('agent/request', async (event, next) => {
    if (fs.existsSync(path.join(root, 'runtime-stop.json'))) throw new Error('上次请求未完整结束，停止后续模型调用');
    if (fs.existsSync(path.join(root, 'review-required.json'))) throw new Error('两次提交未通过，停止自动修补');
    const config = await next();
    if (config.provider !== 'zhiyongli' || config.model !== contract.MODEL) throw new Error('模型漂移');
    const file = path.join(root, 'requests.ndjson');
    const used = fs.existsSync(file) ? fs.readFileSync(file, 'utf8').trim().split('\n').filter(Boolean).length : 0;
    if (used+budget.resume_requests >= budget.request_limit) {
      fs.writeFileSync(path.join(root,'runtime-stop.json'),JSON.stringify({state:'budget_exhausted',requests:used}),{mode:0o600});
      throw new Error('请求预算已达上限');
    }
    fs.appendFileSync(file, JSON.stringify({ at: Date.now(), turn: event.turn, step: event.step,
      model: config.model, reasoningEffort: 'high' }) + '\n', { mode: 0o600 });
    return { ...config, reasoningEffort: 'high', temperature:0,maxTokens: require('./probe_budget.cjs').outputTokens(contract) };
  });
  for (const tool of businessTools || [
    { name: 'read_case', description: '按case_id读取完整冻结案例。', parameters: { case_id: { type: 'string', required: true } } },
    { name: 'submit_assessment', description: '提交基于已读原文的判断对象value。', parameters: { value: { type: 'json', required: true } } },
  ]) {
    const parameters = Object.fromEntries(Object.entries(tool.parameters).map(([key, field]) => {
      const { required, ...schema } = projectSchema(field);
      return [key, required === false ? schema : { ...schema, required: true }];
    }));
    ctx.tools.register(defineTool({ ...tool, parameters, output: { schema: { type: 'string' },
      render: (_args, value) => [{ type: 'text', text: value }] }, isConcurrencySafe: () => false,
    async execute(args, run) {
      const result = contract.dispatch(tool.name, args, root);
      if (tool.name === 'finish_analysis' && fs.existsSync(path.join(root, 'submitted.json'))) run.concludeTurn();
      return result;
    } }));
  }
  ctx.provide('zhiyongliRebuildProbe', {});
};
