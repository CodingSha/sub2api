"""覆盖来源桥接、纯生成未知结果、检查点恢复及资源时段边界。"""
from datetime import datetime,timezone,timedelta
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from .collection import prepare
from .evidence import freeze_period,Evidence
from .inventory import save
from .production_runner import ProductionRunner,Incomplete,WindowPaused,read,recover
from .production_worker import allowed
from .timeline import digest
from ..source_snapshot import QUERY_VERSION


class CollectionTests(unittest.TestCase):
    def test_signed_live_snapshot_uses_the_same_protocol_and_keeps_revisions_separate(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);source=root/'snapshot';source.mkdir()
            draft='assistant: 执行转录\n\n---\nThe message the user is writing right now, cut at the cursor:\n待发送草稿'
            row=dict(id=1,user_id=2,request_id='req',session_id='session',request_count=1,
                request_body=draft,response_body='AI回复',request_truncated=False,response_truncated=False,
                user_agent='deepseek-harness/0.2.2-rc.5 dsh-profile/desktop',created_at='2026-11-24T08:00:00+08:00',api_key_id=1)
            raw=json.dumps(row,ensure_ascii=False).encode();(source/'row.json').write_bytes(raw)
            snapshot=dict(users=[dict(id=2,email='person@example.test')],rows=[dict(id=1,path='row.json',sha256=hashlib.sha256(raw).hexdigest())],
                snapshot_at='2026-11-30T00:00:01+08:00',query_version=QUERY_VERSION,excluded_api_key_ids=[179,230])
            encoded=json.dumps(snapshot).encode();(source/'snapshot.json').write_bytes(encoded)
            save(source/'latest.json',dict(path='snapshot.json',sha256=hashlib.sha256(encoded).hexdigest()))
            options=dict(user_id=2,user_email='person@example.test',start='2026-11-23',end='2026-11-30',excluded_keys=[179,230])
            origin,timeline=prepare(source,root/'indexed',**options)
            self.assertTrue(origin.exists());self.assertFalse((root/'indexed/normalized/snapshot.tsv').exists())
            self.assertEqual(prepare(source,root/'indexed',**options),(origin,timeline))
            manifest=freeze_period(timeline,origin,root/'scope','2','2026-11-23T00:00:00+08:00','2026-11-30T00:00:00+08:00',[179,230])
            evidence=Evidence(root/'scope')
            try:
                headers=[evidence._header(evidence._row(alias)) for alias in evidence.aliases]
                self.assertTrue(any(row['kind']=='draft' for row in headers))
            finally:evidence.close()
            snapshot['snapshot_at']='2026-11-30T00:05:00+08:00';encoded=json.dumps(snapshot).encode()
            (source/'snapshot.json').write_bytes(encoded);save(source/'latest.json',dict(path='snapshot.json',sha256=hashlib.sha256(encoded).hexdigest()))
            with self.assertRaisesRegex(ValueError,'来源发生修订'):prepare(source,root/'indexed',**options)


class RuntimeTests(unittest.TestCase):
    def test_launch_uses_resume_prompt_only_for_quality_checkpoints(self):
        from .quality_rule import VERSION
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);scope=root/'scope';scope.mkdir()
            runner=ProductionRunner(root,runtime=root,model_config=root/'model.json',model_slot=root/'slot',
                                    request_limit=100,enforce_window=True)
            def launch(expected,slot):
                with patch('subprocess.Popen') as popen:
                    runner._launch(scope,slot)
                args=popen.call_args.args[0]
                self.assertEqual(Path(args[args.index('--contract')+1]).name,expected)
                self.assertEqual(args[args.index('--enforce-window')+1],'true')
            with (root/'slot').open('wb') as slot:
                launch('task_agent_contract.cjs',slot)
                save(scope/'quality-rule.json',dict(rule_id=VERSION))
                launch('quality_agent_contract.cjs',slot)
                save(scope/'resume-parent.json',dict(cumulative_requests=62))
                launch('quality_agent_resume_contract.cjs',slot)
                save(scope/'review-plan.json',{})
                launch('plan_agent_contract.cjs',slot)
            self.assertEqual(read(scope/'resume-parent.json')['cumulative_requests'],62)

    def test_program_tool_failure_stops_instead_of_spending_more_model_requests(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);scope,runner=self.prepare(root)
            self.write_native(scope,'needs_review')
            native=read(scope/'run-state.json');native['tool_execution_failure']=True;save(scope/'run-state.json',native)
            with patch.object(runner,'_launch',side_effect=AssertionError('程序错误不应继续调用模型')):
                with self.assertRaisesRegex(Incomplete,'工具执行故障'):runner.evaluate(scope)
            self.assertEqual(read(scope/'production-state.json')['state'],'needs_attention')

    def test_historical_contract_repair_is_bound_to_old_usage_and_checkpoint(self):
        from .inventory import file_fingerprint
        from .contract_repair import validate
        from . import efficiency
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);scope,_=self.prepare(root);self.write_native(scope,'budget_exhausted')
            native=read(scope/'run-state.json');native.update(requests=100,request_limit=100);save(scope/'run-state.json',native)
            save(scope/'execution-budget.json',dict(case_id='a'*64,phase='task_analysis',max_requests=100))
            proof=dict(kind='saved_fact_quote_contract_20261130',case_id='a'*64,previous_limit=100,used=100,additional_requests=12,
                parent_directory=str(scope),parent_run_sha256=file_fingerprint(scope/'run-state.json')['sha256'],
                parent_budget_sha256=file_fingerprint(scope/'execution-budget.json')['sha256'],
                parent_staged_sha256=file_fingerprint(scope/'task-agent-staged.json')['sha256'],
                fixed_file_sha256=file_fingerprint(Path(efficiency.__file__))['sha256'],reason='历史短引文误拒恢复')
            before=(scope/'run-state.json').read_bytes()
            with self.assertRaises(Incomplete):recover(scope,root/'denied',1,request_limit=112,contract_repair=proof)
            recover(scope,root/'allowed',1,authorized=True,request_limit=112,contract_repair=proof)
            self.assertEqual(read(root/'allowed/resume-parent.json')['cumulative_requests'],100)
            self.assertEqual(read(root/'allowed/execution-budget.json')['max_requests'],112)
            self.assertEqual(before,(scope/'run-state.json').read_bytes())
            changed=dict(proof,additional_requests=13)
            with self.assertRaises(ValueError):validate(changed)
            save(scope/'task-agent-staged.json',dict(items=[]))
            with self.assertRaisesRegex(ValueError,'原检查点已改变'):validate(proof)

    def test_budget_extension_requires_explicit_resume_and_preserves_usage(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);scope,_=self.prepare(root);self.write_native(scope,'budget_exhausted')
            native=read(scope/'run-state.json');native.update(requests=80,request_limit=80);save(scope/'run-state.json',native)
            save(scope/'execution-budget.json',dict(case_id='a'*64,phase='task_analysis',max_requests=80))
            with self.assertRaisesRegex(Incomplete,'明确授权'):recover(scope,root/'denied',1,request_limit=100)
            note=recover(scope,root/'authorized',1,authorized=True,request_limit=100)
            self.assertEqual(note['cumulative_requests'],80)
            self.assertEqual(note['budget_revision']['previous_limit'],80)
            self.assertEqual(read(root/'authorized/execution-budget.json')['max_requests'],100)
            self.assertEqual(read(scope/'execution-budget.json')['max_requests'],80)
            with self.assertRaises(Incomplete):recover(scope,root/'too-large',1,authorized=True,request_limit=101)

    def test_sqlite_temporary_files_use_private_state_volume(self):
        from .production_worker import temporary_storage
        import sqlite3
        with tempfile.TemporaryDirectory() as directory,patch.dict(os.environ),sqlite3.connect(':memory:') as database:
            previous=database.execute('PRAGMA temp_store_directory').fetchone()
            try:
                state=Path(directory)/"带空格和'引号";folder=temporary_storage(state)
                self.assertEqual(folder,state/'tmp')
                self.assertEqual(folder.stat().st_mode&0o777,0o700)
                self.assertEqual(os.environ['SQLITE_TMPDIR'],str(folder))
                self.assertEqual(os.environ['TMPDIR'],str(folder))
                self.assertEqual(database.execute('PRAGMA temp_store_directory').fetchone(),(str(folder),))
                self.assertEqual(temporary_storage(state),folder)
            finally:
                old=previous[0] if previous else ''
                database.execute("PRAGMA temp_store_directory='"+old.replace("'","''")+"'")

    def prepare(self,root):
        scope=root/'scope';scope.mkdir()
        manifest=dict(case_id='a'*64,records=[],period={})
        save(scope/'manifest.json',manifest);save(scope/'task-index.json',{})
        (scope/'task-index.sqlite').write_bytes(b'fixture')
        save(scope/'task-agent-staged.json',dict(verified_facts=['保留已核事实']))
        runner=ProductionRunner(root,runtime=root,model_config=root/'model.json',model_slot=root/'slot.lock',request_limit=24)
        return scope,runner

    def write_native(self,directory,status,*,http=429):
        parent=read(directory/'resume-parent.json')
        save(directory/'run-state.json',dict(state=status,runtime='pi',model='deepseek-v4.1-flash-local',
            requests=1,resume_requests=parent['cumulative_requests'] if parent else 0,request_limit=24,
            producer_pid=2**30,request_receipts={'1':dict(state='completed' if status=='completed' else 'sent_result_unknown')}))
        save(directory/'request-1.json',dict(payload=dict(model='deepseek-v4.1-flash-local',reasoning_effort='high')))
        save(directory/'http-1.json',dict(status=http))
        save(directory/'implementation-manifest.json',dict(files={}))

    def test_lost_generation_is_abandoned_and_verified_facts_survive_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);scope,runner=self.prepare(root)
            self.write_native(scope,'needs_receipt_review')
            before=(scope/'task-agent-staged.json').read_bytes()
            def launch(target,slot):
                self.assertEqual((target/'task-agent-staged.json').read_bytes(),before)
                self.write_native(target,'completed',http=200)
            runner._launch=launch
            report=dict(sha256='b'*64)
            with patch('tools.zhiyongli.rebuild.production_runner.formal_report',return_value=report),patch('tools.zhiyongli.rebuild.production_runner.time.sleep'):
                self.assertEqual(runner.evaluate(scope),report)
            recovery=read(scope/'attempts/2/resume-parent.json')
            self.assertEqual(recovery['abandoned_uncommitted_requests'],['1'])
            self.assertEqual(recovery['cumulative_requests'],1)
            self.assertEqual((scope/'task-agent-staged.json').read_bytes(),before)
            save(scope/'attempts/2/formal-report.json',report)
            runner._launch=lambda *_:self.fail('已完成任务不应再次请求模型')
            self.assertEqual(runner.evaluate(scope),report)

    def test_persistent_provider_failure_is_bounded_and_does_not_reset_budget(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);scope,runner=self.prepare(root);launches=[]
            def launch(target,slot):launches.append(target);self.write_native(target,'needs_receipt_review')
            runner._launch=launch
            with patch('tools.zhiyongli.rebuild.production_runner.time.sleep'):
                with self.assertRaises(Incomplete):runner.evaluate(scope)
            self.assertEqual(len(launches),4)
            self.assertEqual(read(scope/'attempts/4/run-state.json')['resume_requests'],3)
            self.assertEqual(read(scope/'production-state.json')['state'],'needs_attention')

    def test_execution_window_includes_weekends_and_monday_before_nine(self):
        tz=timezone(timedelta(hours=8))
        for stamp,expected in [('2026-11-29T13:00:00',True),('2026-11-30T08:59:59',True),
            ('2026-11-30T09:00:00',False),('2026-11-30T21:59:59',False),('2026-11-30T22:00:00',False),('2026-11-30T23:00:00',True)]:
            self.assertEqual(allowed(datetime.fromisoformat(stamp).replace(tzinfo=tz)),expected,stamp)

    def test_administrator_resume_opens_a_bounded_round_without_resetting_budget(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);scope,runner=self.prepare(root);launches=[]
            def failed(target,slot):launches.append(target);self.write_native(target,'needs_receipt_review')
            runner._launch=failed
            with patch('tools.zhiyongli.rebuild.production_runner.time.sleep'):
                with self.assertRaises(Incomplete):runner.evaluate(scope)
                before=(scope/'attempts/4/run-state.json').read_bytes()
                with self.assertRaises(Incomplete):runner.evaluate(scope)
                self.assertEqual(len(launches),4)
                def completed(target,slot):launches.append(target);self.write_native(target,'completed',http=200)
                runner._launch=completed
                with patch('tools.zhiyongli.rebuild.production_runner.formal_report',return_value=dict(sha256='b'*64)):
                    runner.evaluate(scope,resume_token='explicit-admin-1')
            native=read(scope/'attempts/5/run-state.json')
            self.assertEqual((native['resume_requests'],native['request_limit']),(4,24))
            self.assertEqual((scope/'attempts/4/run-state.json').read_bytes(),before)
            self.assertTrue(read(scope/'attempts/5/resume-parent.json')['administrator_authorized'])

    def test_corrected_authentication_requires_explicit_resume(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);scope,runner=self.prepare(root);calls=[]
            def launch(target,slot):calls.append(target);self.write_native(target,'needs_receipt_review',http=401)
            runner._launch=launch
            with self.assertRaisesRegex(Incomplete,'认证'):runner.evaluate(scope)
            self.assertEqual(len(calls),1)
            runner._launch=lambda target,slot:self.write_native(target,'completed',http=200)
            with patch('tools.zhiyongli.rebuild.production_runner.time.sleep'),patch('tools.zhiyongli.rebuild.production_runner.formal_report',return_value=dict(sha256='b'*64)):
                runner.evaluate(scope,resume_token='explicit-admin-auth-fixed')
            self.assertEqual(read(scope/'attempts/2/run-state.json')['resume_requests'],1)

    def test_interrupted_checkpoint_preparation_never_exposes_half_a_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);scope,runner=self.prepare(root)
            self.write_native(scope,'needs_receipt_review');target=scope/'attempts/2'
            with patch('tools.zhiyongli.rebuild.production_runner.shutil.copyfile',side_effect=OSError('注入复制中断')):
                with self.assertRaises(OSError):recover(scope,target,1)
            self.assertFalse(target.exists())
            recover(scope,target,1)
            self.assertEqual((target/'task-agent-staged.json').read_bytes(),(scope/'task-agent-staged.json').read_bytes())

    def test_reused_pid_is_not_mistaken_for_the_original_model_process(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);scope,runner=self.prepare(root)
            self.write_native(scope,'needs_receipt_review')
            native=read(scope/'run-state.json');native['producer_pid']=os.getpid();save(scope/'run-state.json',native)
            recover(scope,scope/'attempts/2',1)
            self.assertTrue((scope/'attempts/2/manifest.json').exists())

    def test_pending_candidate_diagnostic_does_not_mutate_inherited_parent(self):
        from .formal import AssessmentPending
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);scope,runner=self.prepare(root)
            self.write_native(scope,'completed',http=200)
            runner._launch=lambda target,slot:self.write_native(target,'needs_receipt_review')
            with patch('tools.zhiyongli.rebuild.production_runner.time.sleep'), \
                patch('tools.zhiyongli.rebuild.production_runner.audit',return_value={'ready_for_semantic_review':True}), \
                patch('tools.zhiyongli.rebuild.production_runner.formal_report',side_effect=AssessmentPending('待完成')):
                with self.assertRaises(Incomplete):runner.evaluate(scope)
                marker=scope/'assessment-pending.json';before=(marker.read_bytes(),marker.stat().st_mtime_ns)
                with self.assertRaises(Incomplete):runner.evaluate(scope)
                self.assertEqual(before,(marker.read_bytes(),marker.stat().st_mtime_ns))

    def test_window_pause_does_not_spend_failure_attempts(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);scope,runner=self.prepare(root);runner.max_attempts=1
            runner._launch=lambda target,slot:self.write_native(target,'paused',http=200)
            with self.assertRaises(WindowPaused):runner.evaluate(scope)
            runner._launch=lambda target,slot:self.write_native(target,'completed',http=200)
            with patch('tools.zhiyongli.rebuild.production_runner.time.sleep'),patch('tools.zhiyongli.rebuild.production_runner.formal_report',return_value=dict(sha256='b'*64)):
                runner.evaluate(scope)
            self.assertEqual(read(scope/'attempts/2/run-state.json')['resume_requests'],1)

    def test_one_broken_job_identity_does_not_prevent_another_import(self):
        from types import SimpleNamespace
        from .production_worker import process
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);updates=[]
            db=SimpleNamespace(execute=lambda query,args:updates.append(args))
            job=dict(id=1,user_id=2,user_email='person@example.test',period_type='week',period_start='2026-11-23',
                period_end='2026-11-30',rules_version='rule',scope_key='scope',phase='queued')
            save(root/'jobs/1/job.json',dict(wrong='identity'))
            save(root/'jobs/2/import-bundle.json',dict(reports=[]))
            imported=[]
            with patch.dict('sys.modules',{'disk_guard':SimpleNamespace(require_space=lambda *_:None)}):
                process(db,job,root,None,None,[],None,lambda *_:self.fail('坏身份不能导入'))
                process(db,dict(job,id=2),root,None,None,[],None,lambda *_:imported.append(True))
            self.assertEqual(updates[0][0],'failed')
            self.assertEqual(updates[-1][0],'completed')
            self.assertEqual(imported,[True])

    def test_explicit_recheck_reads_cached_facts_but_does_not_reuse_old_scores(self):
        from types import SimpleNamespace
        from .production_worker import evaluate
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);calls=[];facts=[dict(directory='prior',candidate_sha256='f'*64)]
            runner=SimpleNamespace(evaluate=lambda *args,**kw:calls.append(kw) or {'sha256':'a'*64})
            job=dict(user_id=1,user_email='u@example.test',period_start='2026-11-23',period_end='2026-11-30',recheck_report_id=7)
            with patch('tools.zhiyongli.rebuild.production_worker.prepare_source',return_value=(root/'source.sqlite',root/'timeline.sqlite')), \
                patch('tools.zhiyongli.rebuild.production_worker.freeze'), \
                patch('tools.zhiyongli.rebuild.production_worker.cached',return_value=facts), \
                patch('tools.zhiyongli.rebuild.production_worker.remember'):
                evaluate(root,job,root,runner,[])
            self.assertEqual(calls[0]['reuse_from'],())
            self.assertEqual(read(root/'prior-task-memory.json'),facts)

    def test_preparation_storage_failure_isolated_to_one_person(self):
        from contextlib import nullcontext
        from types import SimpleNamespace
        from .production_worker import preparation,TZ
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);broken=root/'preparation/week-2026-11-23-r3/1';broken.parent.mkdir(parents=True);broken.write_text('坏目录')
            plan=dict(week_start='2026-11-23',users=[dict(user_id=i,user_email=f'user{i}@example.test') for i in [1,2]])
            evaluated=[]
            with patch.dict('sys.modules',{'disk_guard':SimpleNamespace(require_space=lambda *_:None)}), \
                patch('tools.zhiyongli.rebuild.production_worker.datetime',SimpleNamespace(now=lambda _:datetime(2026,11,29,23,tzinfo=TZ))), \
                patch('tools.zhiyongli.rebuild.production_worker.source_connection',return_value=nullcontext(object())), \
                patch('tools.zhiyongli.rebuild.production_worker.source_snapshot'), \
                patch('tools.zhiyongli.rebuild.production_worker.evaluate',side_effect=lambda state,job,*args,**kwargs:evaluated.append(job['user_id'])):
                self.assertTrue(preparation(plan,root,None,None,[]))
                self.assertTrue(preparation(plan,root,None,None,[]))
            self.assertEqual(evaluated,[2])
            self.assertTrue((root/'preparation-errors/week-2026-11-23-r3/1.json').exists())
            self.assertTrue((root/'preparation/week-2026-11-23-r3/2/finished.json').exists())

    def test_preparation_covers_month_and_does_not_restart_with_first_user_each_night(self):
        from contextlib import nullcontext
        from types import SimpleNamespace
        from .production_worker import preparation,TZ
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);evaluated=[]
            plan=dict(week_start='2026-11-23',month_start='2026-11-01',users=[dict(user_id=i,user_email=f'u{i}@example.test') for i in (1,2)])
            current=[datetime(2026,11,27,23,tzinfo=TZ)]
            with patch.dict('sys.modules',{'disk_guard':SimpleNamespace(require_space=lambda *_:None)}), \
                patch('tools.zhiyongli.rebuild.production_worker.datetime',SimpleNamespace(now=lambda _:current[0])), \
                patch('tools.zhiyongli.rebuild.production_worker.source_connection',return_value=nullcontext(object())), \
                patch('tools.zhiyongli.rebuild.production_worker.source_snapshot'), \
                patch('tools.zhiyongli.rebuild.production_worker.evaluate',side_effect=lambda state,job,*a,**kw:evaluated.append((job['user_id'],job['period_type']))):
                preparation(plan,root,None,None,[])
                current[0]=datetime(2026,11,28,23,tzinfo=TZ)
                for _ in range(3):preparation(plan,root,None,None,[])
            self.assertEqual(evaluated,[(1,'week'),(2,'week'),(1,'month'),(2,'month')])

    def test_preparation_rounds_do_not_repeat_month_or_duplicate_successful_snapshots(self):
        from contextlib import nullcontext
        from types import SimpleNamespace
        from .production_worker import preparation,TZ
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);evaluated=[];current=[datetime(2026,11,28,0,tzinfo=TZ)]
            plan=dict(week_start='2026-11-23',month_start='2026-11-01',users=[dict(user_id=1,user_email='u@example.test')])
            with patch.dict('sys.modules',{'disk_guard':SimpleNamespace(require_space=lambda *_:None)}), \
                patch('tools.zhiyongli.rebuild.production_worker.datetime',SimpleNamespace(now=lambda _:current[0])), \
                patch('tools.zhiyongli.rebuild.production_worker.source_connection',return_value=nullcontext(object())), \
                patch('tools.zhiyongli.rebuild.production_worker.source_snapshot'), \
                patch('tools.zhiyongli.rebuild.production_worker.evaluate',side_effect=lambda state,job,*a,**kw:evaluated.append(job['period_type'])):
                self.assertTrue(preparation(plan,root,None,None,[]));self.assertTrue(preparation(plan,root,None,None,[]))
                current[0]=datetime(2026,11,28,18,tzinfo=TZ)
                self.assertFalse(preparation(plan,root,None,None,[]))
                current[0]=datetime(2026,11,29,18,tzinfo=TZ)
                self.assertTrue(preparation(plan,root,None,None,[]));self.assertFalse(preparation(plan,root,None,None,[]))
            self.assertEqual(evaluated,['week','month','week'])

    def test_paused_previous_round_finishes_before_collecting_the_new_round(self):
        from contextlib import nullcontext
        from types import SimpleNamespace
        from .production_worker import preparation,TZ
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);paths=[];current=[datetime(2026,11,28,0,tzinfo=TZ)]
            plan=dict(week_start='2026-11-23',users=[dict(user_id=1,user_email='u@example.test')])
            def evaluate(state,job,path,*a,**kw):
                paths.append(path)
                if len(paths)==1:raise WindowPaused('窗口关闭')
            with patch.dict('sys.modules',{'disk_guard':SimpleNamespace(require_space=lambda *_:None)}), \
                patch('tools.zhiyongli.rebuild.production_worker.datetime',SimpleNamespace(now=lambda _:current[0])), \
                patch('tools.zhiyongli.rebuild.production_worker.source_connection',return_value=nullcontext(object())), \
                patch('tools.zhiyongli.rebuild.production_worker.source_snapshot'), \
                patch('tools.zhiyongli.rebuild.production_worker.evaluate',side_effect=evaluate):
                self.assertFalse(preparation(plan,root,None,None,[]))
                current[0]=datetime(2026,11,29,18,tzinfo=TZ)
                self.assertTrue(preparation(plan,root,None,None,[]));self.assertTrue(preparation(plan,root,None,None,[]))
            self.assertEqual(paths[0],paths[1]);self.assertNotEqual(paths[1],paths[2])


if __name__=='__main__':unittest.main()
