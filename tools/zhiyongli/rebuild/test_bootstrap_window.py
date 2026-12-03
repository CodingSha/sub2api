"""验证白天授权只作用于指定首轮，且自动收回和请求层限制一致。"""
from datetime import datetime
import json,subprocess,tempfile,unittest
from pathlib import Path
from unittest.mock import patch,MagicMock
from .bootstrap_window import PERMIT,allowed
from .production_worker import allowed as worker_allowed,preparation


class BootstrapWindowTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.state=Path(self.temp.name);self.permit=self.state/PERMIT;self.permit.parent.mkdir()
        self.value=dict(version=1,scope='first-week-preparation',week_start='2026-11-30',not_before='2026-12-01T11:00:00+08:00',expires_at='2026-12-01T23:00:00+08:00')
        self.now=datetime.fromisoformat('2026-12-01T12:00:00+08:00')
        self.target=self.state/'preparation/week-2026-11-30-r1/1';self.target.mkdir(parents=True)

    def write(self):
        if self.permit.exists():self.permit.chmod(0o600)
        self.permit.write_text(json.dumps(self.value));self.permit.chmod(0o400)

    def test_absent_expired_and_writable_by_others_never_open_daytime(self):
        self.assertFalse(worker_allowed(self.now,state=self.state))
        self.write();self.assertTrue(worker_allowed(self.now,state=self.state))
        self.assertFalse(allowed(self.state,datetime.fromisoformat(self.value['expires_at'])))
        self.permit.chmod(0o644);self.assertFalse(allowed(self.state,self.now))
        self.permit.chmod(0o400);self.value['week_start']='2026-11-23';self.write()
        self.assertFalse(allowed(self.state,self.now))

    def test_python_and_request_guard_agree_on_scope_and_expiry(self):
        self.write();other=self.state/'jobs/1';other.mkdir(parents=True)
        cases=[(self.target,self.now,True),(other,self.now,False),(self.target,datetime.fromisoformat(self.value['expires_at']),False)]
        module=Path(__file__).with_name('bootstrap_window.cjs')
        for directory,moment,want in cases:
            self.assertEqual(allowed(self.state,moment,directory),want)
            script="const gate=require(process.argv[1]);process.stdout.write(JSON.stringify(gate.allowed(process.argv[2],process.argv[3],Number(process.argv[4]))))"
            result=subprocess.check_output(['node','-e',script,str(module),str(self.state),str(directory),str(int(moment.timestamp()*1000))])
            self.assertEqual(json.loads(result),want)

    def recovery(self):
        self.now=datetime.fromisoformat('2026-12-03T14:00:00+08:00')
        self.value.update(version=2,scope='preparation-recovery',round=3,
            scope_version='process-worktime-20261201.1',user_ids=['1','2'],
            not_before='2026-12-03T13:00:00+08:00',expires_at='2026-12-03T22:55:00+08:00')
        self.target=self.state/'preparation/week-2026-11-30-r3-process-worktime-20261201.1/1'
        self.target.mkdir(parents=True);self.write()

    def test_recovery_guards_agree_for_exact_users_round_and_symlinks(self):
        self.recovery();bucket=self.target.parent
        outside=bucket/'3';outside.mkdir()
        other_round=self.state/'preparation/week-2026-11-30-r4-process-worktime-20261201.1/1';other_round.mkdir(parents=True)
        attempt=self.target/'attempts/2';attempt.mkdir(parents=True)
        escaped=self.state/'outside';escaped.mkdir();(self.target/'escape').symlink_to(escaped,target_is_directory=True)
        cases=[(self.target,True),(attempt,True),(outside,False),(other_round,False),(bucket,False),(self.target/'escape',False)]
        module=Path(__file__).with_name('bootstrap_window.cjs')
        for directory,want in cases:
            self.assertEqual(allowed(self.state,self.now,directory),want)
            script="process.stdout.write(JSON.stringify(require(process.argv[1]).allowed(process.argv[2],process.argv[3],Number(process.argv[4]))))"
            actual=subprocess.check_output(['node','-e',script,str(module),str(self.state),str(directory),str(int(self.now.timestamp()*1000))])
            self.assertEqual(json.loads(actual),want)
        self.assertFalse(allowed(self.state,datetime.fromisoformat(self.value['expires_at']),self.target))

    def test_invalid_recovery_permit_is_rejected(self):
        self.recovery()
        for field,value in [('user_ids',['1','1']),('user_ids',['../1']),('round',True),('scope_version','../jobs'),('unexpected',1)]:
            original=dict(self.value);self.value[field]=value;self.write()
            self.assertFalse(allowed(self.state,self.now,self.target))
            self.value=original

    def test_recovery_only_evaluates_existing_authorized_pending_jobs_and_revokes(self):
        self.recovery()
        plan=dict(week_start='2026-11-30',scope_version=self.value['scope_version'],users=[dict(user_id=n,user_email=f'{n}@example.test') for n in [1,2,3,4]])
        key=lambda n:f"week-2026-11-30-{n}-{self.value['scope_version']}"
        queue={key(1):dict(pending_round=3,pending_directory=str(self.target)),key(2):dict(completed_round=3),
            key(3):dict(pending_round=3,pending_directory=str(self.target.parent/'3'))}
        journal=self.state/'preparation-queue.json';journal.write_text(json.dumps(queue))
        with patch('tools.zhiyongli.rebuild.production_worker.datetime') as clock,patch('disk_guard.require_space'),patch('tools.zhiyongli.rebuild.production_worker.source_connection',return_value=MagicMock()),patch('tools.zhiyongli.rebuild.production_worker.source_snapshot'),patch('tools.zhiyongli.rebuild.production_worker.evaluate') as evaluate:
            clock.now.return_value=self.now
            self.assertTrue(preparation(plan,self.state,'private-connection',object(),[],bootstrap_only=True))
        self.assertEqual(evaluate.call_count,1);self.assertEqual(evaluate.call_args.args[2],self.target)
        self.assertFalse(self.permit.exists())
        after=json.loads(journal.read_text());self.assertEqual(after[key(1)]['completed_round'],3)
        self.assertEqual(after[key(3)],queue[key(3)]);self.assertNotIn(key(4),after)

    def test_recovery_does_not_create_a_missing_pending_job(self):
        self.recovery();journal=self.state/'preparation-queue.json'
        plan=dict(week_start='2026-11-30',scope_version=self.value['scope_version'],users=[dict(user_id=1,user_email='a@example.test')])
        with patch('tools.zhiyongli.rebuild.production_worker.datetime') as clock,patch('tools.zhiyongli.rebuild.production_worker.evaluate') as evaluate:
            clock.now.return_value=self.now
            self.assertFalse(preparation(plan,self.state,'private-connection',object(),[],bootstrap_only=True))
        evaluate.assert_not_called();self.assertFalse(journal.exists())

    def test_completion_of_first_round_revokes_daytime_permission(self):
        self.write();plan={'week_start':'2026-11-30','month_start':'2026-12-01','users':[{'user_id':1,'user_email':'person@example.test'}]}
        with patch('tools.zhiyongli.rebuild.production_worker.datetime') as clock,patch('disk_guard.require_space'),patch('tools.zhiyongli.rebuild.production_worker.source_connection',return_value=MagicMock()),patch('tools.zhiyongli.rebuild.production_worker.source_snapshot'),patch('tools.zhiyongli.rebuild.production_worker.evaluate'):
            clock.now.return_value=self.now
            self.assertTrue(preparation(plan,self.state,'private-connection',object(),[179,230],bootstrap_only=True))
        self.assertFalse(self.permit.exists());self.assertFalse(allowed(self.state,self.now))
        self.assertEqual(json.loads((self.state/'control/daytime-completed.json').read_text())['users'],1)


if __name__=='__main__':unittest.main()
