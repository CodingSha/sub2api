"""汇总固定回放的真实请求、耗时和报告；不调用模型，不导入或发布成绩。"""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

from .backend_bundle import convert
from .execution import audit,MODEL
from .execution_window import weekly_window
from .inventory import save
from .timeline import digest


def build(root,accounts):
    root=Path(root);accounts=json.loads(Path(accounts).read_text())['accounts']
    entries=[];totals=Counter();intervals=[];native=[];issues=[]
    for path in sorted(root.glob('*/*/*/run-state.json')):
        state=json.loads(path.read_text());directory=path.parent
        if state['state'] in {'preparing','requesting'}:raise ValueError('仍有活跃模型请求，不能封口交付回执')
        ledger=audit(directory)
        for number in range(1,state['requests']+1):
            request=json.loads((directory/('request-'+str(number)+'.json')).read_text())['payload']
            if request.get('model')!=MODEL or request.get('reasoning_effort',request.get('reasoning',{}).get('effort'))!='high':
                issues.append(dict(directory=str(directory.relative_to(root)),request=number,reason='模型或推理强度不符'))
        elapsed=state.get('elapsed_seconds',0);started=state['started_at']/1000
        intervals.extend([(started,1),(started+elapsed,-1)])
        kind=directory.parent.parent.name
        totals[kind+'_model_seconds']+=elapsed;totals['requests']+=state['requests']
        totals['unknown_requests']+=ledger['unknown_requests'];totals['known_failures']+=ledger['known_failures']
        totals['tool_errors']+=state.get('tool_errors',0)
        totals['maximum_rss_kib']=max(totals['maximum_rss_kib'],state.get('maximum_rss_kib',0))
        native.append(dict(directory=str(directory.relative_to(root)),state=state['state'],requests=state['requests'],
            elapsed_seconds=elapsed,unknown_requests=ledger['unknown_requests'],known_failures=ledger['known_failures']))
    bundles=[]
    for path in sorted(root.glob('*/*/*/delivery-state.json')):
        state=json.loads(path.read_text());directory=path.parent;entry=state['entry'];kind=entry['kind']
        if state['status']=='running':raise ValueError('固定批次仍有运行条目，不能封口')
        report=json.loads((directory/'report.json').read_text())
        if digest({key:val for key,val in report.items() if key!='sha256'})!=report['sha256']:
            raise ValueError('报告摘要不符：'+str(directory))
        html=(directory/'report.html').read_text()
        embedded=html.split('<script id="report-data" type="application/json">',1)[1].split('</script>',1)[0]
        if json.loads(embedded)!=report:raise ValueError('页面内嵌报告与JSON不符：'+str(directory))
        bundle=dict(schema_version=1,source_name='zhiyongli-pi-task-agent-20261129',
            reports=[convert(report,user_email=accounts[entry['user_id']]['user_email'])])
        save(directory/'backend-bundle.json',bundle);bundles.extend(bundle['reports'])
        calculation=report['calculation'];coverage=report['coverage'].get('task_package',{})
        prefix=str(directory.relative_to(root))
        model_seconds=sum(row['elapsed_seconds'] for row in native if row['directory']==prefix
                          or row['directory'].startswith(prefix+'-'))
        recorded_seconds=max(state.get('elapsed_seconds',0),model_seconds)
        totals[kind+'_recorded_execution_seconds']+=recorded_seconds
        totals[kind+'_entries']+=1;totals[kind+'_'+state['status']]+=1
        totals[kind+'_'+calculation['status']]+=1
        entries.append(dict(**entry,status=state['status'],score_status=calculation['status'],
            score=calculation['score'],rating=calculation.get('rating'),
            model_seconds=round(model_seconds,3),recorded_execution_seconds=round(recorded_seconds,3),
            indexed_records=coverage.get('source_records'),candidate_inputs=coverage.get('candidate_inputs'),
            analyzed_tasks=coverage.get('analyzed_tasks'),evidence_records=coverage.get('evidence_records'),
            report_sha256=report['sha256'],execution_directory=state.get('execution_directory')))
    if totals['week_entries']!=16 or totals['month_entries']!=16:raise ValueError('固定16周及16月尚未全部形成报告状态')
    save(root/'backend-bundle.json',dict(schema_version=1,source_name='zhiyongli-pi-task-agent-20261129',reports=bundles))
    active=peak=0
    for _,delta in sorted(intervals):active+=delta;peak=max(peak,active)
    totals['observed_model_client_peak']=peak
    if peak>1:issues.append(dict(reason='回放中存在本地模型客户端重叠',observed_peak=peak))
    receipt=dict(version='zhiyongli-task-delivery-receipt-20261129.1',totals=dict(totals),entries=entries,
        native_runs=native,issues=issues,execution_window=weekly_window(),
        scope='本地16人固定周/月回放；未改生产配置或成绩。',
        limitation='模型时间包含本目录全部尝试和恢复，不重复累计父阶段请求；记录执行时间取协调器耗时与模型累计耗时较大值，早期独立试跑未登记的索引开销不能反推。取证任务不等于逐条深读来源，99人容量另作估算。')
    save(root/'delivery-receipt.json',receipt)
    repository=Path(__file__).resolve().parents[3]
    sources=list((repository/'tools/zhiyongli/rebuild').glob('*.py'))+list((repository/'tools/zhiyongli/rebuild').glob('*.cjs'))
    sources+=list((repository/'tools/zhiyongli/rebuild').glob('*.mjs'))
    sources += [repository/'frontend/src/features/zhiyongli'/name for name in
        ('processReport.ts','ProcessReportReader.vue','ProcessEvidence.vue','PersonalView.vue','AdminView.vue')]
    sources += [repository/'backend/internal/zhiyongli'/name for name in ('model.go','store.go','workday_scope.go')]
    save(root/'source-manifest.json',dict(version=receipt['version'],files={str(path.relative_to(repository)):
        hashlib.sha256(path.read_bytes()).hexdigest() for path in sorted(sources)}))
    return receipt


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,required=True);parser.add_argument('--accounts',type=Path,required=True)
    args=parser.parse_args();receipt=build(args.root,args.accounts)
    print(json.dumps(dict(totals=receipt['totals'],issues=receipt['issues']),ensure_ascii=False))


if __name__=='__main__':main()
