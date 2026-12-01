"""缺终态不能凭HTTP200、已有候选或进程退出变成完整成功。"""
import json
from pathlib import Path
import tempfile
import unittest

from .execution import audit,terminal


class ExecutionTests(unittest.TestCase):
    def test_known_output_limit_and_provider_failure_are_not_unknown(self):
        self.assertEqual(terminal('pi',dict(stopReason='length')),'output_limit')
        self.assertEqual(terminal('pi',dict(stopReason='error',rawStopReason='failed',responseId='r')),'provider_failure')
        self.assertEqual(terminal('pi',dict(stopReason='error',errorMessage='连接中断')),'unknown')
        self.assertEqual(terminal('dsh',dict(reason=dict(kind='error',failure=dict(code='CONTEXT_WINDOW_EXCEEDED')))),'provider_failure')
        self.assertEqual(terminal('dsh',dict(reason=dict(kind='error',failure=dict(code='MALFORMED_RESPONSE')))),'provider_failure')

    def test_http200_and_saved_candidate_do_not_replace_terminal_receipt(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            (root/'run-state.json').write_text(json.dumps(dict(runtime='pi',model='deepseek-v4.1-flash-local',requests=1,state='completed')))
            (root/'request-1.json').write_text('{"payload":{"model":"deepseek-v4.1-flash-local"}}')
            (root/'http-1.json').write_text('{"status":200}')
            (root/'submitted.json').write_text('{"case_id":"fixture"}')
            result=audit(root)
            self.assertEqual(result['unknown_requests'],1);self.assertFalse(result['ready_for_semantic_review'])
            (root/'response-1.json').write_text('{"stopReason":"stop"}')
            self.assertTrue(audit(root)['ready_for_semantic_review'])


if __name__=='__main__':unittest.main()
