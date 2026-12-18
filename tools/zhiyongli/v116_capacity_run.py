"""同版最大周、最大月及全月增量：复用既有影子账簿，不按天拆出模型作业。"""
import argparse
from contextlib import closing
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import sys
import time


def replay_month(manifest):
    from tools.zhiyongli.rebuild.timeline import digest
    from tools.zhiyongli.rebuild.projection import open_timeline
    scope = manifest['period']['worktime_scope']
    dates = scope['working_dates']
    records = manifest['records']
    pending = {r['event_id']:r for r in records}
    if len(pending) != len(records) or not dates or dates != sorted(set(dates)):
        raise ValueError('增量来源重复或工作日缺失')
    merged, checkpoints = [], []
    with closing(open_timeline(Path(manifest['timeline']),sealed_copy=True)) as db:
        db.execute('PRAGMA query_only=ON')
        for day in dates:
            start = datetime.fromisoformat(day+'T08:00:00+08:00')
            batch = []
            for key,revision,body in db.execute('''SELECT id,revision,body_sha256 FROM events
                    WHERE active=1 AND user_id=? AND at_epoch>=? AND at_epoch<?
                    ORDER BY at_epoch,request_row,CASE side WHEN 'request' THEN 0 ELSE 1 END,frame_index,position''',
                    (manifest['user_id'],start.timestamp(),(start+timedelta(hours=10)).timestamp())):
                if key not in pending:
                    continue
                item = pending.pop(key)
                if (revision,body) != (item['revision'],item['body_sha256']):
                    raise ValueError('增量记录已变动')
                batch.append(item)
            merged.extend(batch)
            checkpoints.append(dict(day=day,added=len(batch),cumulative=len(merged),sha256=digest(batch)))
    if pending or merged != records or digest({k:v for k,v in manifest.items() if k!='case_id'}) != manifest['case_id']:
        raise ValueError('全月增量重组与原冻结来源不一致')
    manifest['records'] = merged
    return dict(case_id=manifest['case_id'],records=len(merged),days=checkpoints,records_sha256=digest(merged))


def plan(queue, runs):
    from .release_gate_v116 import CANDIDATE, MIN_COHORT_SIZE, digest, file_sha256, load
    if queue['version'] != CANDIDATE or len(queue['rows']) < MIN_COHORT_SIZE:
        raise ValueError('需要至少107人的原 v116 队列')
    week = load(runs/'weekly-source-inventory-v89-a/acceptance.json')
    month = runs/'month-windows-e-a'
    users = load(month/'acceptance.json')['users']
    if len(users) < MIN_COHORT_SIZE:
        raise ValueError('完整月清单少于107人')
    selected = []
    for key in ('max_records','max_navigation'):
        item = week[key]
        row = next(r for r in queue['rows'] if r['job']==item['job'])
        if row['source_manifest_sha256']!=item['source_manifest_sha256'] or row['source_case_id']!=item['case_id']:
            raise ValueError('周容量窗口与影子来源不一致')
        selected.append(dict(row,capacity_scope='maximum_week'))
    for field in ('records','input_navigation_groups'):
        item = max(users,key=lambda u:u[field])
        frozen = month/'periods'/item['user_id']
        selected.append(dict(job='202611'+item['user_id'].zfill(6),records=item['records'],
            frozen_source=str(frozen),source_case_id=item['case_id'],source_manifest_sha256=item['manifest_sha256'],
            shadow_job_id=digest(dict(batch_id=queue['batch_id'],source_case_id=item['case_id'])),
            capacity_scope='maximum_month',incremental=True))
    if len({r['source_case_id'] for r in selected})!=4:
        raise ValueError('容量来源重复')
    for r in selected:
        if file_sha256(Path(r['frozen_source'])/'manifest.json')!=r['source_manifest_sha256']:
            raise ValueError('冻结清单已改变')
    return dict(queue,rows=selected,model_order=[r['job'] for r in selected])


def collect(queue, runs, out):
    from .capacity_v116 import verify, SCOPES, LIMITS, delivery_deadline
    from .release_gate_v116 import digest, file_sha256, load
    from .reviewed_formal import implementation_files, save
    from .v116_shadow_host import DEFAULT_ROOT
    from .v116_integration import verify_nonempty
    implementation = digest(implementation_files(queue['runtime_source_root']))
    identity = dict(candidate_version=queue['version'],implementation_sha256=implementation,
                    production_touched=False,production_import_allowed=False)
    jobs, issues = {}, {}
    for row in queue['rows']:
        job = row['job']
        run = runs/f'job-{job}-v116-repaired-h'
        try:
            note = runs.parent/f'runner-{job}-v116-repaired-h.json'
            host = load(note)
            context = load(run/'shadow-job-context.json')
            if (host['exit_code'] != 0 or host['container_state']['OOMKilled'] or host['output']!=str(run)
                    or host['limits'] != LIMITS
                    or context['batch_id'] != queue['batch_id'] or context['runtime_source_root']!=queue['runtime_source_root']
                    or any(context[k]!=row[k] for k in ('job','source_manifest_sha256','source_case_id','shadow_job_id'))
                    or file_sha256(run/'assessment/manifest.json')!=row['source_manifest_sha256']):
                raise ValueError('运行资源、身份或来源不符')
            if row.get('incremental') and context['incremental']!=replay_month(load(run/'assessment/manifest.json')):
                raise ValueError('完整增量未复现')
            due = delivery_deadline(row['capacity_scope'], host['started_at'])
            if not host['started_at'] < host['finished_at'] <= due:
                raise ValueError('真实执行未在对应交付窗口内完成')
            proof = verify_nonempty(queue,run,out/job,DEFAULT_ROOT)
            jobs[job] = dict(requests=proof['cumulative_requests'],host=str(note),host_sha256=file_sha256(note),
                             proof=proof['proof_path'],proof_sha256=proof['proof_sha256'],go_log=proof['go_log'],
                             go_log_sha256=proof['go_log_sha256'],context=str(run/'shadow-job-context.json'),
                             context_sha256=file_sha256(run/'shadow-job-context.json'),deadline=due,
                             records=row['records'],source_case_id=row['source_case_id'])
        except (OSError,ValueError,KeyError,TypeError,subprocess.CalledProcessError) as error:
            issues[job] = type(error).__name__+': '+str(error)[:240]
    scopes = {}
    for scope in SCOPES:
        group = 'maximum_month' if scope=='full_incremental' else scope
        required = [r['job'] for r in queue['rows'] if r['capacity_scope']==group]
        counts = {job:jobs[job]['requests'] for job in required if job in jobs}
        complete = len(counts)==len(required)==2
        if complete:
            complete = len({jobs[j]['deadline'] for j in required})==1
        receipt = dict(identity,scope=scope,status='passed' if complete else 'not_passed',end_to_end=complete,
            cumulative_requests_by_job=counts,real_model_requests=sum(counts.values()),jobs={j:jobs[j] for j in counts},
            issues={j:issues[j] for j in required if j in issues},go_or_database_verified=complete,
            resource_limits_verified=complete,deadline_met=complete)
        path = out/(scope+'.json')
        save(path,receipt)
        scopes[scope] = dict(receipt,receipt=str(path),receipt_sha256=file_sha256(path))
    result = verify(dict(identity,scopes=scopes,go_or_database_verified=len(jobs)==4),
                    candidate_version=queue['version'],implementation_sha256=implementation)
    save(out/'capacity.json',result)
    print(result['status'],result['reasons'])
    return result['status']=='passed'


def main():
    from .v116_shadow_cohort import prior_jobs
    from .release_gate_v116 import load
    from .reviewed_formal import save
    from .v116_shadow_host import DEFAULT_ROOT as root
    import plistlib
    import subprocess
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--queue',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--collect',action='store_true',help='只核验实际模型、资源、期限及 Go 原件')
    args = parser.parse_args()
    os.umask(0o077)
    out = args.output.resolve()
    volume = plistlib.loads(subprocess.check_output(['diskutil','info','-plist','/Volumes/Gary SSD 1T']))
    if (volume.get('VolumeUUID','').upper()!='D5E8BEBA-511B-4B30-855E-2A2BD54A30B2'
            or not os.access(root,os.W_OK) or not out.is_relative_to(root/'receipts')):
        parser.error('仅允许 SSD 私有回执目录')
    runs = root/'linux-state/runs'
    queue = plan(load(args.queue),runs)
    seen = prior_jobs(runs, queue['rows'])
    out.mkdir(mode=0o700)
    save(out/'capacity-queue.json',queue)
    if args.collect:
        raise SystemExit(0 if collect(queue,runs,out) else 2)
    for row in queue['rows']:
        job = row['job']
        save(out/(job+'.json'),dict(job=job,capacity_scope=row['capacity_scope'],records=row['records'],
             existing_ledger=job in seen, state='planned', production_touched=False))
        print(job,row['capacity_scope'],row['records'],'existing' if job in seen else 'planned')


if __name__=='__main__':
    main()
