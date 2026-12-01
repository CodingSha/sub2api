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

    def test_completion_of_first_round_revokes_daytime_permission(self):
        self.write();plan={'week_start':'2026-11-30','month_start':'2026-12-01','users':[{'user_id':1,'user_email':'person@example.test'}]}
        with patch('tools.zhiyongli.rebuild.production_worker.datetime') as clock,patch('disk_guard.require_space'),patch('tools.zhiyongli.rebuild.production_worker.source_connection',return_value=MagicMock()),patch('tools.zhiyongli.rebuild.production_worker.source_snapshot'),patch('tools.zhiyongli.rebuild.production_worker.evaluate'):
            clock.now.return_value=self.now
            self.assertTrue(preparation(plan,self.state,'private-connection',object(),[179,230],bootstrap_only=True))
        self.assertFalse(self.permit.exists());self.assertFalse(allowed(self.state,self.now))
        self.assertEqual(json.loads((self.state/'control/daytime-completed.json').read_text())['users'],1)


if __name__=='__main__':unittest.main()
