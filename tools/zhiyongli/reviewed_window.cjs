// 仅向登记规则的 Pi 子进程传入现有逐请求窗口检查，不改旧 PMJE 参数。
const path = require('node:path');
const fs = require('node:fs');

if (path.basename(process.argv[1] || '') === 'pi_probe.mjs') {
  const option = key => process.argv[process.argv.indexOf(key) + 1];
  const contract = path.basename(option('--contract') || '');
  if (contract.startsWith('candidate_')) {
    const state = process.env.ZHIYONGLI_REVIEWED_CONTROL_ROOT;
    const root = process.env.ZHIYONGLI_REVIEWED_STATE_ROOT;
    const output = option('--output');
    if (!state || !root || !output || fs.realpathSync(state) !== state || fs.realpathSync(root) !== root ||
        fs.realpathSync(output) !== output || !output.startsWith(path.join(root, 'v116') + path.sep) ||
        process.argv.includes('--state-root') || process.argv.includes('--enforce-window')) {
      throw Error('登记规则的控制卷、输出或窗口参数不符');
    }
    process.argv.push('--enforce-window', 'true', '--state-root', state);
  }
}
