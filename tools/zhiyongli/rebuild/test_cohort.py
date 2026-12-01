"""全量分区不能漏请求、把无会话装箱当任务，或丢失超长的原子来源。"""
from datetime import datetime
import sqlite3
import unittest

from . import test_evidence as fixtures
from .cohort import partitions,plan


class PartitionTests(unittest.TestCase):
    def row(self,number,*,session='s',at='2026-11-02T08:00:00+08:00',chars=10,inputs=1,revision='v1'):
        return dict(user_id='1',session_id=session,request_row=number,at_epoch=datetime.fromisoformat(at).timestamp(),
            revision=revision,candidate_inputs=inputs,candidate_chars=chars,event_count=2,truncated_requests=0,unmatched_responses=0)

    def split(self,rows):
        return list(partitions(rows,namespace='fixture',max_inputs=2,max_input_chars=100,max_requests=3))

    def test_every_request_is_kept_and_session_continuation_is_explicit(self):
        result=self.split([self.row(i) for i in range(1,6)])
        self.assertEqual([r['request_row'] for part in result for r in part['requests']],[1,2,3,4,5])
        self.assertEqual([part['candidate_inputs'] for part in result],[2,2,1])
        self.assertIsNone(result[0]['predecessor_partition_id'])
        self.assertEqual(result[1]['predecessor_partition_id'],result[0]['partition_id'])

    def test_no_session_does_not_create_a_task_or_implicit_predecessor(self):
        result=self.split([self.row(1,session=None),self.row(2,session=None,at='2026-11-03T08:00:00+08:00')])
        self.assertEqual(len(result),2)
        self.assertTrue(all(row['grouping']=='same_day_sources_only' and row['predecessor_partition_id'] is None for row in result))

    def test_one_oversized_request_is_retained_and_flagged(self):
        result=self.split([self.row(1,chars=500,inputs=5),self.row(2)])
        self.assertEqual(len(result),2);self.assertTrue(result[0]['oversized_input'])
        self.assertEqual(result[0]['requests'][0]['request_row'],1)

    def test_revision_change_invalidates_dependent_partitions(self):
        original=self.split([self.row(i) for i in range(1,6)])
        revised=self.split([self.row(1,revision='v2'),*[self.row(i) for i in range(2,6)]])
        self.assertTrue(all(a['partition_id']!=b['partition_id'] for a,b in zip(original,revised)))

    def test_week_boundary_keeps_separate_source_scope(self):
        result=self.split([self.row(1,at='2026-11-08T23:59:59+08:00'),self.row(2,at='2026-11-09T00:00:00+08:00')])
        self.assertEqual([row['week_start'] for row in result],['2026-11-02','2026-11-09'])
        self.assertIsNone(result[1]['predecessor_partition_id'])


class CohortSourceTests(unittest.TestCase):
    def setUp(self):fixtures.EvidenceTests.setUp(self)
    def tearDown(self):fixtures.EvidenceTests.tearDown(self)

    def test_source_coverage_and_service_exclusion_preserve_original(self):
        args=dict(start='2026-11-01T00:00:00+08:00',end='2026-11-26T00:00:00+08:00',excluded_user_ids=[22],
            max_inputs=8,max_input_chars=24000,max_requests=200)
        value=plan(self.root/'timeline.sqlite',self.root/'source.sqlite',self.root/'plan.json',excluded_service_key_ids=[179,230],**args)
        self.assertEqual(value['raw_requests'],1);self.assertEqual(value['partitioned_requests'],1)
        self.assertEqual(value['partitions'][0]['candidate_inputs'],1)
        excluded=plan(self.root/'timeline.sqlite',self.root/'source.sqlite',self.root/'excluded.json',excluded_service_key_ids=[1],**args)
        self.assertEqual(excluded['excluded_requests']['service_requests'],1)
        self.assertEqual(excluded['partitions'],[])
        with sqlite3.connect(self.root/'source.sqlite') as db:self.assertEqual(db.execute('SELECT count(*) FROM requests').fetchone()[0],1)


if __name__=='__main__':unittest.main()
