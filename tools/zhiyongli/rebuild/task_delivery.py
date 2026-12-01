"""单槽执行Pi全量任务索引评审；同一版本已完成条目不重跑，不写生产。"""
import argparse
import json
from pathlib import Path
import shutil
import time
import os

from .delivery import Delivery
from .evidence import Evidence,freeze_period,INTERACTION_POLICY
from .execution import audit
from .inventory import save
from .replay_scheduler import local_lock,continued_directory,ExecutionSlotBusy
from .report import assemble
from .rules import ASPECT_CANDIDATE,rubric
from .scores import monthly_assessment,weekly
from .task_index import build as build_index
from .timeline import digest

VERSION='zhiyongli-task-delivery-20261129.1'


class TaskDelivery(Delivery):
    def __init__(self,*args,cache_roots=(),**kwargs):
        super().__init__(*args,**kwargs)
        self.cache_roots=[Path(path).resolve() for path in cache_roots]
        if any(not path.is_dir() for path in self.cache_roots):raise ValueError('既有任务缓存目录不存在')

    def cached_parents(self,user_id):
        parents={}
        for root in [self.root,*self.cache_roots]:
            for known in root.glob('*/*/*/delivery-state.json'):
                previous=json.loads(known.read_text())
                if previous.get('status')!='report_ready' or previous['entry']['user_id']!=user_id:continue
                parent=Path(previous['execution_directory']).resolve()
                candidate=json.loads((parent/'submitted.json').read_text())
                parents[str(parent)]=dict(directory=str(parent),candidate_sha256=digest(candidate))
        return list(parents.values())

    def index(self):
        value=super().index()
        value.update(version=VERSION,limitation='本地全量任务索引评审；实际取证范围保留，未发布或替换生产成绩。')
        save(self.root/'delivery-index.json',value);return value

    def preview(self,directory):
        self.runner._run_command([os.environ.get('ZHIYONGLI_NODE') or shutil.which('node') or 'node',str(self.runner.repository/'tools/zhiyongli/rebuild/preview.mjs'),
            '--report',str(directory/'report.json'),'--output',str(directory/'report.html')])

    def incomplete(self,directory,execution):
        staged=execution/'task-agent-staged.json'
        analysis=json.loads(staged.read_text())['analysis'] if staged.exists() else dict(input_attributions=[],tasks=[])
        labels={'budget_exhausted':'累计请求额度已用完','context_budget_exhausted':'上下文已达到本轮边界',
            'needs_review':'保存内容未通过校验','output_limit':'模型输出达到上限','provider_failure':'模型服务返回失败'}
        native=json.loads((execution/'run-state.json').read_text())
        reason='任务评审未完成：'+labels.get(native['state'],'本轮尚未完成最终提交')
        definition=rubric(ASPECT_CANDIDATE)
        items=[dict(item_code=item['item_code'],state='data_pending',score=None,necessary_gap=False,blocking=True,
            summary=reason,band_reason='技术未完成不作为本人表现。',adjacent_band_reason=None,
            assessments=[],linked_items=[],limitations=[]) for item in definition['items']]
        evidence=Evidence(execution)
        try:
            period=evidence.manifest['period'];options=dict(source_complete=True,critical_pending=True)
            is_month=period['start'][8:10]=='01' and period['end'][8:10]=='01'
            calc=monthly_assessment(items,period['start'][:10],period['end'][:10],**options) if is_month else weekly(items,**options)
            index=json.loads((execution/'task-index.json').read_text())
            coverage=dict(frozen_records=len(evidence.allowed),fact_records=0,unprocessed_records=len(evidence.allowed),
                source_complete=True,all_facts_ready=False,task_package=dict(**index,analyzed_tasks=len(analysis['tasks']),
                    evidence_records=0,all_records_indexed=True,all_records_deeply_read=False))
            value=dict(tasks=analysis['tasks'],input_attributions=analysis['input_attributions'],rubric=definition,
                fact_constraints={},fact_reviews=[],facts=[dict(limitations=[])],coverage=coverage)
            candidate=dict(period=period,items=items,summary=reason,calculation=calc,limitations=[reason],
                semantic_validation='not_independently_verified',case_id=evidence.manifest['case_id'])
            report=assemble(execution,candidate,value)
            report['execution']=dict(phase='task_analysis',state=native['state'],reason=reason,facts_complete=False)
            report.pop('sha256');report['sha256']=digest(report);save(directory/'report.json',report)
            self.preview(directory);return reason
        finally:evidence.close()

    def run_entry(self,entry,**unused):
        """本地验收与正式Worker共用生产执行器；不再依赖人工repair。"""
        from .production_runner import ProductionRunner
        directory=self.root/entry['kind']/('user'+entry['user_id'])/entry['key']
        directory.mkdir(parents=True,exist_ok=True,mode=0o700)
        status=directory/'delivery-state.json'
        prior=json.loads(status.read_text()) if status.exists() else None
        if prior and prior['status']=='report_ready':return prior
        began=time.monotonic();result=dict(version=VERSION,entry=entry,status='running',phase='selection',started_at=time.time())
        save(status,result)
        try:
            if not (directory/'manifest.json').exists():
                freeze_period(self.timeline,self.source,directory/'population',entry['user_id'],
                    entry['start']+'T00:00:00+08:00',entry['end']+'T00:00:00+08:00',[179,230],interaction_policy=INTERACTION_POLICY)
                shutil.copyfile(directory/'population/manifest.json',directory/'manifest.json')
            result['index']=build_index(directory)
            if not (directory/'prior-task-memory.json').exists():save(directory/'prior-task-memory.json',self.cached_parents(entry['user_id']))
            runner=ProductionRunner(self.root,runtime=self.runner.runtime,model_config=self.runner.model_config,
                model_slot=self.runner.model_slot_lock,repository=self.runner.repository)
            report=runner.evaluate(directory)
            native=json.loads((directory/'production-state.json').read_text())
            execution=Path(native['execution_directory']);ledger=audit(execution)
            save(directory/'report.json',report);self.preview(directory)
            result.update(status='report_ready',phase='completed',report=str(directory/'report.json'),page=str(directory/'report.html'),
                calculation=report['calculation'],execution_directory=str(execution),requests=ledger['cumulative_requests'])
        except (RuntimeError,ValueError,OSError) as error:
            result.update(status='needs_attention',phase='facts',reason=str(error)[-1200:])
        result['elapsed_seconds']=round(time.monotonic()-began,3);save(status,result);self.index();return result

    def run_legacy_entry(self,entry,**unused):
        directory=self.root/entry['kind']/('user'+entry['user_id'])/entry['key'];status=directory/'delivery-state.json'
        if status.exists():
            previous=json.loads(status.read_text())
            if previous['status']!='running':return previous
            native=continued_directory(directory)/'run-state.json'
            if native.exists() and json.loads(native.read_text())['state'] in {'preparing','requesting'}:
                raise ExecutionSlotBusy('现有任务尚无终态，不能重复执行')
        began=time.monotonic();directory.mkdir(parents=True,exist_ok=True,mode=0o700)
        result=dict(version=VERSION,entry=entry,status='running',phase='selection',started_at=time.time(),phases=[])
        save(status,result)
        execution=continued_directory(directory)
        try:
            if not (directory/'manifest.json').exists():
                freeze_period(self.timeline,self.source,directory/'population',entry['user_id'],
                    entry['start']+'T00:00:00+08:00',entry['end']+'T00:00:00+08:00',[179,230],interaction_policy=INTERACTION_POLICY)
                shutil.copyfile(directory/'population/manifest.json',directory/'manifest.json')
            result['index']=build_index(directory);save(status,result)
            if not (execution/'run-state.json').exists():
                save(directory/'prior-task-memory.json',self.cached_parents(entry['user_id']))
                result['phase']='facts';save(status,result)
                try:self.runner._probe(execution,'task_agent_contract.cjs')
                except ExecutionSlotBusy:raise
                except RuntimeError:
                    # 已知上下文边界最多一次，沿用累计预算；其余失败保留原终态。
                    from .resume import prepare
                    native=json.loads((execution/'run-state.json').read_text())
                    if native['state']!='context_budget_exhausted' or execution!=directory:raise
                    resumed=directory.with_name(directory.name+'-resume1')
                    prepare(directory,resumed,'任务分析在发送前到达上下文边界；只续一次，沿用原预算和已存任务。')
                    execution=resumed;self.runner._probe(execution,'task_agent_contract.cjs')
            ledger=audit(execution)
            if not ledger['ready_for_semantic_review']:raise RuntimeError('任务分析尚未完整结束')
            if execution!=directory:shutil.copyfile(execution/'report.json',directory/'report.json')
            report=json.loads((directory/'report.json').read_text());self.preview(directory)
            result.update(status='report_ready',phase='completed',report=str(directory/'report.json'),
                page=str(directory/'report.html'),calculation=report['calculation'],
                execution_directory=str(execution),requests=ledger['cumulative_requests'])
        except (RuntimeError,ValueError,OSError) as error:
            result.update(status='needs_attention',phase='facts',reason=str(error)[-1200:])
            if (execution/'run-state.json').exists():
                try:
                    result['failure_summary']=self.incomplete(directory,execution)
                    result['partial_report']=str(directory/'report.html')
                except (ValueError,OSError,KeyError) as report_error:result['partial_report_error']=str(report_error)
        result['elapsed_seconds']=round(time.monotonic()-began,3)
        save(status,result);self.index();return result

    def run_all(self,kinds=('week','month')):
        with local_lock(self.root/'control/delivery.lock'):
            for kind in kinds:
                for entry in self.entries(kind):
                    result=self.run_entry(entry)
                    print(json.dumps(dict(entry=entry,status=result['status'],calculation=result.get('calculation',{}).get('status'),
                        seconds=result.get('elapsed_seconds')),ensure_ascii=False),flush=True)
        return self.index()

    def repair_known(self):
        """固定批次后仅修复已定位的回执错误或机器消息归属，不重评其他结论。"""
        from .resume import prepare
        from .task_attribution_revision import prepare as revise_attribution
        with local_lock(self.root/'control/delivery.lock'):
            for status in sorted(self.root.glob('*/*/*/delivery-state.json')):
                result=json.loads(status.read_text());directory=status.parent
                parent=Path(result.get('execution_directory',continued_directory(directory)))
                if result['status']=='needs_attention':
                    # 这里只识别本轮已定位的误放诊断文件，不把所有工具错误当成重跑理由。
                    malformed=any(set(json.loads(path.read_text()))=={'reason','contexts'}
                                  for path in (parent/'reads').glob('*discard-*.json'))
                    if not malformed:continue
                    target=directory.with_name(directory.name+'-resume1');kind='task_context_receipt_v1'
                    if not target.exists():
                        prepare(parent,target,'导航诊断误写到原文回执导致读取失败；沿用已存任务和原累计预算，仅恢复一次。',contract_repair=True)
                elif result['status']=='report_ready':
                    if (parent/'task-attribution-revision.json').exists():continue
                    target=directory.with_name(directory.name+'-attribution1');kind='agent_envelope_origin_v1'
                    if not target.exists():
                        try:revise_attribution(parent,target)
                        except ValueError as error:
                            if str(error)=='没有需要修订的明确Agent消息，不另开评审':continue
                            raise
                else:continue
                if (target/'run-state.json').exists():
                    # 终态只读恢复报告；活跃或失败尝试都不重复发请求。
                    ledger=audit(target)
                    if not ledger['ready_for_semantic_review']:continue
                else:
                    save(directory/('delivery-state-before-'+kind+'.json'),result)
                    began=time.monotonic()
                    try:self.runner._probe(target,'task_agent_contract.cjs')
                    except RuntimeError as error:
                        result.update(status='needs_attention',reason=str(error)[-1200:],execution_directory=str(target))
                        result['failure_summary']=self.incomplete(directory,target)
                        result['partial_report']=str(directory/'report.html')
                    result['recovery']=dict(kind=kind,parent=str(parent),directory=str(target),
                        elapsed_seconds=round(time.monotonic()-began,3),maximum_attempts=1)
                    result['elapsed_seconds']=result.get('elapsed_seconds',0)+result['recovery']['elapsed_seconds']
                    save(status,result);ledger=audit(target)
                if ledger['ready_for_semantic_review']:
                    for name in ('report.json','report.html'):
                        source=directory/name;original=directory/('before-'+kind+'-'+name)
                        if source.exists() and not original.exists():shutil.copyfile(source,original)
                    shutil.copyfile(target/'report.json',directory/'report.json');self.preview(directory)
                    report=json.loads((directory/'report.json').read_text())
                    result.update(status='report_ready',phase='completed',execution_directory=str(target),
                        requests=ledger['cumulative_requests'],calculation=report['calculation'],
                        report=str(directory/'report.json'),page=str(directory/'report.html'))
                    for key in ('reason','failure_summary','partial_report','partial_report_error'):result.pop(key,None)
                    save(status,result)
                print(json.dumps(dict(entry=result['entry'],repair=kind,status=result['status']),ensure_ascii=False),flush=True)
        return self.index()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for key in ('root','timeline','source','queue'):parser.add_argument('--'+key,type=Path,required=True)
    parser.add_argument('--month');parser.add_argument('--repair-known',action='store_true')
    parser.add_argument('--kind',choices=['week','month','all'],default='all',help='只执行周评或月评；all用于固定周/月回放')
    parser.add_argument('--cache-root',type=Path,action='append',default=[],help='复用该目录中已完成的同用户任务事实，分数不复用')
    args=parser.parse_args()
    job=TaskDelivery(args.root,timeline=args.timeline,source=args.source,queue=args.queue,month=args.month,cache_roots=args.cache_root)
    result=job.repair_known() if args.repair_known else job.run_all(('week','month') if args.kind=='all' else (args.kind,))
    print(json.dumps({key:result[key] for key in ('report_ready','needs_attention','running')}))


if __name__=='__main__':main()
