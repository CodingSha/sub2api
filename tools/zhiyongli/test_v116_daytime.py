"""有限白天许可的正反边界；不访问模型或生产。"""
from datetime import datetime
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from .v116_shadow_host import DEFAULT_ROOT, WORKTIME_VERSION, check_observation, check_first_job, can_supersede_ticket


class DaytimeAdmissionTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime.fromisoformat('2026-12-23T11:00:00+08:00')
        self.queue = b'queue'
        self.frozen = DEFAULT_ROOT/'candidate-validation/example/2179'
        self.row = dict(job='2179', source_manifest_sha256='a'*64, records=400,
                        source_case_id='b'*64, frozen_source=str(self.frozen),
                        historical_research_requests=0, historical_segments=[])
        self.ticket = dict(job='2179', scope='v116-daytime-once', daytime_version=1,
                           start='2026-12-23T10:00:00+08:00', end='2026-12-23T18:00:00+08:00',
                           queue_sha256=hashlib.sha256(self.queue).hexdigest(), source_sha256='a'*64,
                           source_case_id='b'*64, frozen_manifest=str(self.frozen/'manifest.json'),
                           output_root=str(DEFAULT_ROOT/'linux-state/runs/job-2179-v116-repaired-h'),
                           terminal_preparation_failures_allowed=True, max_requests=100,
                           resource_policy='normal-config-no-local-idle-gate')
        self.obs = dict(sampled_at=self.now.isoformat(), week_start='2026-12-21',
                        scope_version=WORKTIME_VERSION, worker_healthy=True, schedule='ready', participants=112,
                        pending_preparations=5, terminal_preparation_failures=5, nonterminal_pending_preparations=0,
                        running_jobs=0, queued_jobs=0, retryable_jobs=0, active_model_requests=0)

    def test_terminal_failures_do_not_require_repeating_the_old_production_jobs(self):
        check_observation(self.ticket, self.queue, self.row, self.obs, self.now)
        for field, value in [('nonterminal_pending_preparations', 1), ('terminal_preparation_failures', 4),
                             ('active_model_requests', 1), ('running_jobs', 1)]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                check_observation(self.ticket, self.queue, self.row, dict(self.obs, **{field:value}), self.now)

    def test_original_case_and_budget_cannot_change(self):
        for field, value in [('max_requests', 101), ('source_case_id', 'c'*64),
                             ('frozen_manifest', '/state/preparation/manifest.json'),
                             ('output_root', str(DEFAULT_ROOT/'linux-state/runs/other'))]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                check_first_job(dict(self.ticket, **{field:value}), self.queue, self.row, self.now)

    def test_expired_or_ordinary_ticket_does_not_open_the_day(self):
        for ticket, now in [(self.ticket, datetime.fromisoformat('2026-12-23T18:00:00+08:00')),
                            (dict(self.ticket, scope='ordinary'), self.now)]:
            with self.assertRaises(ValueError):
                check_first_job(ticket, self.queue, self.row, now)

    def test_explicit_daytime_authorization_supersedes_only_unclaimed_same_source(self):
        with tempfile.TemporaryDirectory() as directory:
            old, new = (Path(directory)/name for name in ('old.json','new.json'))
            old.write_text(json.dumps(dict(job='2179',source_sha256='a'*64)))
            ticket = dict(self.ticket, supersedes_unclaimed_ticket_sha256s=[hashlib.sha256(old.read_bytes()).hexdigest()])
            new.write_text(json.dumps(ticket))
            self.assertTrue(can_supersede_ticket(old,new,'2179'))
            old.with_suffix('.claimed').write_text('{}')
            self.assertFalse(can_supersede_ticket(old,new,'2179'))
            old.with_suffix('.claimed').unlink()
            new.write_text(json.dumps(dict(ticket, source_sha256='c'*64)))
            self.assertFalse(can_supersede_ticket(old,new,'2179'))

    def test_actual_node_guard_is_bound_to_claim_source_output_and_expiry(self):
        # 在虚拟文件系统内执行原JS文件，既不造真实评审目录，也不访问网络。
        source = Path(__file__).with_name('rebuild')/'candidate_window.cjs'
        script = r'''
const vm=require('node:vm'),fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto');
const ROOT=process.argv[2],file=ROOT+'/receipts/test.json',state=ROOT+'/linux-state';
const output=state+'/runs/job-2179-v116-repaired-h',frozen=ROOT+'/candidate-validation/test/manifest.json';
const body=JSON.stringify({case_id:'b'.repeat(64),records:[1]});
const ticket={scope:'v116-daytime-once',daytime_version:1,resource_policy:'normal-config-no-local-idle-gate',
 max_requests:100,job:'2179',source_commit:'a'.repeat(40),start:'2026-12-23T10:00:00+08:00',
 end:'2026-12-23T18:00:00+08:00',output_root:output,frozen_manifest:frozen,source_case_id:'b'.repeat(64),
 source_sha256:crypto.createHash('sha256').update(body).digest('hex'),queue_sha256:'c'.repeat(64)};
const originals={[file]:JSON.stringify(ticket),[frozen]:body,[output+'/manifest.json']:body,
 [file.replace('.json','.claimed')]:JSON.stringify({job:'2179',queue_sha256:ticket.queue_sha256,started_at:Date.parse(ticket.start)/1000})};
let files={...originals},unsafe=null;
const fake={lstatSync(p){if(!(p in files))throw Error('missing');return {isFile:()=>true,isSymbolicLink:()=>p===unsafe,
 size:Buffer.byteLength(files[p]),mode:0o100600};},readFileSync(p){if(!(p in files))throw Error('missing');return Buffer.from(files[p]);},realpathSync:p=>p};
const context={module:{exports:{}},require:n=>n==='node:fs'?fake:require(n)};
vm.runInNewContext(fs.readFileSync(process.argv[1],'utf8'),context);
const allowed=context.module.exports.allowed,now=Date.parse('2026-12-23T11:00:00+08:00');
function assert(ok,name){if(!ok)throw Error(name);}
assert(allowed(file,state,output,now),'valid');
assert(allowed(file,state,output+'/review',now)===false,'review lacks own manifest');
files[output+'/review/manifest.json']=body;assert(allowed(file,state,output+'/review',now),'review valid');
assert(!allowed(file,state,output,Date.parse(ticket.end)),'expiry');
assert(!allowed(file,state,output,Date.parse('2026-12-23T23:00:00+08:00')),'no night fallback');
assert(!allowed(file,'/state',output,now),'production state');
assert(!allowed(file,state,state+'/preparation/2179',now),'production preparation');
assert(!allowed(undefined,state,output,now),'no implicit permit');
files[file]=JSON.stringify({...ticket,max_requests:101});assert(!allowed(file,state,output,now),'budget');
files[file]=originals[file];files[frozen]='{}';assert(!allowed(file,state,output,now),'source changed');
files={...originals};delete files[file.replace('.json','.claimed')];assert(!allowed(file,state,output,now),'unclaimed');
files={...originals};unsafe=file;assert(!allowed(file,state,output,now),'symlink');
console.log('candidate window: 12 positive/negative boundaries passed');
'''
        result = subprocess.run(['node','-e',script,str(source),str(DEFAULT_ROOT)], check=True,
                                text=True, capture_output=True)
        self.assertIn('boundaries passed', result.stdout)
