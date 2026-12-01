"""复用只限文本用途；不同请求、未知回执和修订不能扩张为本人证据。"""
import base64
import json
import sqlite3
import unittest

from . import test_evidence as fixtures
from .inventory import save
from .navigation import build
from .navigation_reuse import annotate, navigation, prepare_batch, verify
from .routing import dispatch
from .stream_source import build_index
from .timeline import build as build_timeline


class NavigationReuseTests(unittest.TestCase):
    def setUp(self):
        fixtures.EvidenceTests.setUp(self)
        fields=(self.root/'original/fixture.tsv').read_text().strip().split('\t')
        rows=[]
        # 三份相同输入，其中第三次请求含不同参数，不能仅凭相同正文沿用用途。
        for number, temperature in [(1, 0), (2, 0), (3, 1)]:
            current=list(fields);current[0]=str(number);current[1]='request-'+str(number)
            payload=dict(model='fixture', input='请生成会话标题', temperature=temperature)
            current[16]=base64.b64encode(json.dumps(payload,ensure_ascii=False).encode()).decode()
            rows.append('\t'.join(current)+'\n')
        original=self.root/'repeated';original.mkdir()
        (original/'fixture.tsv').write_text(''.join(rows))
        self.source=self.root/'repeat-source.sqlite';self.timeline=self.root/'repeat-timeline.sqlite'
        build_index(original,self.source,self.root/'source.json')
        build_timeline(self.source,self.timeline,self.root/'timeline.json')
        self.nav=self.root/'navigation.json'
        value=build(self.timeline,self.source,self.nav,start='2026-11-01T00:00:00+08:00',
                    end='2026-11-09T00:00:00+08:00',excluded_service_key_ids=[179,230],excluded_user_ids=[])
        self.group=value['purpose_groups'][0]
        self.route=self.root/'purpose'
        prepare_batch(self.nav,self.route,[self.group['group_id']])

    def tearDown(self):
        fixtures.EvidenceTests.tearDown(self)

    def complete(self, *, purpose='automation_control'):
        dispatch(self.route,'read',{})
        dispatch(self.route,'finish',dict(items=[dict(input_id='r1',purpose=purpose,
            reason='输入要求生成会话标题',refs=[dict(event_id='r1',span_id='L1')])],
            limitations=['只识别文本用途，不能推断实际发起人']))
        save(self.route/'run-state.json',dict(runtime='pi',model='deepseek-v4.1-flash-local',state='completed',requests=1))
        save(self.route/'request-1.json',dict(payload=dict(model='deepseek-v4.1-flash-local',reasoning_effort='high')))
        save(self.route/'response-1.json',dict(stopReason='toolUse'))

    def test_exact_request_reuse_keeps_each_occurrence_and_unknown_attribution(self):
        self.complete();path=self.root/'reuse.json'
        result=annotate(self.nav,[self.route],path)
        self.assertEqual(result['summary'],dict(source_input_occurrences=3,purpose_hint_occurrences=2,
                         inherited_hint_occurrences=1,remaining_without_hint=1))
        self.assertEqual(result['new_model_requests'],0)
        first,second=result['annotations']
        self.assertNotEqual(first['event_id'],second['event_id'])
        self.assertTrue(first['purpose_reviewed_directly']);self.assertFalse(second['purpose_reviewed_directly'])
        self.assertNotIn('reason',first['parent'])
        self.assertTrue(all(row['attribution']=='unconfirmed' and not row['can_exclude_from_scoring'] for row in (first,second)))
        self.assertEqual(verify(path),result)

    def test_business_or_ambiguous_purpose_is_not_inherited(self):
        for purpose in ['business_request','mixed','unresolved']:
            with self.subTest(purpose=purpose):
                if (self.route/'submitted.json').exists():
                    (self.route/'submitted.json').unlink()
                self.complete(purpose=purpose)
                self.assertEqual(annotate(self.nav,[self.route])['annotations'],[])

    def test_unknown_parent_request_blocks_reuse(self):
        self.complete();(self.route/'response-1.json').unlink()
        with self.assertRaisesRegex(ValueError,'回执'):
            annotate(self.nav,[self.route])

    def test_missing_lower_or_conflicting_actual_effort_blocks_reuse(self):
        self.complete()
        for fields in [{}, dict(reasoning_effort='low'),
                       dict(reasoning_effort='high',reasoning=dict(effort='low'))]:
            with self.subTest(fields=fields):
                save(self.route/'request-1.json',dict(payload=dict(model='deepseek-v4.1-flash-local',**fields)))
                with self.assertRaisesRegex(ValueError,'high'):
                    annotate(self.nav,[self.route])

    def test_parent_revision_invalidates_saved_hints(self):
        self.complete();path=self.root/'reuse.json';annotate(self.nav,[self.route],path)
        candidate=json.loads((self.route/'submitted.json').read_text())
        candidate['limitations'].append('补充限制')
        save(self.route/'submitted.json',candidate)
        with self.assertRaisesRegex(ValueError,'已变化'):
            verify(path)

    def test_inactive_occurrence_cannot_receive_old_purpose(self):
        self.complete();event=self.group['members'][1]['event_id']
        with sqlite3.connect(self.timeline) as db:
            db.execute('UPDATE events SET active=0 WHERE id=?',(event,))
        with self.assertRaisesRegex(ValueError,'失效或修订'):
            annotate(self.nav,[self.route])

    def test_legacy_route_is_not_silently_upgraded(self):
        self.complete();candidate=json.loads((self.route/'submitted.json').read_text())
        candidate['version']='zhiyongli-input-purpose-20261128.3'
        save(self.route/'submitted.json',candidate)
        with self.assertRaisesRegex(ValueError,'旧判断不能自动升级'):
            annotate(self.nav,[self.route])

    def test_modified_navigation_or_duplicate_group_is_rejected(self):
        with self.assertRaisesRegex(ValueError,'不同导航组'):
            prepare_batch(self.nav,self.root/'duplicate',[self.group['group_id']]*2)
        value=json.loads(self.nav.read_text());value['purpose_groups'][0]['user_id']='other'
        save(self.nav,value)
        with self.assertRaisesRegex(ValueError,'摘要不符'):
            navigation(self.nav)

    def test_existing_annotation_cannot_be_overwritten(self):
        self.complete();path=self.root/'reuse.json';annotate(self.nav,[self.route],path)
        before=path.read_bytes()
        with self.assertRaisesRegex(ValueError,'已存在'):
            annotate(self.nav,[self.route],path)
        self.assertEqual(path.read_bytes(),before)


if __name__=='__main__':
    unittest.main()
