// 只向隔离 Pi 入口传入其已有的逐请求时段检查，不改冻结的模型或评分实现。
if (require('node:path').basename(process.argv[1] || '') === 'pi_probe.mjs') {
  const root = process.env.V116_STATE_ROOT;
  if (!root || !root.endsWith('/review-validation-20261206/linux-state')) throw Error('隔离状态目录不符');
  process.argv.push('--enforce-window', 'true', '--state-root', root);
  if (process.env.V116_DAYTIME_TICKET) process.argv.push('--candidate-window-ticket', process.env.V116_DAYTIME_TICKET);
}
