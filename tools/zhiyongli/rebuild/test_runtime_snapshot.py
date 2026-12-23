"""真实隔离源码、工具子进程和恢复初始化回归；不请求模型或访问生产。"""
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

from . import test_evidence as fixtures
from .evidence import freeze_period
from .inventory import save
from .production_runner import Incomplete, ProductionRunner, recover
from .quality_rule import VERSION
from .task_index import build

SOURCE = Path(__file__).resolve().parent


class RuntimeSnapshotTests(unittest.TestCase):
    def setUp(self):
        fixtures.EvidenceTests.setUp(self)
        self.evidence.close()
        self.directory = self.root/'period'
        freeze_period(self.root/'timeline.sqlite', self.root/'source.sqlite', self.directory,
                      'fixture', '2026-11-02T00:00:00+08:00', '2026-11-09T00:00:00+08:00', [179, 230])
        build(self.directory)
        save(self.directory/'quality-rule.json', dict(rule_id=VERSION))
        save(self.directory/'execution-budget.json', dict(
            case_id=json.loads((self.directory/'manifest.json').read_text())['case_id'],
            phase='task_analysis', max_requests=100))

    def tearDown(self):
        self.temporary.cleanup()

    def node(self, script, *, directory=None, contract='quality_agent_contract.cjs'):
        result = subprocess.run(['node', '-e',
            'const contract=require(process.argv[1]);const directory=process.argv[2];'+script,
            str(SOURCE/contract), str(directory or self.directory)], cwd=self.root,
            env=dict(os.environ, PYTHONPATH='', ZHIYONGLI_REBUILD_PYTHON=sys.executable),
            capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout) if result.stdout.strip() else None

    def test_default_contract_reads_nonempty_source_from_its_own_snapshot(self):
        result = self.node('''
            contract.prepare(directory);
            const overview=JSON.parse(contract.dispatch('task_overview',{},directory));
            const catalog=JSON.parse(contract.dispatch('task_catalog',{cursor:0},directory));
            const search=JSON.parse(contract.dispatch('search_tasks',{item_code:'P1',terms:['检查'],cursor:0},directory));
            const context=JSON.parse(contract.dispatch('read_task_context',{event_id:catalog.candidates[0].input_id,cursor:0},directory));
            console.log(JSON.stringify({overview,catalog,search,context}));
        ''')
        self.assertGreater(result['overview']['index']['source_records'], 0)
        self.assertEqual(result['search']['total'], 1)
        self.assertTrue(result['context']['records'])
        manifest = json.loads((self.directory/'implementation-manifest.json').read_text())
        self.assertIn('../plan/runtime.py', manifest['files'])

    def test_rotated_probe_rejects_retired_daytime_permit(self):
        self.node('contract.prepare(directory);')
        frozen = self.directory/'implementation/tools/zhiyongli/rebuild'
        manifest = json.loads((self.directory/'implementation-manifest.json').read_text())
        self.assertNotIn('v116_daytime.cjs', manifest['files'])
        # 故意不给模型配置，第二段只能到达配置检查，不能请求模型。
        missing = self.root/'absent-model.json'
        command = ['node', str(frozen/'pi_probe.mjs'), '--runtime', str(self.root),
            '--model-config', str(missing), '--output', str(self.root/'next'), '--enforce-window', 'true',
            '--state-root', str(self.root)]
        denied = subprocess.run(command, cwd=self.root, env=dict(os.environ, V116_DAY_QUEUE_SHA256='fixture'),
            capture_output=True, text=True, timeout=30)
        self.assertNotEqual(denied.returncode, 0)
        self.assertIn('隔离白天许可已收回', denied.stderr)
        result = subprocess.run(command, cwd=self.root, capture_output=True, text=True, timeout=30)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn('ERR_MODULE_NOT_FOUND', result.stderr)
        self.assertIn('ENOENT', result.stderr)
        self.assertIn(str(missing), result.stderr)
        self.assertFalse((self.root/'next/run-state.json').exists())

    def test_v116_progress_hint_does_not_change_signed_read_receipt(self):
        from . import candidate_protocol
        from .evidence import Evidence
        candidate_protocol.initialize(self.directory)
        result = self.node('''
            contract.prepare(directory);
            const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
            const tool=contract.toolsFor(directory).find(t=>t.name==='read_record');
            assert(tool.description.includes('持久检查点'));
            const raw=contract.dispatch('read_record',{event_id:'r1',start:0,max_chars:400},directory);
            const value=JSON.parse(raw);
            assert(!value.next_step);
            contract.expose(directory,{tool_result:raw},1);
            const files=fs.readdirSync(path.join(directory,'reads'));
            const matched=files.map(n=>JSON.parse(fs.readFileSync(path.join(directory,'reads',n))))
                .find(p=>JSON.stringify(p.result)===raw);
            assert(matched,'实际工具返回必须与读取回执完全一致');
            const exposure=JSON.parse(fs.readFileSync(path.join(directory,'exposures/request-1.json')));
            assert(exposure.result_sha256.includes(matched.result_sha256));
            console.log(raw);
        ''', contract='candidate_contract.cjs')
        with self.subTest('实际返回原句仍须通过原有引用校验'):
            evidence = Evidence(self.directory)
            try:
                ref = dict(event_id='r1', span_id=result['spans'][0]['span_id'])
                self.assertEqual(evidence.cite(ref)['quote'], result['spans'][0]['text'])
            finally:
                evidence.close()

    def test_actual_tool_reading_attribution_task_and_quality_save(self):
        result = self.node('''
            contract.prepare(directory);
            let request=0;
            function call(name,args) {
                const raw=contract.dispatch(name,args,directory);
                contract.expose(directory,{tool_result:raw},++request);
                return JSON.parse(raw);
            }
            const catalog=call('task_catalog',{cursor:0});
            const id=catalog.candidates[0].input_id;
            const raw=call('read_record',{event_id:id,start:0,max_chars:1000});
            const refs=[{event_id:id,span_id:raw.spans[0].span_id}];
            call('save_input_attributions',{items:[{event_id:id,kind:'person_instruction',reason:'合成输入明确范围',refs}]});
            const task={id:'t1',title:'合成检查任务',goal:'检查并限制为只读',goal_state:'observed',goal_refs:refs,
                process:[{id:'p1',person_stage:'current_instruction',text:'只检查，不修改',refs}],
                outcome:'AI自报部署，未见外部执行回执',outcome_refs:[],limitations:['合成测试']};
            call('save_task_process',{task});
            const observations=[1,2,3].map(i=>({task_id:'t1',facet_code:'P1'+i,state:'scored',level:3,
                reason:'合成要求明确范围',fact_ids:['t1:p1'],context_fact_ids:[],evidence_state:'sufficient',
                evidence_note:'只证明合成输入的当前要求',limitations:[],responsibility:null,excellence:null}));
            const saved=call('save_quality_item',{item_code:'P1',observations,capability_cases:[]});
            console.log(JSON.stringify({saved,progress:call('read_saved_progress',{})}));
        ''')
        self.assertEqual(len(result['progress']['tasks']), 1)
        self.assertEqual(len(result['progress']['items']), 1)
        self.assertEqual(len(result['progress']['remaining']), 7)

    def recovered(self):
        self.node('contract.prepare(directory);')
        policy = self.directory/'execution-policy.json'
        save(policy, dict(require_model_exposure=True, require_page_attribution=True))
        save(self.directory/'task-agent-staged.json', dict(
            analysis=dict(version='fixture', case_id='fixture', tasks=[], input_attributions=[], judgments=[], limitations=[]), items=[]))
        save(self.directory/'run-state.json', dict(state='failed_after_known_responses',
            requests=4, resume_requests=0, request_limit=100, producer_pid=2**30))
        target = self.root/'recovered'
        recover(self.directory, target, 1)
        return target

    def test_recovery_keeps_policy_progress_and_cumulative_budget(self):
        target = self.recovered()
        self.assertFalse((target/'implementation-manifest.json').exists())
        original = (self.directory/'execution-policy.json').read_bytes()
        progress = (target/'task-agent-staged.json').read_bytes()
        result = self.node('''
            contract.prepare(directory);
            const progress=JSON.parse(contract.dispatch('read_saved_progress',{},directory));
            const budget=require(process.argv[1].replace('quality_agent_contract.cjs','probe_budget.cjs')).resolveBudget(contract,directory);
            console.log(JSON.stringify({progress,budget}));
        ''', directory=target)
        self.assertEqual(result['budget']['resume_requests'], 4)
        self.assertEqual(result['budget']['request_limit'], 100)
        self.assertEqual((target/'execution-policy.json').read_bytes(), original)
        self.assertEqual((target/'task-agent-staged.json').read_bytes(), progress)

    def test_changed_recovery_policy_is_rejected(self):
        target = self.recovered()
        save(target/'execution-policy.json', dict(require_model_exposure=False))
        self.node("require('node:assert/strict').throws(()=>contract.prepare(directory),/策略/);", directory=target)

    def test_missing_recovery_policy_cannot_silently_lose_attribution_checks(self):
        target = self.recovered()
        (target/'execution-policy.json').unlink()
        self.node("require('node:assert/strict').throws(()=>contract.prepare(directory),/策略/);", directory=target)

    def test_unproven_policy_is_not_accepted_for_a_new_job(self):
        save(self.directory/'execution-policy.json', dict(require_model_exposure=True))
        self.node("require('node:assert/strict').throws(()=>contract.prepare(directory),/策略/);")

    def test_explicit_plan_uses_the_same_complete_snapshot(self):
        from ..plan.test_runtime import variant, registry, source_case
        plan = variant(3)
        with patch.dict(os.environ, ZHIYONGLI_PLAN_REGISTRY=str(registry(self.root, plan))):
            # source_case在自己的根目录建立合成来源，避免复用本测试的默认来源。
            plan_root = self.root/'explicit'
            plan_root.mkdir()
            directory = source_case(plan_root, plan)
            result = self.node('''
                contract.prepare(directory);
                const overview=JSON.parse(contract.dispatch('task_overview',{},directory));
                const rules=JSON.parse(contract.dispatch('read_plan_rules',{cursor:0},directory));
                console.log(JSON.stringify({overview,rules}));
            ''', directory=directory, contract='plan_agent_contract.cjs')
        self.assertEqual(len(result['overview']['rubric']['weights']), 3)
        self.assertTrue(result['rules'])

    def test_missing_dependency_is_recorded_before_any_model_request(self):
        contract = self.root/'broken-contract.cjs'
        # 在独立临时快照中模拟漏打包plan目录，真实运行初始化和Python依赖检查。
        contract.write_text('const base=require('+json.dumps(str(SOURCE/'quality_agent_contract.cjs'))+''');
            const fs=require('node:fs'),path=require('node:path');
            const original=fs.readdirSync;
            module.exports={...base,prepare:directory=>{
                fs.readdirSync=(p,...args)=>path.basename(path.resolve(p))==='plan'?[]:original(p,...args);
                try {base.prepare(directory);} finally {fs.readdirSync=original;}
            }};
        ''')
        config = self.root/'model.json'
        save(config, dict(model='deepseek-v4.1-flash-local', base_url='https://ai.apsatcom.com'))
        result = subprocess.run(['node', str(SOURCE/'pi_probe.mjs'), '--runtime', str(self.root/'missing-runtime'),
            '--model-config', str(config), '--output', str(self.directory), '--contract', str(contract)],
            env=dict(os.environ, PYTHONPATH='', ZHIYONGLI_REBUILD_PYTHON=sys.executable),
            capture_output=True, text=True, timeout=30)
        self.assertNotEqual(result.returncode, 0)
        state = json.loads((self.directory/'run-state.json').read_text())
        self.assertEqual(state['state'], 'needs_review')
        self.assertTrue(state['tool_execution_failure'])
        self.assertEqual(state['requests'], 0)
        self.assertIn('ModuleNotFoundError', json.loads((self.directory/'failure.json').read_text())['message'])

    def test_dependency_error_in_a_running_tool_is_a_program_failure(self):
        self.node('''
            contract.prepare(directory);
            const fs=require('node:fs'),path=require('node:path');
            const folder=path.join(directory,'implementation/tools/zhiyongli/plan');
            fs.renameSync(folder,folder+'-missing-fixture');
            require('node:assert/strict').throws(()=>contract.dispatch('task_overview',{},directory),
                /TOOL_EXECUTION_FAILURE:CONTRACT:task_overview:ModuleNotFoundError/);
        ''')

    def test_real_runner_stops_after_one_initialization_failure(self):
        config = self.root/'model.json'
        save(config, dict(model='deepseek-v4.1-flash-local', base_url='https://ai.apsatcom.com'))
        runner = ProductionRunner(self.root, runtime=self.root/'missing-runtime', model_config=config,
            model_slot=self.root/'model-slot.lock', request_limit=100)
        with patch.dict(os.environ, ZHIYONGLI_REBUILD_PYTHON=sys.executable):
            with self.assertRaisesRegex(Incomplete, '工具执行故障'):
                runner.evaluate(self.directory, provisional=True)
        state = json.loads((self.directory/'production-state.json').read_text())
        self.assertEqual(len(state['attempts']), 1)
        self.assertEqual(state['state'], 'needs_attention')
        native = json.loads((self.directory/'run-state.json').read_text())
        self.assertEqual(native['requests'], 0)
        self.assertTrue(native['tool_execution_failure'])


if __name__ == '__main__':
    unittest.main()
