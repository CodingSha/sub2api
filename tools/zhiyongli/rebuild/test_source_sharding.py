import unittest
import base64
import json
from pathlib import Path

from .source_sharding import pack_groups,pack_inputs,plan,read_plan,active_plan,VERSION
from . import test_evidence as fixtures
from .evidence import Evidence,freeze_period,freeze_records,INTERACTION_POLICY
from .inventory import save
from .stream_source import build_index
from .timeline import build as build_timeline


class SourceShardingTests(unittest.TestCase):
    def test_packs_by_request_without_splitting_groups(self):
        groups = [dict(request_row=index, chars=chars, event_ids=[str(index)], session_id="s")
                  for index, chars in enumerate((30, 40, 90, 10), 1)]
        boxes = pack_groups(groups, max_chars=100, max_groups=2)
        self.assertEqual([[row["request_row"] for row in box["groups"]] for box in boxes], [[1, 2], [3, 4]])
        self.assertFalse(boxes[0]["oversized"])

    def test_marks_one_oversized_request_without_dropping_it(self):
        boxes = pack_groups([dict(request_row=1, chars=120, event_ids=["r1"], session_id="s")], max_chars=100)
        self.assertEqual(boxes[0]["chars"], 120)
        self.assertTrue(boxes[0]["oversized"])

    def test_large_agent_context_stays_with_inputs_without_own_capacity_charge(self):
        groups=[dict(request_row=i,chars=100000,candidate_chars=10 if i in {2,5} else 0,
                     candidate_inputs=int(i in {2,5})) for i in range(1,7)]
        boxes=pack_inputs(groups,max_chars=20,max_inputs=1)
        self.assertEqual([[row['request_row'] for row in box['groups']] for box in boxes],[[1,2,3,4],[5,6]])
        self.assertEqual([box['candidate_inputs'] for box in boxes],[1,1])
        self.assertEqual(sum(box['chars'] for box in boxes),600000)
        self.assertFalse(any(box['oversized'] for box in boxes))

    def test_one_request_over_input_limit_is_preserved_and_marked(self):
        boxes=pack_inputs([dict(request_row=1,chars=500,candidate_chars=300,candidate_inputs=20)],
                          max_chars=100,max_inputs=16)
        self.assertEqual(len(boxes),1);self.assertTrue(boxes[0]['oversized'])
        self.assertEqual(boxes[0]['candidate_inputs'],20)


class InputSourcePlanTests(unittest.TestCase):
    def setUp(self):
        fixtures.EvidenceTests.setUp(self)
        fields=(self.root/'original/fixture.tsv').read_text().strip().split('\t')
        original=self.root/'many';original.mkdir();rows=[]
        for i in range(1,9):
            current=list(fields);current[0]=str(i);current[1]='request-'+str(i)
            current[5]='7'
            payload=dict(input=[dict(role='user' if i in {1,8} else 'assistant',content='检查范围'+str(i))])
            current[16]=base64.b64encode(json.dumps(payload,ensure_ascii=False).encode()).decode()
            current[17]=base64.b64encode((('AI执行内容'+str(i))*5000).encode()).decode()
            rows.append('\t'.join(current)+'\n')
        (original/'fixture.tsv').write_text(''.join(rows))
        self.source=self.root/'many-source.sqlite';self.timeline=self.root/'many-timeline.sqlite'
        build_index(original,self.source,self.root/'source.json');build_timeline(self.source,self.timeline,self.root/'timeline.json')
        self.scope=self.root/'many-scope'
        freeze_period(self.timeline,self.source,self.scope,7,'2026-11-02T00:00:00+08:00',
                      '2026-11-09T00:00:00+08:00',[179,230],interaction_policy=INTERACTION_POLICY)

    def tearDown(self):fixtures.EvidenceTests.tearDown(self)

    def test_new_plan_keeps_all_context_and_exactly_inherits_started_shard(self):
        old=plan(self.scope,self.scope/'shards-v1',max_chars=1000,max_groups=2)
        self.assertEqual(len(old['shards']),8)
        inherited=old['shards'][0];parent=Path(inherited['directory'])
        save(parent/'run-state.json',dict(state='needs_receipt_review'))
        before=(parent/'manifest.json').read_bytes()
        value=plan(self.scope,self.scope/'input-shards-v2',max_chars=1000,max_groups=1,
                   capacity_basis='candidate_inputs',inherited=[inherited])
        self.assertEqual(len(value['shards']),2)
        self.assertTrue(value['shards'][0]['inherited'])
        self.assertEqual(value['shards'][0]['directory'],str(parent))
        self.assertEqual((parent/'manifest.json').read_bytes(),before)
        ids=[]
        for row in value['shards']:
            ids.extend(record['event_id'] for record in json.loads((Path(row['directory'])/'manifest.json').read_text())['records'])
        expected=json.loads((self.scope/'manifest.json').read_text())['records']
        self.assertEqual(len(ids),len(set(ids)));self.assertEqual(set(ids),{row['event_id'] for row in expected})
        save(self.scope/'active-source-plan.json',dict(version=VERSION,path='input-shards-v2/shard-plan.json',sha256=value['sha256']))
        self.assertEqual(read_plan(active_plan(self.scope)),value)

    def test_partial_request_cannot_be_inherited_into_new_plan(self):
        manifest=json.loads((self.scope/'manifest.json').read_text());partial=self.root/'partial'
        freeze_records(self.timeline,partial,'7',[manifest['records'][0]['event_id']],interaction_policy=INTERACTION_POLICY)
        with self.assertRaisesRegex(ValueError,'部分请求'):
            plan(self.scope,self.scope/'new',capacity_basis='candidate_inputs',
                 inherited=[dict(shard_id='s001',directory=str(partial),records=1)])
        self.assertFalse((self.scope/'new').exists())

    def test_noncontiguous_started_shards_preserve_global_source_order(self):
        old=plan(self.scope,self.scope/'shards-v1',max_chars=1000,max_groups=2)
        value=plan(self.scope,self.scope/'input-shards-v2',max_chars=1000,max_groups=1,
                   capacity_basis='candidate_inputs',inherited=[old['shards'][0],old['shards'][2]])
        actual=[item for shard in value['shards'] for item in
                json.loads((Path(shard['directory'])/'manifest.json').read_text())['records']]
        expected=json.loads((self.scope/'manifest.json').read_text())['records']
        self.assertEqual(actual,expected)


if __name__ == "__main__":
    unittest.main()
