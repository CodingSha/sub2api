"""方案真实合成原文、跨版本恢复和计分篡改的合同验证。"""
import base64
import copy
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from .contract import validate,identity,digest,number
from .calculator import calculate
from .runtime import bind,frozen
from ..rebuild.inventory import save

EXAMPLE=Path(__file__).parent/'examples/independent-four/plan.json'


def variant(count):
    plan=json.loads(EXAMPLE.read_text());base=copy.deepcopy(plan)
    plan.update(id=f'variable-{count}-fixture',name=f'{count}维合成验收方案')
    for key in ('dimensions','items','facets'):plan[key]=[]
    for i in range(count):
        code=f'D{i+1}';item=f'item{i+1}';facet=f'facet{i+1}'
        plan['dimensions'].append(dict(base['dimensions'][0],code=code,name=f'评价维度{i+1}',weight=f'1/{count}'))
        plan['items'].append(dict(base['items'][0],code=item,dimension=code,weight='1'))
        plan['facets'].append(dict(base['facets'][0],code=facet,item=item))
    return plan


def registry(root,plan):
    folder=root/'registry';folder.mkdir(exist_ok=True);save(folder/(digest(identity(plan))+'.json'),plan)
    return folder


def source_case(root,plan,*,empty=False):
    from ..rebuild.stream_source import build_index
    from ..rebuild.timeline import build
    from ..rebuild.evidence import freeze_period,INTERACTION_POLICY
    from ..rebuild.task_index import build as tasks
    from ..rebuild.worktime import contract
    original=root/'original';original.mkdir()
    question='请检查配置差异，只输出核对清单，不修改文件。'
    answer='差异清单已整理；没有修改文件，尚未取得用户验收。'
    fields=['1','12','session','1','scope','12','synthetic@example.invalid','1','fixture','1','fixture','openai','/responses','POST','fixture-model','200',base64.b64encode(question.encode()).decode(),base64.b64encode(answer.encode()).decode(),'f','f','1','127.0.0.1','fixture','2026-11-30 09:00:00+08']
    (original/'fixture.tsv').write_text('\t'.join(fields)+'\n')
    build_index(original,root/'source.sqlite',root/'index-result.json');build(root/'source.sqlite',root/'timeline.sqlite',root/'index-result.json')
    directory=root/'case';scope=contract('2026-11-30','2026-12-07')
    freeze_period(root/'timeline.sqlite',root/'source.sqlite',directory,'12','2026-11-30T00:00:00+08:00','2026-12-07T00:00:00+08:00',[1,179,230] if empty else [179,230],interaction_policy=INTERACTION_POLICY,worktime_scope=scope)
    tasks(directory);bind(directory,identity(plan));return directory


def populate(directory,plan):
    from ..rebuild.evidence import Evidence
    from ..rebuild.plan_agent import dispatch
    ev=Evidence(directory)
    try:
        cursor=0
        while cursor is not None:cursor=dispatch(directory,'plan_rules',dict(cursor=cursor))['next_cursor']
        ids=list(ev.aliases);raw=ev.dispatch('read',dict(event_id=ids[0],start=0,max_chars=1000),'fixture-read.json')
        ref=dict(event_id=ids[0],span_id=raw['spans'][0]['span_id'])
        dispatch(directory,'task',dict(input_attributions=[dict(event_id=ids[0],kind='person_instruction',reason='合成用户请求',refs=[ref])],task=dict(id='t1',title='合成验收配置核对',goal='核对配置并限制为只读',goal_state='observed',goal_refs=[ref],process=[dict(id='p1',subject='person_instruction',evidence_stage='current_instruction',text='要求只检查配置差异',refs=[ref])],outcome='没有可证明外部变更或本人验收',outcome_refs=[],limitations=['合成测试不代表员工评分'])))
    finally:ev.close()
    for item in plan['items']:
        rows=[dict(task_id='t1',facet_code=f['code'],state='scored',level=2,reason='合成请求明确任务和范围，符合基本有效锚点',fact_ids=['t1:p1'],context_fact_ids=[],evidence_state='sufficient',evidence_note='引用合成请求原文，仅验收合同',limitations=[]) for f in plan['facets'] if f['item']==item['code']]
        dispatch(directory,'plan_item',dict(item_code=item['code'],observations=rows))
    dispatch(directory,'plan_finish',dict(summary='合成验收报告，检查范围明确，不属于真实员工评分。',limitations=['合成测试']))


def synthetic_receipts(directory):
    # 仅测试封装合同；实际Pi调用另有独立回执，不能把本函数当作模型实测。
    save(directory/'implementation-manifest.json',dict(files={'synthetic-test':'not-real-pi'}))
    save(directory/'run-state.json',dict(state='completed',runtime='pi',runtime_version='1.6.1',model='deepseek-v4.1-flash-local',requests=1,request_limit=100))
    save(directory/'request-1.json',dict(payload=dict(model='deepseek-v4.1-flash-local',reasoning_effort='high')))
    save(directory/'response-1.json',dict(stopReason='stop'));save(directory/'http-1.json',dict(status=200))


class PlanTests(unittest.TestCase):
    def test_dynamic_dimensions_and_coverage(self):
        for count in (1,3,5,9):
            p=variant(count);validate(p,ready=True)
            rows=[dict(task_id='t',facet_code=f['code'],state='scored',level=2) for f in p['facets']]
            result=calculate(p,rows,is_month=True)['calculation']
            self.assertEqual(result['score'],'70.0');self.assertEqual(len(result['dimensions']),count)
            rows[-1].update(state='unobservable',level=None)
            self.assertIsNone(calculate(p,rows)['calculation']['score'])
    def test_bad_numeric_and_duplicate_are_rejected(self):
        with self.assertRaises(ValueError):number('1/0')
        p=variant(3);row=dict(task_id='t',facet_code='facet1',state='scored',level=2)
        with self.assertRaises(ValueError):calculate(p,[row,row])
    def test_checkpoint_cannot_change_registered_plan(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary);p=variant(5);folder=registry(root,p)
            with patch.dict(os.environ,{'ZHIYONGLI_PLAN_REGISTRY':str(folder)}):
                directory=root/'case';bind(directory,identity(p));changed=copy.deepcopy(p);changed['name']='偷偷修改同版本';registry(root,changed)
                with self.assertRaises(ValueError):bind(directory,identity(p))
                self.assertEqual(frozen(directory),p)
    def test_full_source_to_formal_bundle(self):
        from ..rebuild.formal import build
        from ..rebuild.backend_bundle import convert
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary);p=variant(5);folder=registry(root,p)
            with patch.dict(os.environ,{'ZHIYONGLI_PLAN_REGISTRY':str(folder)}):
                directory=source_case(root,p);save(directory/'implementation-manifest.json',dict(files={'synthetic-test':'not-real-pi'}));populate(directory,p);synthetic_receipts(directory)
                report=build(directory);bundle=convert(report,user_email='synthetic@example.invalid')
                self.assertEqual(bundle['score'],'70.0');self.assertEqual(len(bundle['dimensions']),5)
                if os.environ.get('ZHIYONGLI_EXPORT_PLAN_FIXTURE'):
                    target=Path(os.environ['ZHIYONGLI_EXPORT_PLAN_FIXTURE']);save(target/'plan-process.json',bundle);save(target/'plan.json',p)

    def test_empty_source_never_calls_pi(self):
        from ..rebuild.production_runner import ProductionRunner
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary);p=variant(5);folder=registry(root,p)
            with patch.dict(os.environ,{'ZHIYONGLI_PLAN_REGISTRY':str(folder)}):
                directory=source_case(root,p,empty=True)
                runner=ProductionRunner(root,runtime=root,model_config=root/'unused',model_slot=root/'slot',request_limit=24)
                with patch.object(runner,'_launch',side_effect=AssertionError('零来源不能调用Pi')):
                    report=runner.evaluate(directory,rules_version=identity(p))
                    self.assertEqual(report['execution_proof']['requests'],0)
                    self.assertIsNone(report['calculation']['score'])
                    self.assertEqual(runner.evaluate(directory,rules_version=identity(p)),report)
    def test_recovery_preserves_frozen_plan_and_cumulative_budget(self):
        from ..rebuild.production_runner import recover
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary);p=variant(3);folder=registry(root,p)
            with patch.dict(os.environ,{'ZHIYONGLI_PLAN_REGISTRY':str(folder)}):
                directory=source_case(root,p);synthetic_receipts(directory)
                target=root/'resume';note=recover(directory,target,1)
                self.assertEqual(note['cumulative_requests'],1)
                self.assertEqual(frozen(target),p)
                other=variant(5);registry(root,other)
                with self.assertRaises(ValueError):bind(target,identity(other))

    def test_declared_aggregation_and_coverage_use_exact_numbers(self):
        p=variant(3);rows=[dict(task_id='t',facet_code=f['code'],state='scored',level=2) for f in p['facets']]
        rows.append(dict(task_id='t2',facet_code='facet1',state='scored',level=3))
        self.assertEqual(calculate(p,rows)['calculation']['exact'],'220/3')
        p['scoring']['task_aggregation']='minimum'
        self.assertEqual(calculate(p,rows)['calculation']['score'],'70.0')
        p['scoring']['critical_levels']=[1];rows[-1]['level']=1
        self.assertEqual(calculate(p,rows)['calculation']['score'],'60.0')
        p['dimensions'][0]['weight']='1/2';p['dimensions'][1]['weight']='1/3';p['dimensions'][2]['weight']='1/6'
        p['scoring'].update(missing_dimensions='covered_weight',minimum_coverage='1/2')
        self.assertEqual(calculate(p,rows[:1])['calculation']['exact'],'70')
