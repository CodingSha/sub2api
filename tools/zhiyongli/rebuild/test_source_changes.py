"""变化导航保留新增AI反馈，技术编号变化不触发重复取证。"""
import base64
import json
import unittest
from unittest.mock import patch

from . import test_task_memory as fixtures
from .evidence import Evidence, freeze
from .inventory import save
from .source_changes import read, signature
from .stream_source import build_index
from .task_index import build as task_index
from .timeline import build


class SourceChangesTests(unittest.TestCase):
    setUp=fixtures.TaskMemoryTests.setUp
    tearDown=fixtures.TaskMemoryTests.tearDown
    ref=fixtures.TaskMemoryTests.ref
    def test_signature_ignores_only_import_locations(self):
        row=dict(id='old',request_row=1,revision=1,capture_id='old',body_sha256='original',metadata='human',kind='text')
        self.assertEqual(signature(row),signature(dict(row,id='new',request_row=2,revision=2,capture_id='new')))
        for change in [dict(body_sha256='changed'),dict(metadata='control'),dict(kind='tool_call')]:
            self.assertNotEqual(signature(row),signature(dict(row,**change)))

    @patch('tools.zhiyongli.rebuild.source_changes.audit',return_value=dict(ready_for_semantic_review=True))
    def test_identical_source_has_no_changes_and_different_person_has_no_delta_claim(self,_):
        task_index(self.current)
        result=read(self.target)
        self.assertTrue(result['available'])
        self.assertEqual(result['added_or_revised_records'],0)
        self.assertEqual(result['removed_or_revised_records'],0)
        self.target.manifest['user_id']='other'
        self.assertFalse(read(self.target)['available'])

    @patch('tools.zhiyongli.rebuild.source_changes.audit',return_value=dict(ready_for_semantic_review=True))
    def test_new_ai_feedback_is_discoverable_without_new_human_input(self,_):
        original=self.root/'original'
        fields=(original/'fixture.tsv').read_text().strip().split('\t')
        fields[0]='2';fields[23]='2026-11-02 08:01:00+08'
        fields[16]=base64.b64encode(json.dumps(dict(messages=[dict(role='assistant',content='正在检查')])).encode()).decode()
        fields[17]=base64.b64encode('检查结果存在差异'.encode()).decode()
        with (original/'fixture.tsv').open('a') as handle:handle.write('\t'.join(fields)+'\n')
        source=self.root/'delta-source.sqlite';timeline=self.root/'delta-timeline.sqlite';output=self.root/'delta.json'
        build_index(original,source,output);build(source,timeline,output)
        current=self.root/'delta';freeze(timeline,current,'fixture','session');task_index(current)
        save(current/'prior-task-memory.json',json.loads((self.current/'prior-task-memory.json').read_text()))
        evidence=Evidence(current)
        try:
            result=read(evidence)
            self.assertTrue(result['available'])
            self.assertEqual(result['added_or_revised_records'],2)
            self.assertEqual(result['removed_or_revised_records'],0)
            self.assertEqual(result['candidate_texts'],0)
            self.assertEqual(result['changed_requests'],1)
            self.assertEqual(len(result['contexts']),1)
            self.assertEqual(result['contexts'][0]['protocol_role'],'assistant')
        finally:evidence.close()


if __name__=='__main__':unittest.main()
