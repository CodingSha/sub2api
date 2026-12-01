import json
import copy
import hashlib
import tempfile
import unittest
from pathlib import Path

from .period_shards import VERSION, build_synthesis_packet, validate_synthesis_packet
from .source_sharding import VERSION as PLAN_VERSION
from .inventory import save
from .timeline import digest


def candidate(name, score=70, status="scored", behavior_id="b1", behavior="明确目标"):
    return {
        "version": "zhiyongli-period-review-20261128.9",
        "case_id": "case-1",
        "rule_id": "pmje8-fact-selection-20261128.1",
        "rule_sha256": "rule-sha",
        "period": {"start": "2026-11-09", "end": "2026-11-15"},
        "limitations": [],
        "items": [
            {"item_code": "P1", "state": status, "score": score if status == "scored" else None,
             "necessary_gap": False, "blocking": status in {"data_pending", "needs_review"},
             "summary": name, "band_reason": "有依据", "adjacent_band_reason": None,
             "behavior_ids": [behavior_id] if status == "scored" else [], "linked_items": [], "limitations": []},
            *[{"item_code": code, "state": "no_opportunity", "score": None, "necessary_gap": False,
               "blocking": False, "summary": "无可评行为", "band_reason": "", "adjacent_band_reason": None,
               "behavior_ids": [], "linked_items": [], "limitations": []}
              for code in ("P2", "M1", "M2", "J1", "J2", "E1", "E2")]],
        "behaviors": [{"id": behavior_id, "task_id": "t1", "item_code": "P1", "fact_ids": ["f1"],
                       "effect": "support", "behavior": behavior, "reason": "有依据", "responsibility": None,
                       "evidence_stage": "current_instruction", "limitations": []}],
        "calculation": {"status": "scored", "score": score, "dimensions": []},
        "publication": "research_candidate",
    }


class PeriodShardTests(unittest.TestCase):
    def test_shards_are_namespaced_and_never_averaged(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            scope, plan, entries = fixture_sources(root, [candidate("片段一", score=100), candidate("片段二", score=20, behavior_id="b2")])
            packet = build_synthesis_packet(entries, parent_scope=scope, shard_plan=plan, source_complete=True)
            validate_synthesis_packet(packet)
            self.assertEqual(packet["status"], "data_pending")
            self.assertIsNone(packet["calculation"]["score"])
            self.assertEqual(packet["coverage"]["shard_count"], 2)
            self.assertEqual(len(packet["observations"]["P1"]), 2)
            self.assertEqual(len(packet["behaviors"]), 2)
            self.assertTrue(all(row["id"].startswith("s") for row in packet["behaviors"]))

    def test_same_words_and_local_task_ids_do_not_merge_different_sources(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            scope, plan, entries = fixture_sources(root, [candidate("片段一", behavior_id="b1"), candidate("片段二", behavior_id="b9")])
            packet = build_synthesis_packet(entries, parent_scope=scope, shard_plan=plan, source_complete=True)
            self.assertEqual(packet["coverage"]["duplicate_behavior_count"], 0)
            self.assertTrue(all(row['duplicate_of'] is None for row in packet['behaviors']))

    def test_inconsistent_period_or_rule_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            one = candidate("片段一")
            two = candidate("片段二")
            two["rule_id"] = "other"
            scope, plan, entries = fixture_sources(root, [one, two])
            with self.assertRaisesRegex(ValueError, "同一冻结规则"):
                build_synthesis_packet(entries, parent_scope=scope, shard_plan=plan, source_complete=True)

    def test_partial_plan_preserves_missing_shards_and_refuses_false_closure(self):
        with tempfile.TemporaryDirectory() as temp:
            scope, plan, entries = fixture_sources(Path(temp), [candidate('一'), candidate('二')])
            value=build_synthesis_packet(entries[:1],parent_scope=scope,shard_plan=plan,source_complete=False)
            self.assertEqual(value['source_binding']['user_id'],'58')
            self.assertEqual(value['coverage']['missing_shard_ids'],['s002'])
            self.assertEqual(value['coverage']['unprocessed_records'],1)
            with self.assertRaisesRegex(ValueError,'尚未齐备'):
                build_synthesis_packet(entries[:1],parent_scope=scope,shard_plan=plan,source_complete=True)

    def test_foreign_user_or_duplicate_candidate_cannot_enter_packet(self):
        with tempfile.TemporaryDirectory() as temp:
            scope, plan, entries=fixture_sources(Path(temp),[candidate('一')])
            with self.assertRaisesRegex(ValueError,'重复提交'):
                build_synthesis_packet(entries*2,parent_scope=scope,shard_plan=plan,source_complete=False)
            manifest=entries[0]/'manifest.json';value=json.loads(manifest.read_text());value['user_id']='another'
            save(manifest,value)
            with self.assertRaisesRegex(ValueError,'来源不符'):
                build_synthesis_packet(entries,parent_scope=scope,shard_plan=plan,source_complete=False)

    def test_unknown_receipt_or_changed_period_packet_is_rejected(self):
        for mode in ['unknown','changed_packet']:
            with self.subTest(mode=mode),tempfile.TemporaryDirectory() as temp:
                scope,plan,entries=fixture_sources(Path(temp),[candidate('一')]);directory=entries[0]
                if mode=='unknown': save(directory/'response-1.json',dict(stopReason='aborted'))
                else: save(directory/'period-packet.json',dict(changed=True))
                with self.assertRaises(ValueError):
                    build_synthesis_packet(entries,parent_scope=scope,shard_plan=plan,source_complete=False)


def fixture_sources(root, candidates):
    """仅构造来源绑定的离线夹具，不作为模型质量或真实执行的证明。"""
    parent=root/'scope';parent.mkdir()
    period=candidates[0]['period'];timeline=str(root/'timeline.sqlite')
    rows=[dict(event_id=f'event-{i}',revision='revision',body_sha256=f'body-{i}') for i in range(len(candidates))]
    manifest=dict(user_id='58',timeline=timeline,period=period,records=rows,case_id='whole-case')
    save(parent/'manifest.json',manifest)
    planned=[];directories=[]
    for index, original in enumerate(candidates):
        fact=root/'facts'/f's{index+1:03d}';directory=root/'periods'/f's{index+1:03d}'
        fact.mkdir(parents=True);directory.mkdir(parents=True)
        local=dict(manifest,records=[rows[index]],case_id=f'case-{index}')
        save(fact/'manifest.json',local);save(directory/'manifest.json',local)
        planned.append(dict(shard_id=fact.name,directory=str(fact),records=1))
        save(directory/'period-shard.json',dict(fact_scope=str(fact),parent_scope=str(parent),case_id=local['case_id']))
        packet=dict(case_id=local['case_id'],rubric=dict(rule_id=original['rule_id'],sha256=original['rule_sha256']))
        value=copy.deepcopy(original);value.update(case_id=local['case_id'],packet_sha256=digest(packet))
        save(directory/'period-packet.json',packet);save(directory/'period-packet-sha.json',dict(sha256=digest(packet)))
        save(directory/'submitted.json',value);save(directory/'validation.json',dict(candidate_sha256=digest(value)))
        save(directory/'run-state.json',dict(state='completed',runtime='pi',model='deepseek-v4.1-flash-local',requests=1))
        save(directory/'request-1.json',dict(payload=dict(model='deepseek-v4.1-flash-local',reasoning_effort='high')))
        save(directory/'response-1.json',dict(stopReason='stop'));save(directory/'http-1.json',dict(status=200))
        save(directory/'implementation-manifest.json',dict(files={'fixture':'fixture'}))
        save(directory/'citations.json',{})
        directories.append(directory)
    plan=dict(version=PLAN_VERSION,parent_scope=str(parent),parent_case_id=manifest['case_id'],
              source_sha256=hashlib.sha256((parent/'manifest.json').read_bytes()).hexdigest(),shards=planned)
    plan['sha256']=digest(plan);target=root/'shard-plan.json';save(target,plan)
    return parent,target,directories


if __name__ == "__main__":
    unittest.main()
