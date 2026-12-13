/** 将阅读回执与后续真实模型输入对照，防止把工具返回等同于模型已收到。 */
const fs = require('node:fs');
const path = require('node:path');
const { isDeepStrictEqual } = require('node:util');
const { createHash } = require('node:crypto');
const { execFileSync } = require('node:child_process');

function preparePolicy(directory) {
  const file = path.join(directory, 'execution-policy.json');
  const parentFile = path.join(directory, 'resume-parent.json');
  const parent = fs.existsSync(parentFile) ? JSON.parse(fs.readFileSync(parentFile, 'utf8')) : null;
  if (!fs.existsSync(file)) {
    if (parent?.files['execution-policy.json']) throw new Error('继承执行策略缺失，不能重建默认策略');
    fs.writeFileSync(file, JSON.stringify({ require_model_exposure: true }), { mode: 0o600, flag: 'wx' });
    return;
  }
  // 恢复目录只能继承有父记录摘要的策略，不能因文件已存在而重写或放宽核验。
  const bytes = fs.readFileSync(file);
  if (!parent?.files['execution-policy.json']
      || createHash('sha256').update(bytes).digest('hex') !== parent.files['execution-policy.json']
      || JSON.parse(bytes).require_model_exposure !== true) throw new Error('继承执行策略缺少有效来源或已改变');
}

function prepare(directory) {
  preparePolicy(directory);
  const snapshot = path.join(directory, 'implementation/tools/zhiyongli/rebuild');
  fs.mkdirSync(snapshot, { recursive: true, mode: 0o700 });
  const files = {};
  function writeSnapshotFile(target, bytes, name) {
    if (fs.existsSync(target)) {
      if (!isDeepStrictEqual(fs.readFileSync(target), bytes)) throw new Error(`冻结实现文件已改变：${name}`);
      return;
    }
    fs.writeFileSync(target, bytes, { mode: 0o600, flag: 'wx' });
  }
  for (const name of fs.readdirSync(__dirname).filter(name => /\.(py|cjs|mjs)$/.test(name))) {
    const bytes = fs.readFileSync(path.join(__dirname, name));
    writeSnapshotFile(path.join(snapshot, name), bytes, name);
    files[name] = createHash('sha256').update(bytes).digest('hex');
  }
  // 默认PMJE同样依赖方案运行时；所有合同共用同一份完整执行源码。
  const planSource = path.join(__dirname, '../plan');
  const planTarget = path.join(snapshot, '../plan');
  fs.mkdirSync(planTarget, { recursive: true, mode: 0o700 });
  for (const name of fs.readdirSync(planSource).filter(name => name.endsWith('.py') && !name.startsWith('test_'))) {
    const bytes = fs.readFileSync(path.join(planSource, name));
    writeSnapshotFile(path.join(planTarget, name), bytes, '../plan/' + name);
    files['../plan/' + name] = createHash('sha256').update(bytes).digest('hex');
  }
  const manifestPath = path.join(directory, 'implementation-manifest.json');
  if (fs.existsSync(manifestPath)) {
    const existing = JSON.parse(fs.readFileSync(manifestPath, 'utf8'));
    for (const [name, sha] of Object.entries(existing.files || {})) {
      const candidate = path.resolve(directory, 'implementation', 'tools', 'zhiyongli', 'rebuild', name);
      if (!candidate.startsWith(path.resolve(directory, 'implementation') + path.sep)
          || !fs.existsSync(candidate)
          || createHash('sha256').update(fs.readFileSync(candidate)).digest('hex') !== sha) {
        throw new Error(`冻结实现清单已改变：${name}`);
      }
    }
    for (const [name, sha] of Object.entries(files)) {
      if (existing.files?.[name] !== sha) throw new Error(`冻结实现清单缺少当前合同：${name}`);
    }
  } else {
    fs.writeFileSync(manifestPath, JSON.stringify({ files }), { mode: 0o600, flag: 'wx' });
  }
  // 在发送任何模型请求前从隔离目录加载实际工具，缺依赖直接作为程序故障退出。
  if (fs.existsSync(path.join(directory, 'task-index.json'))) {
    execFileSync(process.env.ZHIYONGLI_REBUILD_PYTHON || 'python3', ['-B', '-c',
      'from pathlib import Path; import sys; from tools.zhiyongli.rebuild import quality_agent, plan_agent; quality_agent.task_agent.definition(Path(sys.argv[1]))',
      directory], { cwd: path.join(directory, 'implementation'), encoding: 'utf8', timeout: 60000,
      maxBuffer: 256000, stdio: ['ignore', 'pipe', 'pipe'] });
  }
}

function expose(directory, content, requestNumber) {
  const folder = path.join(directory, 'reads');
  if (!fs.existsSync(folder)) return;
  const proofs = fs.readdirSync(folder).filter(name => name.endsWith('.json'))
    .map(name => JSON.parse(fs.readFileSync(path.join(folder, name), 'utf8')));
  const matched = new Set();
  function walk(value) {
    if (typeof value === 'string' && value.trim().startsWith('{')) {
      try {
        const body = JSON.parse(value);
        for (const proof of proofs) if (isDeepStrictEqual(body, proof.result)) matched.add(proof.result_sha256);
      } catch { /* 普通原文不是JSON，保留在原始请求中即可。 */ }
    } else if (Array.isArray(value)) value.forEach(walk);
    else if (value && typeof value === 'object') Object.values(value).forEach(walk);
  }
  walk(content);
  const manifest = JSON.parse(fs.readFileSync(path.join(directory, 'manifest.json'), 'utf8'));
  const destination = path.join(directory, 'exposures');
  fs.mkdirSync(destination, { recursive: true, mode: 0o700 });
  fs.writeFileSync(path.join(destination, `request-${requestNumber}.json`), JSON.stringify({
    case_id: manifest.case_id, request_number: requestNumber, result_sha256: [...matched],
  }), { mode: 0o600, flag: 'wx' });
}

module.exports = { prepare, expose };
