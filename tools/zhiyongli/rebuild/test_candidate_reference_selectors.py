"""显式引用索引只定位原文，不过滤缺失证据，也不改变能力或评分判断。"""
from copy import deepcopy
import unittest
from types import SimpleNamespace

from . import candidate_payload, candidate_saved_facts, quality_agent
from .efficiency import refs


class SelectorTests(unittest.TestCase):
    def setUp(self):
        self.text=dict(event_id='r1',quote='合成已交付原文，只用于合同检查')
        self.missing=dict(event_id='r2',observation='empty_content')
        self.facts={'t1:f1':dict(id='t1:f1',refs=[self.text,self.missing])}

    def test_explicit_selector_preserves_whole_fact_and_missing_sibling(self):
        before=deepcopy(self.facts)
        options=candidate_saved_facts.reference_selectors(list(self.facts.values()))
        self.assertEqual(options['t1:f1'],[dict(fact_id='t1:f1',ref_index=0),dict(fact_id='t1:f1',ref_index=1)])
        self.assertEqual(quality_agent.fact_refs(self.facts,[options['t1:f1'][0]],selectors=True),[self.text])
        whole=quality_agent.fact_refs(self.facts,['t1:f1'],selectors=True)
        self.assertEqual(whole,[self.text,self.missing]);self.assertEqual(self.facts,before)
        evidence=SimpleNamespace(cite=lambda ref:ref)
        with self.assertRaisesRegex(ValueError,'只引用已读片段'):refs(evidence,whole,saved_facts=True)
        self.assertEqual(refs(evidence,[self.text],saved_facts=True),[self.text])

    def test_selector_cannot_cross_facts_guess_indices_or_bypass_default_contract(self):
        for value in [dict(fact_id='another',ref_index=0),dict(fact_id='t1:f1',ref_index=2),dict(fact_id='t1:f1',ref_index=True),self.text]:
            with self.assertRaises(ValueError):quality_agent.fact_refs(self.facts,[value],selectors=True)
        with self.assertRaises(ValueError):quality_agent.fact_refs(self.facts,[dict(fact_id='t1:f1',ref_index=0)])
        self.assertEqual(quality_agent.fact_refs(self.facts,['t1:f1']),[self.text,self.missing])

    def test_three_reference_limit_still_applies_after_expansion(self):
        facts={f'f{i}':dict(refs=[dict(event_id=f'r{i}',quote='合成文字')]) for i in range(4)}
        from .test_candidate_decision import worksheet
        value=worksheet();value['requirements'][0]['support_refs']=list(facts)
        with self.assertRaisesRegex(ValueError,'超过三条'):candidate_payload.decision('P11',value,facts)

