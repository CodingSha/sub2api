"""空来源零模型处理、损坏拒绝与中断恢复。"""
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from . import test_evidence as fixtures
from .evidence import freeze_period
from .inventory import save
from .quality_rule import VERSION
from .task_index import build
from .empty_source import prepare, verify
from .production_runner import ProductionRunner


class EmptySourceTests(unittest.TestCase):
    setUpBase=fixtures.EvidenceTests.setUp
    tearDown=fixtures.EvidenceTests.tearDown

    def setUp(self):
        self.setUpBase();self.directory=self.root/'empty'
        freeze_period(self.root/'timeline.sqlite',self.root/'source.sqlite',self.directory,'fixture',
                      '2026-11-09T00:00:00+08:00','2026-11-16T00:00:00+08:00',[179,230])
        build(self.directory);save(self.directory/'quality-rule.json',dict(rule_id=VERSION))

    def test_runner_skips_model_and_rebuilds_completion_receipt(self):
        runner=ProductionRunner(self.root,runtime=self.root/'unused',model_config=self.root/'unused-config',model_slot=self.root/'slot')
        with patch.object(runner,'_launch',side_effect=AssertionError('空来源不能调用模型')):
            report=runner.evaluate(self.directory)
            self.assertIsNone(report['calculation']['score']);self.assertIsNone(report['calculation']['rating'])
            self.assertEqual(report['execution_proof']['requests'],0)
            self.assertEqual(report['coverage']['frozen_records'],0)
            (self.directory/'production-state.json').unlink()
            self.assertEqual(runner.evaluate(self.directory),report)
        self.assertFalse((self.directory/'run-state.json').exists())
        self.assertEqual(json.loads((self.directory/'production-state.json').read_text())['state'],'completed')
        with self.assertRaises(ValueError):runner.evaluate(self.directory,provisional=True)

    def test_existing_or_nonempty_work_is_never_overwritten(self):
        build(self.root/'scope')
        self.assertIsNone(prepare(self.root/'scope'))
        save(self.directory/'run-state.json',dict(requests=1))
        self.assertIsNone(prepare(self.directory))

    def test_partial_build_and_changed_scope_do_not_turn_into_empty_completion(self):
        with patch('tools.zhiyongli.rebuild.quality_agent.finish',side_effect=ValueError('合成中断')):
            with self.assertRaises(ValueError):prepare(self.directory)
        self.assertFalse((self.directory/'source-empty').exists())
        report=prepare(self.directory,provisional=True)
        self.assertIsNone(report['calculation']['score'])
        save(self.directory/'task-index.json',dict(source_records=1))
        with self.assertRaisesRegex(ValueError,'改变'):verify(self.directory)

    def test_changed_report_is_rejected(self):
        prepare(self.directory)
        path=self.directory/'source-empty/formal-report.json';value=json.loads(path.read_text())
        value['calculation']['score']='85.0';save(path,value)
        with self.assertRaisesRegex(ValueError,'改变'):verify(self.directory)


def export_fixture(path):
    from .backend_bundle import convert
    case=EmptySourceTests();case.setUp()
    try:
        report=prepare(case.directory)
        from .timeline import digest
        report['source']['user_id']='2';report.pop('sha256');report['sha256']=digest(report)
        save(Path(path),convert(report,user_email='synthetic@example.test'))
    finally:case.tearDown()
