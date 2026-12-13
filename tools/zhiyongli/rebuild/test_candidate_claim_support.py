"""断言研究的来源、范围、预算与不可改分边界；合成材料不是语义金标。"""
from copy import deepcopy
import shutil
import unittest
from unittest.mock import patch

from . import candidate_claim_support as claims,candidate_protocol as protocol,test_candidate_resolution as fixtures
from .inventory import save
from .timeline import digest


class ClaimSupportTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.ResolutionTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.case=self.f.f.root/'claims'
        staged=protocol.load(self.f.parent/'task-agent-staged.json')
        staged['analysis']['tasks'][0]['outcome_refs']=[dict(event_id='r2',quote='已经部署')]
        save(self.f.parent/'task-agent-staged.json',staged)
        with patch.object(claims,'audit',return_value=dict(cumulative_requests=2)):
            self.packet=claims.prepare(self.f.parent,self.f.review,self.case,'t1',program_fixture=True)
        task=protocol.load(self.f.parent/'task-agent-staged.json')['analysis']['tasks'][0]
        self.goal=task['goal_refs'][0];self.artifact=task['outcome_refs'][0]

    def expose_material(self):
        cursor=0
        while True:
            value=claims.dispatch(self.case,'material',dict(cursor=cursor));self.f.f.expose(self.case,value)
            if value['next_cursor'] is None:break
            cursor=value['next_cursor']

    def row(self):
        return dict(id='c1',claim='合成答复存在但关键事实尚无法核实',artifact_refs=[self.artifact],
            goal_relation='necessary',goal_reason='直接关系到当前问题，合成测试不指定分数',goal_refs=[self.goal],
            support_relation='unresolved',source_refs=[],scope_status='unresolved',scope_refs=[],
            explanation='当前夹具没有独立来源，不能用答案自己的断言证明答案',limitations=[])

    def finish(self,ids):
        return claims.dispatch(self.case,'finish',dict(coverage=[dict(goal='合成问题',goal_refs=[self.goal],status='uncertain',claim_ids=ids,reason='已记录当前未知')],limitations=[]))

    def test_unread_material_does_not_gain_claim_and_unknown_never_gains_score(self):
        with self.assertRaisesRegex(ValueError,'完整读取'):claims.dispatch(self.case,'claim',self.row())
        self.expose_material();claims.dispatch(self.case,'claim',self.row());self.finish(['c1'])
        result=protocol.load(self.case/'submitted.json')
        self.assertFalse(result['score_changes_allowed']);self.assertFalse(result['production_import_allowed'])
        self.assertFalse(result['semantic_correctness_verified']);self.assertEqual(result['claims'][0]['support_relation'],'unresolved')
        self.assertNotIn('level',result['claims'][0])

    def test_answer_cannot_act_as_its_own_independent_source(self):
        self.expose_material();row=self.row();row.update(support_relation='direct',source_refs=[self.artifact])
        with self.assertRaisesRegex(ValueError,'来源正文'):claims.dispatch(self.case,'claim',row)
        self.assertFalse((self.case/claims.STAGED).exists())

    def test_claim_cannot_overwrite_or_accept_score_field(self):
        self.expose_material();row=self.row();claims.dispatch(self.case,'claim',row);claims.dispatch(self.case,'claim',row)
        changed=deepcopy(row);changed['explanation']='换成支持原结论'
        with self.assertRaisesRegex(ValueError,'不覆盖'):claims.dispatch(self.case,'claim',changed)
        injected=dict(row,level=3)
        with self.assertRaises(ValueError):claims.dispatch(self.case,'claim',injected)

    def test_coverage_cannot_drop_unfavorable_claim_and_tampering_cannot_finish(self):
        self.expose_material();claims.dispatch(self.case,'claim',self.row())
        with self.assertRaisesRegex(ValueError,'不丢弃'):self.finish([])
        value=protocol.load(self.case/claims.STAGED);value['c1']['explanation']='改写成充分支持'
        save(self.case/claims.STAGED,value)
        with self.assertRaisesRegex(ValueError,'原始参数'):self.finish(['c1'])

    def test_parent_binding_and_copy_guard_prevent_new_unbound_session(self):
        self.assertEqual(protocol.load(self.case/'resume-parent.json')['cumulative_requests'],2)
        self.assertEqual(protocol.load(self.case/'execution-budget.json')['max_requests'],100)
        other=self.f.f.root/'copied-claims';shutil.copytree(self.case,other)
        with self.assertRaisesRegex(ValueError,'复制'):claims.inputs(other)
        p=self.f.parent/'report.json';p.write_bytes(p.read_bytes()+b' ')
        with self.assertRaisesRegex(ValueError,'原件已改变'):claims.inputs(self.case)

    def test_goal_citation_cannot_spill_into_unrelated_text_in_same_record(self):
        self.expose_material();packet=protocol.load(self.case/claims.PACKET)
        window=packet['goal_windows'][0];window['start']+=1
        packet['sha256']=digest({k:v for k,v in packet.items() if k!='sha256'});save(self.case/claims.PACKET,packet)
        with self.assertRaisesRegex(ValueError,'问题原文范围'):claims.dispatch(self.case,'claim',self.row())
