/** 将阅读回执与后续真实模型输入对照，防止把工具返回等同于模型已收到。 */
const fs = require('node:fs');
const path = require('node:path');
const { isDeepStrictEqual } = require('node:util');
const { createHash } = require('node:crypto');

function prepare(directory) {
  const snapshot = path.join(directory, 'implementation/tools/zhiyongli/rebuild');
  fs.mkdirSync(snapshot, { recursive: true, mode: 0o700 });
  const files = {};
  for (const name of fs.readdirSync(__dirname).filter(name => /\.(py|cjs|mjs)$/.test(name))) {
    const bytes = fs.readFileSync(path.join(__dirname, name));
    fs.writeFileSync(path.join(snapshot, name), bytes, { mode: 0o600, flag: 'wx' });
    files[name] = createHash('sha256').update(bytes).digest('hex');
  }
  fs.writeFileSync(path.join(directory, 'implementation-manifest.json'), JSON.stringify({ files }), { mode: 0o600, flag: 'wx' });
  fs.writeFileSync(path.join(directory, 'execution-policy.json'),
    JSON.stringify({ require_model_exposure: true }), { mode: 0o600, flag: 'wx' });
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
