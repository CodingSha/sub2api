"""跨周期只复用同人的未变原文事实，不继承分数或绕过来源校验。"""
import json
import unittest
from unittest.mock import patch

from . import test_evidence as fixtures
from .evidence import Evidence
from .inventory import save
from .task_agent import dispatch
from .task_index import build
from .task_memory import read
from .timeline import digest


class TaskMemoryTests(unittest.TestCase):
    def setUp(self):
        fixtures.EvidenceTests.setUp(self)
        self.directory=self.root/'scope';build(self.directory)
        self.evidence.dispatch('window',{},'source.json')
        value=fixtures.EvidenceTests.value(self)
        dispatch(self.directory,'task',dict(input_attributions=value['input_attributions'],task=value['tasks'][0]))
        candidate=json.loads((self.directory/'task-agent-staged.json').read_text())
        candidate['items']=[dict(item_code='P1',score=100)]
        save(self.directory/'submitted.json',candidate)
        self.current=self.root/'current';self.current.mkdir()
        (self.current/'manifest.json').write_bytes((self.directory/'manifest.json').read_bytes())
        save(self.current/'prior-task-memory.json',[dict(directory=str(self.directory),candidate_sha256=digest(candidate))])
        self.target=Evidence(self.current)

    def tearDown(self):
        self.target.close();fixtures.EvidenceTests.tearDown(self)

    def ref(self,*args,**kwargs):return fixtures.EvidenceTests.ref(self,*args,**kwargs)

    @patch('tools.zhiyongli.rebuild.task_memory.audit',return_value=dict(ready_for_semantic_review=True))
    def test_reuse_returns_real_quotes_and_facts_without_scores(self,_):
        value=read(self.target)
        self.assertEqual(len(value['cached_tasks']),1)
        task=value['cached_tasks'][0]['task']
        self.assertTrue(task['id'].startswith('m'))
        self.assertLess(len(task['id']),40)
        self.assertLess(len(task['process'][0]['id']),80)
        self.assertEqual(task['process'][0]['refs'][0]['quote'],'只检查')
        self.assertEqual(value['records'][0]['spans'][0]['text'],'只检查')
        self.assertNotIn('items',value['cached_tasks'][0])

    @patch('tools.zhiyongli.rebuild.task_memory.audit',return_value=dict(ready_for_semantic_review=True))
    def test_cross_person_reuse_is_rejected(self,_):
        self.target.manifest['user_id']='another-person'
        with self.assertRaisesRegex(ValueError,'跨人'):read(self.target)

    @patch('tools.zhiyongli.rebuild.task_memory.audit',return_value=dict(ready_for_semantic_review=True))
    def test_changed_current_source_is_not_reused(self,_):
        original=self.target._row
        def changed(alias):
            row=dict(original(alias));row['body_sha256']='changed';return row
        with patch.object(self.target,'_row',side_effect=changed):
            self.assertEqual(read(self.target)['cached_tasks'],[])

    @patch('tools.zhiyongli.rebuild.task_memory.audit',return_value=dict(ready_for_semantic_review=True))
    def test_changed_parent_candidate_is_rejected(self,_):
        candidate=json.loads((self.directory/'submitted.json').read_text());candidate['items']=[]
        save(self.directory/'submitted.json',candidate)
        with self.assertRaisesRegex(ValueError,'候选已改变'):read(self.target)

    @patch('tools.zhiyongli.rebuild.task_memory.audit',return_value=dict(ready_for_semantic_review=True))
    def test_restore_requires_actual_full_page_exposure_and_never_inherits_scores(self,_):
        save(self.current/'execution-policy.json',dict(require_model_exposure=True))
        result=dispatch(self.current,'memory',dict(cursor=0))
        identity=result['cached_tasks'][0]['task']['id']
        with self.assertRaisesRegex(ValueError,'实际读取'):
            dispatch(self.current,'restore_task',dict(task_id=identity))
        save(self.current/'exposures/actual.json',dict(case_id=self.target.manifest['case_id'],result_sha256=[digest(result)]))
        restored=dispatch(self.current,'restore_task',dict(task_id=identity))
        self.assertEqual(restored['saved_task'],identity)
        saved=json.loads((self.current/'task-agent-staged.json').read_text())
        self.assertEqual(saved['items'],[])
        self.assertEqual(saved['analysis']['tasks'],[result['cached_tasks'][0]['task']])
        self.assertEqual(saved['analysis']['input_attributions'],result['cached_tasks'][0]['input_attributions'])
        self.assertEqual(dispatch(self.current,'restore_task',dict(task_id=identity))['saved_task'],identity)
        with self.assertRaisesRegex(ValueError,'完整事实页'):
            dispatch(self.current,'restore_task',dict(task_id='invented'))

    @patch('tools.zhiyongli.rebuild.task_memory.audit',return_value=dict(ready_for_semantic_review=True))
    def test_memory_deduplicates_identical_quote_delivery_without_losing_facts(self,_):
        result=read(self.target)
        self.assertEqual(len(result['records']),1)
        self.assertEqual(len(result['cached_tasks'][0]['task']['process']),1)

    @patch('tools.zhiyongli.rebuild.task_memory.audit',return_value=dict(ready_for_semantic_review=True))
    def test_same_period_memory_prevents_duplicate_week_and_month_versions(self,_):
        import shutil
        monthly=self.root/'monthly';shutil.copytree(self.directory,monthly)
        week=dict(start='2026-11-02T00:00:00+08:00',end='2026-11-09T00:00:00+08:00')
        month=dict(start='2026-11-01T00:00:00+08:00',end='2026-12-01T00:00:00+08:00')
        for folder,period in [(self.directory,week),(monthly,month),(self.current,month)]:
            manifest=json.loads((folder/'manifest.json').read_text());manifest['period']=period
            manifest.pop('case_id');manifest['case_id']=digest(manifest);save(folder/'manifest.json',manifest)
            shutil.rmtree(folder/'reads',ignore_errors=True)
            source=Evidence(folder)
            try:source.dispatch('window',{},'source.json')
            finally:source.close()
        candidate=json.loads((monthly/'submitted.json').read_text());candidate['summary']='同月准备事实'
        save(monthly/'submitted.json',candidate)
        original=json.loads((self.current/'prior-task-memory.json').read_text())
        save(self.current/'prior-task-memory.json',original+[dict(directory=str(monthly),candidate_sha256=digest(candidate))])
        self.target.close();self.target=Evidence(self.current)
        result=read(self.target)
        self.assertEqual(result['total'],1)
        self.assertEqual(result['cached_tasks'][0]['parent_candidate_sha256'],digest(candidate))


if __name__=='__main__':unittest.main()
