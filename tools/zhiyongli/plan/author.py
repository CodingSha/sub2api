"""方案工作区盘点；只读取来源，不执行来源中的程序或指令。"""
import hashlib
import json
from pathlib import Path


def source(path,root,section):
    return dict(path=str(path.relative_to(root)),sha256=hashlib.sha256(path.read_bytes()).hexdigest(),section=section)


def audit_workspace(root):
    root=Path(root).resolve();findings=[];sources=[];dimensions={};questions=[]
    candidates=[root/'plan.json',root/'rules/questionnaire_v0.9.json',root/'rules/questionnaire.json']
    selected=next((p for p in candidates if p.is_file()),None)
    if selected:
        value=json.loads(selected.read_text());sources.append(source(selected,root,'dimensions/questions'))
        dimensions=value.get('dimensions',{});questions=value.get('questions',[])
    else:
        findings.append(dict(code='structured_rules_missing',severity='missing',source=None,
                            evidence='未发现已登记的结构化规则入口',required='AI阅读设计材料后生成plan.json，不凭文件名猜测评价设计'))
    aggregation=root/'Skills/aihub-questionnaire-reporter/references/aggregation_v0.9.json'
    if aggregation.exists():
        value=json.loads(aggregation.read_text());sources.append(source(aggregation,root,'weights/j_subweights/missing_dimension_policy'))
        findings.extend([
            dict(code='special_aggregation',severity='author_decision',source=sources[-1],
                 evidence='原方案包含主判题准入、J子题固定分母及J4封顶',required='明确选择保留专用算法或批准转换；通用加权不能冒充原算法'),
            dict(code='missing_policy_conflict',severity='author_decision',source=sources[-1],
                 evidence='J未覆盖子题按0计入，同时列出unknown_zero_fill禁令，并提示J3低覆盖不应拉低J',
                 required='作者区分J局部缺证政策与全维缺证政策，并提供核算样例')])
    for key,note in [('source_scope','取数、工作日历、23点窗口与周/月交付统一使用平台配置'),
                     ('fixed_runtime','方案运行使用Pi1.6.1及固定deepseek-v4.1-flash-local/high'),
                     ('period_formula','写清周/月是按本期证据汇总；其他算法须声明适配及预期结果'),
                     ('examples','提供有据表现、缺证、不适用和完整周期算分样例')]:
        findings.append(dict(code=key,severity='integration_requirement',source=None,evidence=note,required='映射至接入规范，涉及作者评分思想的变化列入待确认'))
    return dict(workspace=str(root),sources=sources,dimension_count=len(dimensions),question_count=len(questions),
                findings=findings,ready=False,semantic_review='AI须继续阅读实际规则、脚本及复核说明；盘点结果不代替语义审查')


def verify_examples(directory):
    from .contract import load
    from .calculator import calculate
    directory=Path(directory);plan=load(directory)
    for entry in plan['provenance']:
        path=directory/entry['path']
        if not path.is_file() or path.is_symlink() or directory.resolve() not in path.resolve().parents or hashlib.sha256(path.read_bytes()).hexdigest()!=entry['sha256']:
            raise ValueError('方案来源文件缺失或摘要不符：'+entry['path'])
    cases=json.loads((directory/'examples.json').read_text())
    if not isinstance(cases,list) or not cases:raise ValueError('缺少可重放样例')
    result=[]
    for case in cases:
        actual=calculate(plan,case['judgments'],source_complete=case['source_complete'],is_month=case['is_month'])['calculation']
        expected=case['expected']
        if not expected or any(actual.get(key)!=value for key,value in expected.items()):
            raise ValueError('样例预期与程序计算不符：'+case['name'])
        result.append(dict(name=case['name'],passed=True,score=actual['score'],rating=actual['rating']))
    return result
