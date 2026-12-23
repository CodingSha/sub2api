/** 单份隔离候选的显式白天许可；不改变生产正常窗口。 */
const fs = require('node:fs'), path = require('node:path'), crypto = require('node:crypto');
const ROOT = '/Volumes/Gary SSD 1T/CodexWork/private/zhiyongli/review-validation-20261206';
function read(file, maximum) {
  const info = fs.lstatSync(file);
  if (!info.isFile() || info.isSymbolicLink() || info.size > maximum || (info.mode & 0o022)) throw Error('许可文件不安全');
  return fs.readFileSync(file);
}
function allowed(ticketPath, state, output, stamp = Date.now()) {
  try {
    if (!ticketPath || path.dirname(ticketPath) !== ROOT + '/receipts' || state !== ROOT + '/linux-state') return false;
    const ticket = JSON.parse(read(ticketPath, 8192));
    const start = Date.parse(ticket.start), end = Date.parse(ticket.end);
    if (ticket.scope !== 'v116-daytime-once' || ticket.daytime_version !== 1
        || ticket.resource_policy !== 'normal-config-no-local-idle-gate' || ticket.max_requests !== 100
        || !/^[1-9][0-9]*$/.test(ticket.job) || !/^[0-9a-f]{40}$/.test(ticket.source_commit)
        || !(end > start && end - start <= 12 * 3600000 && stamp >= start && stamp < end)) return false;
    const expected = state + '/runs/job-' + ticket.job + '-v116-repaired-h';
    if (ticket.output_root !== expected || fs.realpathSync(expected) !== expected) return false;
    const current = fs.realpathSync(output);
    if (current !== expected && !current.startsWith(expected + path.sep)) return false;
    const sourceFile = ticket.frozen_manifest;
    if (typeof sourceFile !== 'string' || !sourceFile.startsWith(ROOT + '/candidate-validation/')) return false;
    const source = read(sourceFile, 16777216), manifest = JSON.parse(read(path.join(current, 'manifest.json'), 16777216));
    if (crypto.createHash('sha256').update(source).digest('hex') !== ticket.source_sha256
        || JSON.parse(source).case_id !== ticket.source_case_id || manifest.case_id !== ticket.source_case_id) return false;
    const claim = JSON.parse(read(ticketPath.replace(/\.json$/, '.claimed'), 8192));
    return claim.job === ticket.job && claim.queue_sha256 === ticket.queue_sha256
      && claim.started_at * 1000 >= start && claim.started_at * 1000 < end;
  } catch { return false; }
}
module.exports = {allowed};
