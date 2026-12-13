"""全部属性自动路由与追加原件约束；合成检查不是实际语义真值。"""
from copy import deepcopy
import json
import unittest

from . import candidate_source_supplement as supplement
from . import test_candidate_semantic_inventory as fixtures
from .inventory import save
from .timeline import digest


class SourceSupplementTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.SemanticInventoryTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.root=self.f.root;self.source=self.root/'source';self.artifact=self.root/'artifact';self.case=self.root/'supplement'
        for directory in (self.source,self.artifact,self.case):directory.mkdir()
        source=self.f.input('source',sources=[self.f.source]);artifact=self.f.input('artifact',artifacts=[self.f.artifact])
        result=self.f.artifact_result();second=self.f.atom('c2');second['property']='另一属性';result['units'][0]['claims'].append(second)
        for directory,value,result in [(self.source,source,self.f.source_result()),(self.artifact,artifact,result)]:
            save(directory/'semantic-input.json',value);save(directory/'submitted.json',self.f.stored(value,result))
        self.input=supplement.prepare(self.case,self.source,self.artifact)

    def result(self):
        entry=deepcopy(self.f.source_result()['entries'][0]);entry['id']='extra1'
        return dict(entries=[entry],query_outcomes=[dict(query_id=q['id'],status='limited',source_ids=['extra1'],reason='合成来源仅保留原始边界，不判断产物真假') for q in self.input['queries']],limitations=[])

    def test_all_queries_keep_complete_hypotheses_without_verdicts(self):
        self.assertEqual([q['id'] for q in self.input['queries']],['c1','c2'])
        original=json.loads((self.artifact/'submitted.json').read_text())['result']['units'][0]
        self.assertEqual([q['hypothesis'] for q in self.input['queries']],original['claims'])
        self.assertTrue(all(q['artifact_quote']==original['quote'] and q['artifact_event_id']==original['event_id']
                            and q['hypothesis_is_source_fact'] is False for q in self.input['queries']))
        self.assertNotIn('artifact_inventory',self.input);self.assertNotIn('artifacts',self.input)
        self.assertIn('并行执行',supplement.prompt(self.input))
        self.assertIn('同时执行',supplement.prompt(self.input))

    def test_predicate_argument_and_scope_survive_query_projection(self):
        artifact=json.loads((self.artifact/'submitted.json').read_text())
        claim=artifact['result']['units'][0]['claims'][0]
        claim.update(subject='机身内部',property='是否包含',value='电源系统',scope='基础型号')
        query=supplement.query_projection(artifact)[0]
        self.assertEqual(query['hypothesis'],claim)
        self.assertEqual(query['artifact_quote'],artifact['result']['units'][0]['quote'])
        self.assertFalse(query['hypothesis_is_source_fact'])

    def test_rehashing_a_dropped_query_or_inserting_an_answer_does_not_bypass_origin(self):
        for change in ('drop','answer','scope','quote','source_fact'):
            value=deepcopy(self.input)
            if change=='drop':value['queries']=value['queries'][:1]
            elif change=='answer':value['queries'][0]['hypothesis']['value']='人为替换答案'
            elif change=='scope':value['queries'][0]['hypothesis']['scope']='任意型号'
            elif change=='quote':value['queries'][0]['artifact_quote']='人为更换原句'
            else:value['queries'][0]['hypothesis_is_source_fact']=True
            value['sha256']=digest({k:v for k,v in value.items() if k!='sha256'});save(self.case/'semantic-input.json',value)
            with self.assertRaisesRegex(ValueError,'保留全部'):supplement.packet(self.case)

    def test_old_source_ids_cannot_be_overwritten_and_new_quotes_must_be_literal(self):
        result=self.result();supplement.validate(self.input,result)
        result['entries'][0]['id']='s1'
        with self.assertRaisesRegex(ValueError,'不可覆盖'):supplement.validate(self.input,result)
        result=self.result();result['entries'][0]['source_quote']='来源没有这句话'
        with self.assertRaisesRegex(ValueError,'source_quote不在所填refs'):supplement.validate(self.input,result)

    def test_every_query_including_unconfirmed_must_have_a_result(self):
        result=self.result();result['query_outcomes']=result['query_outcomes'][:1]
        with self.assertRaisesRegex(ValueError,'保留全部属性'):supplement.validate(self.input,result)
        result=self.result();row=result['query_outcomes'][0];row.update(status='explicit',source_ids=[])
        with self.assertRaisesRegex(ValueError,'绑定真实来源'):supplement.validate(self.input,result)
        row['status']='not_observed';supplement.validate(self.input,result)

    def test_only_actual_full_query_prompt_can_freeze_appendix_and_parent_stays_unchanged(self):
        before=(self.source/'submitted.json').read_bytes();result=self.result()
        with self.assertRaisesRegex(ValueError,'实际请求未交付'):supplement.finish(self.case,result)
        save(self.case/'run-state.json',dict(requests=1))
        save(self.case/'request-1.json',dict(payload=dict(messages=[
            dict(role='user',content=[dict(type='text',text=supplement.prompt(self.input))])
        ])))
        saved=supplement.finish(self.case,result);self.assertFalse(saved['employee_capability_judged'])
        self.assertEqual((self.source/'submitted.json').read_bytes(),before)
        proof=json.loads((self.case/'submitted.json').read_text());self.assertEqual(proof['previous_source_sha256'],self.input['previous_source_inventory']['sha256'])
        with self.assertRaisesRegex(ValueError,'已冻结'):supplement.finish(self.case,result)


if __name__=='__main__':unittest.main()
