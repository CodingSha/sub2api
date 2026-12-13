"""可比较多个取证目标，仍须真实交付且不能自动形成员工事实。"""
import unittest
from unittest.mock import patch
from . import candidate_agent,candidate_protocol as protocol,candidate_wire
from .inventory import save
from . import test_candidate_context_flow as fixtures


class OpenTargetTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.ContextFlowTests();self.f.input_count=3;self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.case=self.f.case;save(self.case/'execution-policy.json',dict(require_model_exposure=True))
        self.marker=protocol.load(self.case/protocol.MARKER);self.before=(self.case/'manifest.json').read_bytes()

    def read(self,alias):
        return candidate_agent.dispatch(self.case,'context',dict(event_id=alias,cursor=0,scope='request'))

    def test_new_candidate_reads_third_real_target_without_creating_facts_or_scores(self):
        version='zhiyongli-evidence-candidate-20261210.106'
        save(self.case/protocol.MARKER,dict(self.marker,version=version))
        with patch.object(protocol,'VERSION',version):
            for alias in ['r1','r3','r5']:
                value=self.read(alias);decoded=candidate_wire.decode(value)
                self.assertTrue(decoded['records']);self.assertNotEqual(decoded.get('phase'),'checkpoint_required')
            self.assertEqual(protocol.load(self.case/'task-reading-progress.json'),['r1','r3','r5'])
            self.assertIsNone(decoded['context_checkpoint']['remaining_new_contexts'])
            self.assertFalse((self.case/'task-agent-staged.json').exists())
            self.assertFalse((self.case/'candidate-selection.json').exists())
            self.assertEqual((self.case/'manifest.json').read_bytes(),self.before)

    def test_new_read_still_requires_model_delivery_and_rejects_outside_source(self):
        version='zhiyongli-evidence-candidate-20261210.106'
        save(self.case/protocol.MARKER,dict(self.marker,version=version))
        with patch.object(protocol,'VERSION',version):
            self.read('r1');self.read('r3');value=self.read('r5')
            record=next(row for row in candidate_wire.decode(value)['records']if row['event_id']=='r5')
            ref=dict(event_id='r5',span_id=record['spans'][0]['span_id'])
            with self.assertRaises(ValueError):self.f.e.cite(ref)
            self.f.expose(value);self.assertEqual(self.f.e.cite(ref)['record_alias'],'r5')
            with self.assertRaises(ValueError):self.read('not-in-frozen-source')
            self.assertEqual((self.case/'manifest.json').read_bytes(),self.before)

    def test_old_frozen_candidate_keeps_two_target_boundary(self):
        version='zhiyongli-evidence-candidate-20261210.105'
        save(self.case/protocol.MARKER,dict(self.marker,version=version))
        with patch.object(protocol,'VERSION',version):
            self.read('r1');self.read('r3');result=candidate_wire.decode(self.read('r5'))
            self.assertEqual(result['phase'],'checkpoint_required');self.assertEqual(result['records'],[])
            self.assertEqual(protocol.load(self.case/'task-reading-progress.json'),['r1','r3'])

    def test_page_advance_uses_saved_rows_without_skipping_or_rewriting_them(self):
        version='zhiyongli-evidence-candidate-20261210.106'
        save(self.case/protocol.MARKER,dict(self.marker,version=version))
        with patch.object(protocol,'VERSION',version):
            page=protocol.dispatch(self.case,'batch',dict(cursor=0));self.f.expose(page)
            groups=candidate_wire.decode(page)['groups'];self.assertEqual(len(groups),3)
            rows=[dict(group_id=g['group_id'],disposition='unresolved',task_id=None,reason='合成待核，不评员工',refs=[g['occurrence_ref']])for g in groups]
            protocol.dispatch(self.case,'dispositions',dict(items=rows[:2]))
            with self.assertRaises(ValueError):protocol.dispatch(self.case,'save_batch',dict(items=[],next_cursor=None))
            protocol.dispatch(self.case,'save_batch',dict(items=rows[2:],next_cursor=None))
            original=(self.case/'source-dispositions.json').read_bytes()
            result=protocol.dispatch(self.case,'save_batch',dict(items=[],next_cursor=None))
            self.assertEqual(result['state'],'navigation_saved')
            self.assertEqual((self.case/'source-dispositions.json').read_bytes(),original)
            with self.assertRaises(ValueError):protocol.dispatch(self.case,'save_batch',dict(items=[],next_cursor=999))
            with self.assertRaises(ValueError):protocol.dispatch(self.case,'save_batch',dict(items=[dict(rows[0],reason='不能借续页改写')],next_cursor=None))
            old='zhiyongli-evidence-candidate-20261210.105'
            save(self.case/protocol.MARKER,dict(self.marker,version=old))
            with patch.object(protocol,'VERSION',old):
                with self.assertRaises(ValueError):protocol.dispatch(self.case,'save_batch',dict(items=[],next_cursor=None))
            self.assertEqual((self.case/'source-dispositions.json').read_bytes(),original)
