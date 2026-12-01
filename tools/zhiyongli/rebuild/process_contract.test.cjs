const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const contract = require('./process_contract.cjs');

const names = contract.tools.map(tool => tool.name);
assert.equal(names.includes('save_judgments'), false);
assert.equal(names.includes('save_inputs'), true);
assert.equal(names.includes('save_task'), true);
assert.equal(names.includes('finish_analysis'), true);
assert.equal(contract.contextWindow, 65536);
assert.equal(contract.phase, 'process_evidence');
const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'zhiyongli-process-contract-'));
fs.writeFileSync(path.join(directory, 'manifest.json'), JSON.stringify({case_id: 'test-case'}));
assert.match(contract.promptFor(directory), /事实阶段不提交判定点/);
assert.equal(contract.maxRequestsFor(directory), 12);
fs.writeFileSync(path.join(directory, 'execution-budget.json'), JSON.stringify({ max_requests: 24 }));
assert.equal(contract.maxRequestsFor(directory), 24);

console.log('process contract facts-only guard passed');
