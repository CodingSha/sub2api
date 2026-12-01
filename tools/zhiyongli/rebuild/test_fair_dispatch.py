"""按用户轮转阶段，隔离失败并使用真实OS锁限制本机模型客户端。"""
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock

from .replay_scheduler import ReplayScheduler,local_lock,ExecutionSlotBusy
from .source_sharding import VERSION as SOURCE_VERSION
from .timeline import digest


class FairDispatchTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.output=self.root/'cohort';self.output.mkdir()
        for name in ('source','timeline','key'):(self.root/name).write_text('fixture')
        config=self.root/'model.json';config.write_text(json.dumps(dict(model='deepseek-v4.1-flash-local')))
        self.queue=self.root/'queue.json'
        rows=[dict(queue_id=str(i),user_id=user,week_start=week,rank=i,priority='standard',candidate_chars=10)
              for i,(user,week) in enumerate([('1','2026-11-02'),('1','2026-11-09'),('2','2026-11-02')],1)]
        self.queue.write_text(json.dumps(dict(version='fixture',queue=rows,summary={})))
        self.scheduler=ReplayScheduler(self.output,timeline=self.root/'timeline',source=self.root/'source',queue=self.queue,
            model_config=config,runtime=self.root)

    def tearDown(self):self.temp.cleanup()

    def test_each_user_gets_one_oldest_stage_then_cursor_rotates(self):
        actions=self.scheduler.fair_plan()['actions']
        self.assertEqual([(a['user_id'],a['week_start'],a['kind']) for a in actions],
                         [('1','2026-11-02','facts'),('2','2026-11-02','facts')])
        self.scheduler.data['dispatch_cursor_user']='1'
        self.assertEqual([a['user_id'] for a in self.scheduler.fair_plan()['actions']],['2','1'])

    def test_os_slot_cannot_be_acquired_twice_and_releases_without_stale_timeout(self):
        path=self.root/'control/slot.lock'
        with local_lock(path):
            with self.assertRaisesRegex(RuntimeError,'占用'):
                with local_lock(path):pass
        with local_lock(path):pass

    def test_model_child_keeps_slot_after_coordinator_exits(self):
        node=shutil.which('node')
        if not node:self.skipTest('未安装Node运行时')
        path=self.root/'child-slot.lock';ready=self.root/'child-ready'
        code='''import os,subprocess,sys
from pathlib import Path
from tools.zhiyongli.rebuild.replay_scheduler import local_lock
with local_lock(Path(sys.argv[1])) as slot:
 child=subprocess.Popen([sys.argv[3],'-e','require("node:fs").writeFileSync(process.argv[1],"ready");setTimeout(()=>{},10000)',sys.argv[2]],
  pass_fds=(slot.fileno(),),stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
 print(child.pid,flush=True)
 os._exit(0)
'''
        pid=int(subprocess.check_output([sys.executable,'-c',code,str(path),str(ready),node],text=True))
        try:
            deadline=time.monotonic()+3
            while not ready.exists() and time.monotonic()<deadline:time.sleep(.01)
            self.assertTrue(ready.exists())
            with self.assertRaises(ExecutionSlotBusy):
                with local_lock(path):pass
        finally:os.kill(pid,signal.SIGTERM)
        deadline=time.monotonic()+3
        while True:
            try:
                with local_lock(path):break
            except ExecutionSlotBusy:
                if time.monotonic()>=deadline:self.fail('模型子进程退出后执行槽未释放')
                time.sleep(.01)

    def test_unknown_failure_does_not_stop_other_users_or_resend_failed_scope(self):
        def freeze(row):
            prefix='user%s-%s'%(row['user_id'],row['week_start'].replace('-',''))
            scope=self.output/(prefix+'-scope');scope.mkdir(exist_ok=True)
            (scope/'manifest.json').write_text('{"case_id":"fixture"}')
            return scope,self.output/(prefix+'-period')
        calls=[]
        def probe(scope,contract):
            calls.append(scope.name)
            if scope.name.startswith('user1-'):
                (scope/'run-state.json').write_text('{"state":"needs_receipt_review"}')
                raise RuntimeError('请求结果未知')
            (scope/'run-state.json').write_text('{"state":"completed"}')
            (scope/'submitted.json').write_text('{}')
        self.scheduler._freeze=freeze;self.scheduler._budget=Mock();self.scheduler._probe_with_resume=probe
        first=self.scheduler.execute_quantum();second=self.scheduler.execute_quantum()
        self.assertEqual(first['action']['user_id'],'1');self.assertEqual(first['state'],'execution_blocked')
        self.assertEqual(second['action']['user_id'],'2');self.assertEqual(second['state'],'fact_completed')
        self.assertEqual(len(calls),2)
        self.assertTrue((self.output/'user1-20261102-dispatch-blocked.json').exists())
        self.assertEqual(self.scheduler.data['dispatch_quanta_by_user'],{'1':1,'2':1})

    def test_busy_slot_does_not_block_job_consume_quota_or_create_resume(self):
        from unittest.mock import patch
        self.scheduler._freeze=Mock(return_value=(self.root/'scope',self.root/'period'))
        self.scheduler._budget=Mock()
        self.scheduler._probe_with_resume=Mock(side_effect=ExecutionSlotBusy('执行槽占用'))
        result=self.scheduler.execute_quantum()
        self.assertEqual(result['executed'],0);self.assertEqual(result['state'],'waiting_for_local_slot')
        self.assertFalse(list(self.output.glob('*-dispatch-blocked.json')))
        self.assertNotIn('dispatch_quanta_by_user',json.loads(self.queue.read_text()))
        directory=self.root/'context';directory.mkdir();(directory/'run-state.json').write_text('{"state":"context_budget_exhausted"}')
        self.scheduler._probe=Mock(side_effect=ExecutionSlotBusy('执行槽占用'))
        with patch('tools.zhiyongli.rebuild.replay_scheduler.prepare_resume') as resume:
            with self.assertRaises(ExecutionSlotBusy):ReplayScheduler._probe_with_resume(self.scheduler,directory,'review_contract.cjs')
            resume.assert_not_called()

    def shard_plan(self,states):
        scope=self.output/'user1-20261102-scope';scope.mkdir(exist_ok=True)
        folder=scope/'input-shards-v2';folder.mkdir(exist_ok=True)
        rows=[]
        for number,(fact_state,review_state) in enumerate(states,1):
            fact=folder/('s%03d'%number);fact.mkdir(exist_ok=True)
            for path,state in [(fact,fact_state),(fact.with_name(fact.name+'-fact-review'),review_state)]:
                if state=='not_started':continue
                path.mkdir(exist_ok=True)
                if state!='prepared':(path/'run-state.json').write_text(json.dumps(dict(state=state)))
                if state=='completed':(path/'submitted.json').write_text('{}')
            rows.append(dict(shard_id=fact.name,directory=str(fact)))
        value=dict(version=SOURCE_VERSION,shards=rows);value['sha256']=digest(value)
        plan=folder/'shard-plan.json';plan.write_text(json.dumps(value))
        (scope/'active-source-plan.json').write_text(json.dumps(dict(version=SOURCE_VERSION,
            path='input-shards-v2/shard-plan.json',sha256=value['sha256'])))
        return plan

    def test_completed_source_shard_gets_review_before_another_source_call(self):
        self.shard_plan([('completed','not_started'),('prepared','not_started')])
        action=self.scheduler.fair_plan()['actions'][0]
        self.assertEqual(action['kind'],'shard_review')
        self.assertTrue(action['fact_directory'].endswith('/s001'))

    def test_unknown_shard_and_failed_review_do_not_restart_or_starve_other_shards(self):
        plan=self.shard_plan([('needs_receipt_review','not_started'),('completed','output_limit'),('completed','not_started')])
        before=(plan.parent/'s001/run-state.json').read_bytes()
        action=self.scheduler.fair_plan()['actions'][0]
        self.assertEqual(action['kind'],'shard_review')
        self.assertTrue(action['fact_directory'].endswith('/s003'))
        self.assertEqual((plan.parent/'s001/run-state.json').read_bytes(),before)

    def test_complete_multi_shard_facts_require_task_groups_then_one_whole_period(self):
        self.shard_plan([('completed','completed'),('completed','completed')])
        self.assertEqual(self.scheduler.fair_plan()['actions'][0]['kind'],'task_groups')
        groups=self.output/'user1-20261102-task-groups';groups.mkdir()
        (groups/'run-state.json').write_text('{"state":"completed"}')
        (groups/'submitted.json').write_text('{}')
        self.assertEqual(self.scheduler.fair_plan()['actions'][0]['kind'],'period_from_shards')

    def test_sharded_period_passes_reviewed_facts_and_groups_without_averaging(self):
        from unittest.mock import patch
        plan=self.shard_plan([('completed','completed'),('completed','completed')])
        groups=self.output/'groups'
        with patch('tools.zhiyongli.rebuild.replay_scheduler.prepare_period',
                   return_value=dict(coverage=dict(all_facts_ready=True,requires_sharding=False))) as prepare:
            self.scheduler._prepare_sharded_period(self.root/'period',plan,groups)
        args,kwargs=prepare.call_args
        self.assertEqual([path.name for path in args[1]],['s001','s002'])
        self.assertEqual([path.name for path in kwargs['fact_review_directories']],['s001-fact-review','s002-fact-review'])
        self.assertEqual(kwargs['task_group_directory'],groups)
        self.assertTrue(kwargs['source_complete'])

    def test_sync_retains_failed_child_counts_while_other_shards_progress(self):
        self.shard_plan([('needs_review','not_started'),('completed','output_limit'),('completed','completed')])
        summary=self.scheduler.sync_queue()
        self.assertEqual(summary['source_shards_planned_count'],3)
        self.assertEqual(summary['source_shard_facts_completed_count'],2)
        self.assertEqual(summary['source_shard_needs_review_count'],1)
        self.assertEqual(summary['source_shard_execution_blocked_count'],1)
        self.assertEqual(summary['source_shard_reviews_completed_count'],1)
        row=next(row for row in self.scheduler.data['queue'] if row['user_id']=='1' and row['week_start']=='2026-11-02')
        self.assertEqual(row['source_shard_progress']['facts']['needs_review'],1)


if __name__=='__main__':unittest.main()
