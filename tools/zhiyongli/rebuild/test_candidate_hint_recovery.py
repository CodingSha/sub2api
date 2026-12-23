"""提示修复只能解释已交付原文的误拒；不增加请求、不采用失败提交。"""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from . import candidate_hint_recovery as recovery
from .timeline import digest


class HintRecoveryTests(unittest.TestCase):
    def test_delivery_preserves_every_non_hint_field(self):
        raw = dict(event_id='r1', spans=[dict(span_id='s1', text='合成原文')])
        receipt = dict(result=raw, result_sha256=digest(raw))
        hint = ('\n持久检查点：已存导航处置0组，已存任务0个，未保存阅读锚点2个，累计已发送4/100次模型请求（不表示全部成功）。'
                '先保存当前已核的本人要求、实际反馈及结果边界，再补能改变判断的必要原文；不要等全期所有目标读完才save_task_process。'
                '恢复时以这些已存事实及实际剩余导航为准，不从全期目录重新开始。阅读不自动形成事实；未读不能冒称缺证，不为节省请求编造事实、代表性或评分。')
        def payload(value):
            return dict(messages=[dict(content=json.dumps(value, ensure_ascii=False))])
        actual = payload(dict(raw, next_step=hint))
        self.assertEqual(recovery._deliveries(actual, [receipt]), {digest(raw)})
        self.assertEqual(recovery._deliveries(actual, [receipt], repair=False), set())
        for changed in (dict(raw, next_step='任意提示'), dict(raw, event_id='r2', next_step=hint),
                        dict(raw, spans=[], next_step=hint), dict(raw, next_step=hint, extra=True)):
            self.assertEqual(recovery._deliveries(payload(changed), [receipt]), set())
        self.assertEqual(recovery._deliveries(payload(raw), [receipt], repair=False), {digest(raw)})

    @unittest.skipUnless(os.environ.get('ZHIYONGLI_HINT_FAILURE_FIXTURE'), '未指定私有原生失败现场')
    def test_real_failure_and_bounded_recovery_without_model(self):
        parent = Path(os.environ['ZHIYONGLI_HINT_FAILURE_FIXTURE']).resolve()
        proof = recovery.verify_failure(parent)
        self.assertEqual(proof['cumulative_requests'], 20)
        self.assertEqual(len(proof['corrected_calls']), 10)
        self.assertFalse(proof['failed_arguments_adopted'])
        with tempfile.TemporaryDirectory(prefix='hint-recovery-check-') as temp:
            root = Path(temp)
            # 离线验证不领取真实恢复登记，只用mock检查准备边界及复制合同。
            from .production_runner import recover
            target = root/'assessment'
            recover(parent, target, 1)
            self.assertEqual(json.loads((target/'resume-parent.json').read_text())['cumulative_requests'], 20)
            self.assertFalse((target/'task-agent-staged.json').exists())
            self.assertFalse((target/'implementation-manifest.json').exists())
            with patch.object(recovery, 'audit', return_value=dict(cumulative_requests=0, unknown_requests=0, known_failures=0, issues=[])):
                with self.assertRaises(ValueError):
                    recovery.verify_failure(parent)
        self.assertEqual(recovery.verify_failure(parent)['files'], proof['files'])


if __name__ == '__main__':
    unittest.main()
