"""有限本地交付回放：固定选材、取证、复查、周/月评分和阅读页；不发布生产成绩。"""
import argparse
from datetime import date,timedelta
import json
from pathlib import Path
import shutil
import time

from .evidence import freeze_period,INTERACTION_POLICY
from .execution import audit
from .inventory import save
from .period import prepare as prepare_period
from .replay_scheduler import ReplayScheduler,stage_status,local_lock,continued_directory
from .report import build as build_report,build_incomplete
from .review import packet as prepare_review
from .rules import ASPECT_CANDIDATE
from .sampling import prepare as prepare_sample
from .resume import prepare as prepare_resume


VERSION='zhiyongli-local-delivery-20261129.2'


class Delivery:
    def __init__(self,root,*,timeline,source,queue,month=None,runtime=None,model_config=None):
        self.root=Path(root).resolve();self.root.mkdir(parents=True,exist_ok=True,mode=0o700)
        self.timeline=Path(timeline);self.source=Path(source)
        self.queue=json.loads(Path(queue).read_text())['queue']
        month=month or max(row['week_start'] for row in self.queue)[:7]
        if len(month)!=7:raise ValueError('月份须为YYYY-MM')
        self.month_start=date.fromisoformat(month+'-01')
        options={}
        if runtime is not None:options['runtime']=runtime
        if model_config is not None:options['model_config']=model_config
        self.runner=ReplayScheduler(self.root/'execution',timeline=timeline,source=source,queue=queue,rule_id=ASPECT_CANDIDATE,**options)
        self.runner.model_slot_lock=Path(queue).resolve().parent.parent/'control/model-slot.lock'

    def entries(self,kind):
        if kind=='month':
            start=self.month_start;end=date(start.year+(start.month==12),start.month%12+1,1)
            return [dict(user_id=user,key=f'{start.year:04}{start.month:02}',start=start.isoformat(),end=end.isoformat(),kind='month')
                    for user in sorted({str(row['user_id']) for row in self.queue},key=int)]
        return [dict(user_id=str(row['user_id']),key=row['week_start'].replace('-',''),start=row['week_start'],
                     end=(date.fromisoformat(row['week_start'])+timedelta(days=7)).isoformat(),kind='week')
                for row in sorted(self.queue,key=lambda row:(int(row['user_id']),row['week_start']))]

    def run_entry(self,entry,*,sampling_revision=False,prepare_only=False):
        directory=self.root/entry['kind']/('user'+entry['user_id'])/entry['key']
        status=directory/'delivery-state.json'
        previous=json.loads(status.read_text()) if status.exists() else None
        continuing=bool(previous and previous['status']=='facts_ready' and not sampling_revision)
        if continuing and prepare_only:return previous
        if previous and not sampling_revision and not continuing:
            if previous['status']!='running' or previous['phase']!='selection' or list(directory.glob('*/run-state.json')):
                return previous
        work=directory/'sampling-revision-v2' if continuing and previous.get('sampling_revision_reason') else directory
        if sampling_revision:
            if not previous or previous.get('sampling',{}).get('version')!='zhiyongli-representative-process-sampling-20261129.1':
                raise ValueError('仅允许对旧版控制消息挤占问题作一次选材修订')
            work=directory/'sampling-revision-v2'
            work.mkdir(mode=0o700,exist_ok=False)
            save(directory/'delivery-state-before-sampling-revision.json',previous)
            for name in ['report.json','report.html']:
                if (directory/name).exists():shutil.copyfile(directory/name,directory/('before-sampling-revision-'+name))
        directory.mkdir(parents=True,exist_ok=True,mode=0o700)
        result=dict(previous,status='running',phase='assessment') if continuing else dict(
            version=VERSION,entry=entry,status='running',phase='selection',started_at=time.time(),phases=[])
        prior_elapsed=previous.get('elapsed_seconds',0) if continuing else 0
        if sampling_revision:result['sampling_revision_reason']='修正已识别控制消息挤占代表性片段的选材缺陷；原执行与报告保留，不以分数高低决定重评。'
        save(status,result);began=time.monotonic()
        try:
            population=work/'population';facts=work/'facts';review=work/'fact-review';period=work/'period'
            def execute(path,contract,phase):
                result['phase']=phase;save(status,result)
                path=self.runner._probe_with_resume(path,contract)
                ledger=audit(path)
                result['phases'].append(dict(phase=phase,directory=str(path),requests=ledger['cumulative_requests'],
                    unknown_requests=ledger['unknown_requests'],elapsed_seconds=ledger['elapsed_seconds']))
                save(status,result);return path
            if continuing:
                phases={row['phase']:Path(row['directory']) for row in result['phases']}
                facts,review=phases['facts'],phases['fact_review']
            else:
                if not (population/'manifest.json').exists():
                    freeze_period(self.timeline,self.source,population,entry['user_id'],entry['start']+'T00:00:00+08:00',
                                  entry['end']+'T00:00:00+08:00',[179,230],interaction_policy=INTERACTION_POLICY)
                manifest=prepare_sample(population,facts,monthly=entry['kind']=='month')
                sampling=manifest['sampling'];result['sampling']=sampling
                period.mkdir(mode=0o700);shutil.copyfile(facts/'manifest.json',period/'manifest.json')
                save(facts/'execution-budget.json',dict(case_id=manifest['case_id'],phase='process_evidence',
                    max_requests=min(80,12+2*sampling['selected_candidate_inputs']+4*len(sampling['windows'])),
                    reason='固定抽样方案的逐输入保存、任务过程与结果预算；失败不重置，最多一次已知上下文续跑。'))
                facts=execute(facts,'evidence_contract.cjs','facts')
                review.mkdir(mode=0o700);shutil.copyfile(facts/'manifest.json',review/'manifest.json')
                prepare_review(facts,review,task_fields=False)
                review=execute(review,'review_contract.cjs','fact_review')
            prepare_period(period,[facts],ASPECT_CANDIDATE,source_complete=True,fact_review_directories=[review],
                           sequential_items=True,next_item_in_receipt=True,monthly_whole_evidence=entry['kind']=='month')
            if prepare_only:
                result.update(status='facts_ready',phase='fact_review')
            else:
                period=execute(period,'delivery_period_contract.cjs','assessment')
                report=build_report(period);save(directory/'report.json',report)
                self.runner._run_command(['/usr/local/bin/node',str(self.runner.repository/'tools/zhiyongli/rebuild/preview.mjs'),
                    '--report',str(directory/'report.json'),'--output',str(directory/'report.html')])
                result.update(status='report_ready',phase='completed',report=str(directory/'report.json'),
                              page=str(directory/'report.html'),calculation=report['calculation'])
        except (RuntimeError,ValueError,OSError) as error:
            result.update(status='needs_attention',error_type=type(error).__name__,reason=str(error)[-1800:])
            result['stage_states']={name:stage_status(work/name) for name in ['facts','fact-review','period']}
            failed=work/{'facts':'facts','fact_review':'fact-review','assessment':'period'}.get(result['phase'],'population')
            if (failed/'review-required.json').exists():
                result['reason']=json.loads((failed/'review-required.json').read_text())['reason']
            self.failure_page(directory,result)
        result['elapsed_seconds']=round(prior_elapsed+time.monotonic()-began,3)
        save(status,result);return result

    def failure_page(self,directory,result):
        """技术失败时仍交付可核的已保存过程，不把它冒充完整评审。"""
        work=directory/'sampling-revision-v2' if result.get('sampling_revision_reason') else directory
        facts=next((Path(row['directory']) for row in result['phases'] if row['phase']=='facts'),continued_directory(work/'facts'))
        if not (facts/'submitted.json').exists() and not (facts/'staged.json').exists():return
        failed=continued_directory(work/{'facts':'facts','fact_review':'fact-review','assessment':'period'}.get(result['phase'],'population'))
        states={'output_limit':'模型单次输出达到上限','context_budget_exhausted':'已到上下文边界',
            'budget_exhausted':'累计请求额度已用完','needs_receipt_review':'请求回执待核对',
            'needs_review':'保存内容未通过校验','provider_failure':'模型服务返回失败',
            'failed_after_known_responses':'模型未完成最终提交','failed_before_send':'模型调用前执行失败'}
        try:
            native=json.loads((failed/'run-state.json').read_text())
            label={'facts':'事实整理','fact_review':'事实复核','assessment':'分项评审'}[result['phase']]
            reason=label+'未完成：'+states[native['state']]
            report=build_incomplete(facts,dict(phase=result['phase'],state=native['state'],reason=reason),ASPECT_CANDIDATE)
            result['failure_summary']=reason
            save(directory/'report.json',report)
            self.runner._run_command(['/usr/local/bin/node',str(self.runner.repository/'tools/zhiyongli/rebuild/preview.mjs'),
                '--report',str(directory/'report.json'),'--output',str(directory/'report.html')])
            result['partial_report']=str(directory/'report.html')
        except (RuntimeError,ValueError,OSError,KeyError) as error:
            result['partial_report_error']=str(error)

    def recover_assessment(self,entry):
        """仅恢复一次已知选项接口错误；沿用事实、复查、已保存分项与累计预算。"""
        directory=self.root/entry['kind']/('user'+entry['user_id'])/entry['key']
        result=json.loads((directory/'delivery-state.json').read_text())
        parent=directory/'period';target=directory/'period-resume1'
        if result['status']!='needs_attention' or result['phase']!='assessment':raise ValueError('本入口仅处理评分接口恢复')
        save(directory/'delivery-state-before-recovery.json',result)
        prepare_resume(parent,target,'修复有争议事实仍出现在评分可选菜单的接口错误；冻结已保存项，只继续剩余项。',contract_repair=True)
        began=time.monotonic();self.runner._probe(target,'delivery_period_contract.cjs')
        ledger=audit(target);report=build_report(target);save(directory/'report.json',report)
        self.runner._run_command(['/usr/local/bin/node',str(self.runner.repository/'tools/zhiyongli/rebuild/preview.mjs'),
            '--report',str(directory/'report.json'),'--output',str(directory/'report.html')])
        result.update(status='report_ready',phase='completed',report=str(directory/'report.json'),page=str(directory/'report.html'),
            calculation=report['calculation'],recovery=dict(kind='blocked_fact_options_v1',new_requests=len(ledger['requests']),
                cumulative_assessment_requests=ledger['cumulative_requests'],elapsed_seconds=round(time.monotonic()-began,3)))
        result['elapsed_seconds']+=round(time.monotonic()-began,3)
        result.pop('reason',None);result.pop('error_type',None)
        save(directory/'delivery-state.json',result);self.index();return result

    def recover_validation(self,entry):
        """已核清的旧提交次数停机只恢复一次；事实、复查、分项和累计请求均继承。"""
        directory=self.root/entry['kind']/('user'+entry['user_id'])/entry['key']
        result=json.loads((directory/'delivery-state.json').read_text())
        if result['status']!='needs_attention' or result['phase'] not in {'facts','assessment'}:
            raise ValueError('本入口仅处理已知事实或评分提交停机')
        work=directory/'sampling-revision-v2' if result.get('sampling_revision_reason') else directory
        parent=work/('facts' if result['phase']=='facts' else 'period');target=parent.with_name(parent.name+'-resume1')
        if target.exists():
            from .resume import verify
            if (target/'run-state.json').exists():raise ValueError('本阶段的一次恢复已执行，不再次运行')
            verify(target);note=json.loads((target/'resume-parent.json').read_text())
            if note['directory']!=str(parent.resolve()) or not note.get('contract_repair'):
                raise ValueError('已有恢复检查点与本次明确修复不一致')
        else:
            repair=stage_status(parent)!='context_budget_exhausted'
            note=prepare_resume(parent,target,'从已核清的上下文边界或执行合同修复继续；沿用已存内容和原请求额度。',contract_repair=repair)
        save(directory/'delivery-state-before-validation-recovery.json',result)
        result['status']='running';save(directory/'delivery-state.json',result);began=time.monotonic()
        try:
            self.runner._probe(target,'evidence_contract.cjs' if result['phase']=='facts' else 'delivery_period_contract.cjs')
            if result['phase']=='facts':
                review=work/'fact-review';review.mkdir(mode=0o700)
                shutil.copyfile(target/'manifest.json',review/'manifest.json');prepare_review(target,review,task_fields=False)
                result['phase']='fact_review';save(directory/'delivery-state.json',result)
                review=self.runner._probe_with_resume(review,'review_contract.cjs')
                period=work/'period';prepare_period(period,[target],ASPECT_CANDIDATE,source_complete=True,
                    fact_review_directories=[review],sequential_items=True,next_item_in_receipt=True,monthly_whole_evidence=entry['kind']=='month')
                result['phase']='assessment';save(directory/'delivery-state.json',result)
                target=self.runner._probe_with_resume(period,'delivery_period_contract.cjs')
            report=build_report(target);save(directory/'report.json',report)
            self.runner._run_command(['/usr/local/bin/node',str(self.runner.repository/'tools/zhiyongli/rebuild/preview.mjs'),
                '--report',str(directory/'report.json'),'--output',str(directory/'report.html')])
            result.update(status='report_ready',phase='completed',report=str(directory/'report.json'),
                page=str(directory/'report.html'),calculation=report['calculation'])
            result.pop('reason',None);result.pop('error_type',None)
        except (RuntimeError,ValueError,OSError) as error:
            result.update(status='needs_attention',error_type=type(error).__name__,reason=str(error)[-1800:])
            self.failure_page(directory,result)
        result['recovery']=dict(kind=note.get('contract_repair','context_budget_continuation_v1'),parent=str(parent),directory=str(target),
            elapsed_seconds=round(time.monotonic()-began,3),maximum_attempts=1)
        result['elapsed_seconds']=result.get('elapsed_seconds',0)+result['recovery']['elapsed_seconds']
        save(directory/'delivery-state.json',result);self.index();return result

    def run(self,kind,*,limit,prepare_only=False):
        if type(limit) is not int or limit<=0:raise ValueError('交付数量须为正整数')
        with local_lock(self.root/'control/delivery.lock'):
            count=0
            for entry in self.entries(kind):
                path=self.root/entry['kind']/('user'+entry['user_id'])/entry['key']/'delivery-state.json'
                if path.exists():
                    current=json.loads(path.read_text())
                    if current['status']=='facts_ready':
                        if prepare_only:continue
                    elif current['status']!='running' or current['phase']!='selection' or list(path.parent.glob('*/run-state.json')):continue
                result=self.run_entry(entry,prepare_only=prepare_only);count+=1
                print(json.dumps(dict(user_id=entry['user_id'],kind=kind,key=entry['key'],status=result['status'],
                    elapsed_seconds=result.get('elapsed_seconds'),phase=result['phase'],
                    calculation_status=result.get('calculation',{}).get('status')),ensure_ascii=False),flush=True)
                self.index()
                if count>=limit:break
        return self.index()

    def index(self):
        rows=[json.loads(path.read_text()) for path in self.root.glob('*/*/*/delivery-state.json')]
        value=dict(version=VERSION,root=str(self.root),entries=rows,
            report_ready=sum(row['status']=='report_ready' for row in rows),
            needs_attention=sum(row['status']=='needs_attention' for row in rows),
            running=sum(row['status']=='running' for row in rows),
            facts_ready=sum(row['status']=='facts_ready' for row in rows),
            limitation='本地离线交付候选，真实抽样范围保留；没有发布或替换生产成绩。')
        save(self.root/'delivery-index.json',value);return value


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ['root','timeline','source','queue']:parser.add_argument('--'+name,type=Path,required=True)
    parser.add_argument('--kind',choices=['week','month'],required=True)
    parser.add_argument('--limit',type=int,default=1)
    parser.add_argument('--prepare-only',action='store_true',help='只整理并复核事实，周期末不加此参数即可继续评分')
    parser.add_argument('--month',help='月评周期YYYY-MM；未指定时使用队列最后一周所在月')
    parser.add_argument('--runtime',type=Path,help='固定Pi运行时目录；不改变模型版本要求')
    parser.add_argument('--model-config',type=Path,help='既有固定模型配置文件；不在命令行传凭据')
    args=parser.parse_args()
    value=Delivery(args.root,timeline=args.timeline,source=args.source,queue=args.queue,month=args.month,
                   runtime=args.runtime,model_config=args.model_config).run(args.kind,limit=args.limit,prepare_only=args.prepare_only)
    print(json.dumps({key:value[key] for key in ['report_ready','needs_attention','running','facts_ready']}))


if __name__=='__main__':main()
