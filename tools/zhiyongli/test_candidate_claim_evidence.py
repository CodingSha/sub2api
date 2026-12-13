"""判断前的真实输入须覆盖必要原文；后读、缺口和重签名不能追认。"""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from . import candidate_claim_evidence as verifier
from .rebuild.inventory import save
from .rebuild.timeline import digest


class BeforeCallTests(unittest.TestCase):
    def setUp(self):
        self.temporary=tempfile.TemporaryDirectory();self.addCleanup(self.temporary.cleanup)
        self.case=Path(self.temporary.name).resolve();(self.case/'reads').mkdir()

    def proof(self,name,start,end):
        body=dict(records=[dict(event_id='r1',start=start,end=end,spans=[dict(text='合成原文',start=start,end=end)])])
        sha=digest(body)
        save(self.case/'reads'/(name+'.json'),dict(input=dict(context_directory=str(self.case)),result=body,result_sha256=sha))
        return sha

    def test_later_delivery_does_not_validate_earlier_claim(self):
        first=self.proof('first',0,4);later=self.proof('later',4,8);window=[dict(event_id='r1',start=0,end=8)]
        def supplied(rows,**kwargs):return {digest(str(self.case)):{first} if rows[0]['requests']==1 else {first,later}}
        with patch.object(verifier,'model_deliveries',side_effect=supplied):
            with self.assertRaisesRegex(ValueError,'后续补读'):verifier.verify_before_call(self.case,1,window)
            verifier.verify_before_call(self.case,2,window)

    def test_overlapping_windows_cover_but_a_gap_does_not(self):
        first=self.proof('first',0,3);last=self.proof('last',5,8)
        with patch.object(verifier,'model_deliveries',return_value={digest(str(self.case)):{first,last}}):
            with self.assertRaisesRegex(ValueError,'必要原文'):verifier.verify_before_call(self.case,2,[dict(event_id='r1',start=0,end=8)])
        bridge=self.proof('bridge',2,6)
        with patch.object(verifier,'model_deliveries',return_value={digest(str(self.case)):{first,last,bridge}}):
            verifier.verify_before_call(self.case,3,[dict(event_id='r1',start=0,end=8)])

    def test_delivery_hash_cannot_authorize_changed_or_foreign_context_body(self):
        sha=self.proof('first',0,8)
        path=self.case/'reads/first.json';value=verifier.load(path)
        value['input']['context_directory']='/another/context';save(path,value)
        with patch.object(verifier,'model_deliveries',return_value={digest(str(self.case)):{sha}}):
            with self.assertRaisesRegex(ValueError,'必要原文'):verifier.verify_before_call(self.case,1,[dict(event_id='r1',start=0,end=8)])

    def test_initial_assessment_single_record_delivery_keeps_phase_and_original_coordinates(self):
        body=dict(event_id='r1',start=0,end=8,spans=[dict(text='合成原文',start=0,end=8)])
        sha=digest(body)
        save(self.case/'reads/single.json',dict(input=dict(context_directory=str(self.case)),result=body,result_sha256=sha))
        with patch.object(verifier,'model_deliveries',return_value={digest(str(self.case)):{sha}}) as supplied:
            verifier.verify_before_call(self.case,1,[dict(event_id='r1',start=0,end=8)],phase='candidate_assessment')
        self.assertEqual(supplied.call_args.kwargs['phase'],'candidate_assessment')
