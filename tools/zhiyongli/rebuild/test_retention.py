"""清理必须保住周/月与恢复依赖，且不能越出智用力目录。"""
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from . import retention
from .inventory import save
from .replay_scheduler import local_lock, ExecutionSlotBusy
from .timeline import digest
from .worktime import VERSION


class RetentionTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name).resolve()/'state';self.root.mkdir()
        self.patch=patch.object(retention,'ROOTS',(self.root,));self.patch.start();self.addCleanup(self.patch.stop)
        save(self.root/'preparation-queue.json',{})

    def prepared(self,number,*,user='1',state='completed',kind='week',start='2026-11-30'):
        p=self.root/'preparation'/f'{kind}-{start}-r{number}-{VERSION}'/user;p.mkdir(parents=True)
        value=dict(user_id=user,period=dict(start=start+'T00:00:00+08:00',worktime_scope=dict(version=VERSION)),records=[])
        value['case_id']=digest(value);save(p/'manifest.json',value)
        save(p/'production-state.json',dict(state=state,execution_directory=str(p)))
        (p/'payload.bin').write_bytes(b'synthetic-not-aihub-data')
        return p

    def queue(self,number,*,pending=None):
        value=dict(completed_round=number)
        if pending:value.update(pending_directory=str(pending),pending_round=int(pending.parent.name.split('-r')[1].split('-')[0]))
        save(self.root/'preparation-queue.json',{'week-2026-11-30-1-'+VERSION:value})

    def fact(self,path,number):
        f=self.root/'facts/1'/f'week-2026-11-{number:02d}.json'
        save(f,dict(directory=str(path),candidate_sha256='a'*64));os.utime(f,(number,number))
        return f

    def test_completed_new_round_frees_only_superseded_unreferenced_round(self):
        old=self.prepared(1);new=self.prepared(2);self.queue(2);self.fact(new,30)
        # 完成后的导航记录不再用于读旧目录；本轮引用和判断已有独立证据。
        save(new/'prior-task-memory.json',[dict(directory=str(old))])
        preview=retention.cleanup(self.root)
        self.assertEqual(preview['removable'],[str(old)]);self.assertTrue(old.exists())
        result=retention.cleanup(self.root,apply=True)
        self.assertFalse(old.exists());self.assertTrue(new.exists());self.assertEqual(result['removed'],[str(old)])
        self.assertEqual(retention.cleanup(self.root,apply=True)['removed'],[])
        runs=json.loads(next((self.root/'maintenance/retention').glob('*.json')).read_text())['runs']
        self.assertEqual(len(runs),2);self.assertEqual(runs[0]['removed'],[str(old)])

    def test_pending_round_and_its_previous_facts_survive_until_complete(self):
        old=self.prepared(1);new=self.prepared(2,state='running');self.queue(1,pending=new)
        save(new/'prior-task-memory.json',[dict(directory=str(old))])
        self.assertEqual(retention.cleanup(self.root)['removable'],[])
        (new/'production-state.json').unlink()  # 采集完成但Pi还未开始，同样不能清除。
        self.assertEqual(retention.cleanup(self.root)['removable'],[])

    def test_formal_month_and_recursive_resume_protect_original_week_sources(self):
        first=self.prepared(1);second=self.prepared(2);unneeded=self.prepared(3)
        job=self.root/'jobs/99';job.mkdir(parents=True)
        save(job/'production-state.json',dict(state='completed',execution_directory=str(job)))
        save(job/'closure-reuse.json',dict(parent=str(second)))
        save(second/'resume-parent.json',dict(directory=str(first),files={}))
        self.assertEqual(retention.cleanup(self.root)['removable'],[str(unneeded)])
        retention.cleanup(self.root,apply=True);self.assertTrue(first.exists());self.assertTrue(second.exists());self.assertTrue(job.exists())

    def test_program_finish_and_failed_original_budget_are_kept(self):
        parent=self.prepared(1,state='needs_attention');other=self.prepared(2)
        repair=self.root/'repairs/finish-20261202/1';repair.mkdir(parents=True)
        save(repair/'finish-replay.json',dict(parent=str(parent),chain=[dict(directory=str(parent))]))
        self.fact(repair,30);save(parent/'run-state.json',dict(state='budget_exhausted',cumulative_requests=100))
        before=(parent/'run-state.json').read_bytes();retention.cleanup(self.root,apply=True)
        self.assertEqual(before,(parent/'run-state.json').read_bytes());self.assertTrue(repair.exists());self.assertFalse(other.exists())

    def test_nested_file_reference_also_preserves_ancestor_recovery_dependencies(self):
        first=self.prepared(1);second=self.prepared(2);unused=self.prepared(3)
        nested=second/'facts';nested.mkdir();(nested/'proof.json').write_text('{}')
        save(second/'resume-parent.json',dict(directory=str(first)))
        job=self.root/'jobs/77';job.mkdir(parents=True)
        save(job/'production-state.json',dict(state='completed',proof=str(nested/'proof.json')))
        result=retention.cleanup(self.root,apply=True)
        self.assertEqual(result['removed'],[str(unused)])
        self.assertTrue(first.exists());self.assertTrue(second.exists())

    def test_only_last_three_memory_pointers_are_used_and_older_active_parent_stays(self):
        paths=[self.prepared(n) for n in range(1,5)];facts=[self.fact(p,n) for n,p in enumerate(paths,1)]
        preview=retention.cleanup(self.root);self.assertEqual(preview['expired_facts'],[str(facts[0])])
        retention.cleanup(self.root,apply=True);self.assertFalse(paths[0].exists());self.assertFalse(facts[0].exists())
        self.assertTrue(all(p.exists() for p in paths[1:]))

    def test_shared_source_only_drops_unreferenced_cache_objects(self):
        cache=self.root/'source-cache';objects=cache/'objects';objects.mkdir(parents=True)
        linked=objects/('a'*64+'.json');orphan=objects/('b'*64+'.json');linked.write_text('{}');orphan.write_text('{}')
        snapshot=self.root/'snapshot';snapshot.mkdir();os.link(linked,snapshot/'object.json')
        with sqlite3.connect(cache/'source-index.sqlite') as db:
            db.execute('CREATE TABLE revisions(revision TEXT PRIMARY KEY,object_sha TEXT NOT NULL)')
            db.executemany('INSERT INTO revisions VALUES(?,?)',[('linked',linked.stem),('orphan',orphan.stem)])
        result=retention.cleanup(self.root,apply=True)
        self.assertEqual(result['cache_objects_removed'],1);self.assertTrue(linked.exists());self.assertFalse(orphan.exists())
        with sqlite3.connect(cache/'source-index.sqlite') as db:self.assertEqual(db.execute('SELECT revision FROM revisions').fetchall(),[('linked',)])

    def test_foreign_root_and_symlinks_are_refused_before_any_deletion(self):
        old=self.prepared(1);foreign=Path(self.tmp.name)/'aihub';foreign.mkdir();protected=foreign/'original';protected.write_text('keep')
        with self.assertRaises(ValueError):retention.cleanup(foreign,apply=True)
        (old/'escape').symlink_to(foreign,target_is_directory=True)
        with self.assertRaises(ValueError):retention.cleanup(self.root,apply=True)
        self.assertEqual(protected.read_text(),'keep');self.assertTrue(old.exists())

    def test_missing_or_corrupt_dependency_stops_collection_not_scoring(self):
        old=self.prepared(1);new=self.prepared(2,state='running');self.queue(2,pending=new)
        save(new/'prior-task-memory.json',[dict(directory=str(self.root/'preparation/missing/1'))])
        retention.maintain(self.root,force=True)
        self.assertEqual(json.loads((self.root/'retention-status.json').read_text())['state'],'failed');self.assertTrue(old.exists())

    def test_cli_apply_cannot_race_worker(self):
        old=self.prepared(1)
        with local_lock(self.root/'control/worker.lock'):
            with self.assertRaises(ExecutionSlotBusy):retention.cleanup(self.root,apply=True)
        self.assertTrue(old.exists())

    def test_legacy_scope_and_unrelated_directories_are_never_candidates(self):
        p=self.root/'preparation/week-2026-11-30-r1/1';p.mkdir(parents=True);(p/'original').write_text('legacy')
        backup=self.root/'backup';backup.mkdir();(backup/'db.dump').write_text('keep')
        retention.cleanup(self.root,apply=True)
        self.assertTrue((p/'original').exists());self.assertTrue((backup/'db.dump').exists())

    def test_week_and_month_latest_rounds_are_retained_independently(self):
        week_old=self.prepared(1);week_new=self.prepared(2)
        month_old=self.prepared(1,kind='month',start='2026-12-01');month_new=self.prepared(2,kind='month',start='2026-12-01')
        save(self.root/'preparation-queue.json',{'week-2026-11-30-1-'+VERSION:dict(completed_round=2),
            'month-2026-12-01-1-'+VERSION:dict(completed_round=2)})
        result=retention.cleanup(self.root,apply=True)
        self.assertEqual(set(result['removed']),{str(week_old),str(month_old)})
        self.assertTrue(week_new.exists());self.assertTrue(month_new.exists())

    def test_real_formal_report_and_fact_readback_are_identical_after_cleanup(self):
        import shutil
        from . import test_task_quality as fixtures
        from .formal import build
        from .evidence import Evidence
        from .task_memory import read as read_memory
        fixture=fixtures.QualityAgentTests();fixture.setUp();self.addCleanup(fixture.tearDown)
        fixture.report();job=self.root/'jobs/88';shutil.copytree(fixture.directory,job)
        save(job/'production-state.json',dict(state='completed',execution_directory=str(job)))
        save(job/'run-state.json',dict(state='completed',runtime='pi',runtime_version='1.6.1',model='deepseek-v4.1-flash-local',requests=1))
        save(job/'request-1.json',dict(payload=dict(model='deepseek-v4.1-flash-local',reasoning_effort='high')))
        save(job/'response-1.json',dict(stopReason='stop'))
        save(job/'prior-task-memory.json',[dict(directory=str(job),candidate_sha256=digest(read_json(job/'submitted.json')))])
        before=build(job)
        with_memory=Evidence(job)
        try:memory_before=read_memory(with_memory)
        finally:with_memory.close()
        unused=self.prepared(1);retention.cleanup(self.root,apply=True)
        self.assertFalse(unused.exists());self.assertEqual(build(job),before)
        with_memory=Evidence(job)
        try:self.assertEqual(read_memory(with_memory),memory_before)
        finally:with_memory.close()

    def test_scheme_queue_protects_latest_preparation_without_touching_pmje(self):
        legacy=self.prepared(1);self.queue(1)
        old=self.prepared(2);new=self.prepared(3)
        suffix='-plan'+'a'*16
        for path in [old,new]:path.parent.rename(path.parent.with_name(path.parent.name+suffix))
        old=old.parent.with_name(old.parent.name+suffix)/'1';new=new.parent.with_name(new.parent.name+suffix)/'1'
        for path in [old,new]:save(path/'production-state.json',dict(state='completed',execution_directory=str(path)))
        queue=json.loads((self.root/'preparation-queue.json').read_text())
        queue['week-2026-11-30-1-'+VERSION+suffix]=dict(completed_round=3)
        save(self.root/'preparation-queue.json',queue)
        preview=retention.cleanup(self.root)
        self.assertEqual(preview['removable'],[str(old)])
        self.assertTrue(new.exists());self.assertTrue(legacy.exists())


def read_json(path):return json.loads(path.read_text())
