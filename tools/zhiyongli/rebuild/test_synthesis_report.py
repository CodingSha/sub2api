import json
import copy
import tempfile
import unittest
from pathlib import Path

from .period_shards import build_synthesis_packet
from .synthesis_report import merge_reports
from .test_period_shards import candidate, fixture_sources
from .timeline import digest


def report():
    return {
        "version": "zhiyongli-process-report-20261128.2", "status": "research_candidate",
        "model": "deepseek-v4.1-flash-local",
        "period": {"start": "2026-11-09", "end": "2026-11-15", "scope_kind": "study_batch", "timestamp_basis": "audit_capture"},
        "summary": "片段", "calculation": {"status": "data_pending", "score": None, "dimensions": []},
        "rule": {"rule_id": "pmje8-fact-selection-20261128.1", "sha256": "rule-sha",
                 "items": [{"item_code": code, "name": code, "criterion": "criterion"}
                           for code in ("P1", "P2", "M1", "M2", "J1", "J2", "E1", "E2")]},
        "items": [{"item_code": "P1", "assessments": [{"id": "b1", "task_id": "t1", "fact_ids": ["f1"], "support": ["c1"], "counter": [], "reason": "r", "behavior": "b"}], "score": 70}],
        "tasks": [{"id": "t1", "title": "任务", "goal": "目标", "goal_refs": ["c1"], "process": [{"id": "f1", "text": "事实", "refs": ["c1"]}], "outcome": "结果", "outcome_refs": ["c1"], "limitations": []}],
        "citations": {"c1": {"id": "c1", "quote": "原文"}},
        "coverage": {"frozen_records": 1, "fact_records": 1, "unprocessed_records": 0, "source_complete": False, "all_facts_ready": True},
        "limitations": [], "source": {"case_id": "case-1", "implementation_manifest_sha256": "impl"},
    }


class SynthesisReportTests(unittest.TestCase):
    def test_merge_keeps_tasks_and_citations_but_blocks_score(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            packet, reports = bound_reports(root)
            merged = merge_reports(reports, packet)
            self.assertEqual(merged["calculation"]["status"], "data_pending")
            self.assertIsNone(merged["calculation"]["score"])
            self.assertEqual(len(merged["tasks"]), 1)
            self.assertTrue(any(key.startswith("s1:") for key in merged["citations"]))
            self.assertTrue(all(item["state"] == "data_pending" for item in merged["items"]))
            self.assertEqual(merged["items"][0]["assessments"][0]["fact_ids"], ["s1:s001:t1:f1"])

    def test_reports_must_match_every_bound_candidate_even_if_reordered(self):
        with tempfile.TemporaryDirectory() as temp:
            packet,reports=bound_reports(Path(temp),2)
            merged=merge_reports(list(reversed(reports)),packet)
            self.assertEqual(len(merged['tasks']),2)
            for invalid in [reports[:1],reports*2]:
                with self.assertRaises(ValueError):merge_reports(invalid,packet)

    def test_foreign_user_or_rule_is_rejected_with_valid_report_digest(self):
        for target in ['user','candidate','rule']:
            with self.subTest(target=target),tempfile.TemporaryDirectory() as temp:
                packet,reports=bound_reports(Path(temp));row=reports[0]
                if target=='user':row['source']['user_id']='another'
                elif target=='candidate':row['source']['candidate_sha256']='another'
                else:row['rule']['sha256']='another'
                row.pop('sha256');row['sha256']=digest(row)
                with self.assertRaises(ValueError):merge_reports(reports,packet)

    def test_same_local_fact_ids_and_citation_words_preserve_their_real_sources(self):
        with tempfile.TemporaryDirectory() as temp:
            packet,reports=bound_reports(Path(temp));row=reports[0]
            extra=copy.deepcopy(row['tasks'][0]);extra['id']='t2';row['tasks'].append(extra)
            behavior=copy.deepcopy(row['items'][0]['assessments'][0]);behavior.update(id='b2',task_id='t2',counter_fact_ids=['f1'])
            row['items'][0]['assessments'].append(behavior)
            row['citations']['c1'].update(quote='c1',context=dict(text='c1'),proof=dict(event_id='c1'))
            row.pop('sha256');row['sha256']=digest(row)
            merged=merge_reports(reports,packet);facts=[t['process'][0]['id'] for t in merged['tasks']]
            self.assertEqual(len(set(facts)),2)
            self.assertEqual(merged['items'][0]['assessments'][1]['fact_ids'],[facts[1]])
            self.assertEqual(merged['items'][0]['assessments'][1]['counter_fact_ids'],[facts[1]])
            citation=next(iter(merged['citations'].values()))
            self.assertEqual(citation['quote'],'c1');self.assertEqual(citation['context']['text'],'c1')
            self.assertEqual(citation['proof']['event_id'],'c1')

    def test_field_problems_and_outcome_context_keep_their_task_after_merging(self):
        with tempfile.TemporaryDirectory() as temp:
            packet,reports=bound_reports(Path(temp));row=reports[0]
            row['quality_issues']=[dict(task_id='t1',section='limitations',status='revise',reason='说明待修订',issues=['wording'],review_sha256='review')]
            row['fact_constraints']={'f1':dict(blocked=False,status='supported'),'t1:outcome':dict(blocked=True,status='uncertain')}
            behavior=row['items'][0]['assessments'][0]
            behavior.update(context_fact_ids=['t1:outcome'],focuses=[dict(fact_id='f1',quote='原句不替换')])
            row.pop('sha256');row['sha256']=digest(row)
            merged=merge_reports(reports,packet);task=merged['tasks'][0]
            self.assertEqual(merged['quality_issues'][0]['task_id'],task['id'])
            self.assertEqual(merged['quality_issues'][0]['reason'],'说明待修订')
            result=merged['items'][0]['assessments'][0]
            self.assertEqual(result['context_fact_ids'],[task['id']+':outcome'])
            self.assertEqual(result['focuses'],[dict(fact_id=task['process'][0]['id'],quote='原句不替换')])
            self.assertTrue(merged['fact_constraints'][task['id']+':outcome']['blocked'])
            self.assertFalse(merged['fact_constraints'][task['process'][0]['id']]['blocked'])
            self.assertIsNone(merged['calculation']['score'])


def bound_reports(root,count=1):
    values=[candidate('片段') for _ in range(count)]
    for value in values:value['period']=report()['period']
    scope,plan,entries=fixture_sources(root,values)
    packet=build_synthesis_packet(entries,parent_scope=scope,shard_plan=plan,source_complete=False)
    reports=[]
    for directory in entries:
        value=json.loads((directory/'submitted.json').read_text());row=report()
        row['source']=dict(user_id='58',case_id=value['case_id'],candidate_sha256=digest(value),
                           implementation_manifest_sha256=digest(json.loads((directory/'implementation-manifest.json').read_text())))
        row['sha256']=digest(row);reports.append(row)
    return packet,reports


if __name__ == "__main__":
    unittest.main()
