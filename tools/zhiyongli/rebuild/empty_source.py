"""成功冻结且真正零来源的周期由程序说明；不启动模型、不补分。"""
import json
from pathlib import Path
import shutil
import tempfile

from .evidence import Evidence
from .inventory import save, file_fingerprint
from .timeline import digest

NOTE = 'empty-source.json'
RUNTIME = 'source_empty'


def prepare(directory, *, provisional=False):
    from .quality_agent import save_item, finish
    from .task_agent import state
    from .quality_rule import ITEM_CODES
    from .formal import VERSION as FORMAL_VERSION
    directory=Path(directory)
    from ..plan.runtime import active as plan_active, frozen, REPORT_VERSION
    is_plan=plan_active(directory)
    if is_plan:
        from .plan_agent import save_item,finish
        ITEM_CODES=[i["code"] for i in frozen(directory)["items"]]
    if (directory/NOTE).exists():return verify(directory,provisional=provisional)
    if any((directory/name).exists() for name in ['run-state.json','submitted.json','production-state.json']):return None
    if json.loads((directory/'task-index.json').read_text()).get('source_records')!=0:return None
    evidence=Evidence(directory)
    try:
        index=json.loads((directory/'task-index.json').read_text())
        if evidence.allowed or index['source_records']!=0:return None
        if not provisional and not evidence.manifest.get('source_complete',True):
            raise ValueError('来源尚未封口，不能生成正式空来源报告')
    finally:evidence.close()
    # 子目录原子呈现；中途退出不会留下导致下次误进模型的半个候选。
    target=directory/'source-empty'
    if not target.exists():
        with tempfile.TemporaryDirectory(prefix='.source-empty-',dir=directory) as temporary:
            staged=Path(temporary)
            for name in ['manifest.json','task-index.json', 'review-plan.json' if is_plan else 'quality-rule.json']:
                shutil.copyfile(directory/name,staged/name)
            shutil.copyfile(directory/'task-index.sqlite',staged/'task-index.sqlite')
            implementation={name:file_fingerprint(Path(__file__).with_name(name))['sha256']
                            for name in ['empty_source.py','quality_agent.py','quality_rule.py','task_quality_scores.py']}
            save(staged/'implementation-manifest.json',dict(files=implementation))
            evidence=Evidence(staged)
            try:
                for code in ITEM_CODES:
                    save_item(staged,evidence,state(staged,evidence),dict(item_code=code,observations=[]) if is_plan else dict(item_code=code,observations=[],capability_cases=[]))
                finish(staged,evidence,state(staged,evidence),dict(summary='本次已采集并冻结的时间范围内没有可评来源记录，未调用评审模型，不生成总分或评级。',limitations=[]))
            finally:evidence.close()
            report=json.loads((staged/'report.json').read_text())
            if not provisional:
                report.update(version=REPORT_VERSION if is_plan else FORMAL_VERSION,status='validated',model_settings=dict(reasoning_effort='high'),
                              execution_proof=dict(ledger_sha256=digest(implementation),runtime=RUNTIME,runtime_version='1',requests=0))
                report['period']=dict(report['period'],scope_kind='production_period')
                report.pop('sha256');report['sha256']=digest(report)
                save(staged/'formal-report.json',report)
            save(staged/NOTE,dict(version=1,kind=RUNTIME,requests=0,provisional=provisional,
                files={name:file_fingerprint(staged/name)['sha256'] for name in
                       ['manifest.json','task-index.json','submitted.json','report.json','implementation-manifest.json']+(['review-plan.json'] if is_plan else [])+
                       ([] if provisional else ['formal-report.json'])}))
            staged.rename(target)
    save(directory/NOTE,json.loads((target/NOTE).read_text()))
    return verify(directory,provisional=provisional)


def verify(directory, *, provisional=None):
    directory=Path(directory);target=directory/'source-empty'
    note=json.loads((directory/NOTE).read_text())
    if note['kind']!=RUNTIME or note['requests']!=0 or (provisional is not None and note['provisional']!=provisional):
        raise ValueError('空来源完成证明与执行种类不符')
    if any((directory/name).exists() for name in ['run-state.json','submitted.json']):
        raise ValueError('空来源不能隐藏既有模型执行')
    for name,signature in note['files'].items():
        if file_fingerprint(target/name)['sha256']!=signature:raise ValueError('空来源完成证明已改变')
    for name in ['manifest.json','task-index.json']+(['review-plan.json'] if (directory/'review-plan.json').exists() else []):
        if file_fingerprint(directory/name)['sha256']!=note['files'][name]:raise ValueError('空来源检查点已改变')
    evidence=Evidence(directory)
    try:
        if evidence.allowed or json.loads((directory/'task-index.json').read_text())['source_records']!=0:
            raise ValueError('空来源完成证明与实际范围不符')
        report=json.loads((target/('report.json' if note['provisional'] else 'formal-report.json')).read_text())
        if report['sha256']!=digest({k:v for k,v in report.items() if k!='sha256'}):raise ValueError('空来源报告已改变')
        if report['tasks'] or report['citations'] or report['calculation']['score'] is not None or report['calculation']['rating'] is not None:
            raise ValueError('空来源不能生成表现判断或分数')
        save(directory/'production-state.json',dict(version=1,state='completed',attempts=[],provisional=note['provisional'],
            execution_directory=str(target),report_sha256=report['sha256'],execution_kind=RUNTIME))
        return report
    finally:evidence.close()
