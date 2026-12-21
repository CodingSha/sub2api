"""正式Pi Worker：单槽领取、只读采集、周期评审、同包幂等导入与有界恢复。"""
from contextlib import contextmanager
from datetime import date,datetime,timedelta,timezone
import json
import os
from pathlib import Path
import signal
import threading
import time

from .collection import prepare as prepare_source
from .evidence import freeze_period,INTERACTION_POLICY
from .inventory import save
from .production_runner import ProductionRunner,Incomplete,WindowPaused,read
from .replay_scheduler import local_lock,ExecutionSlotBusy
from .task_index import build as build_index
from .timeline import digest
from .backend_bundle import convert
from .privacy import VERSION as REDACTION_VERSION
from .publication_view import publication_report,VERSION as PUBLICATION_VERSION
from .publication_repair import VERSION as PUBLICATION_REPAIR_VERSION

RULE='pmje24-task-quality-20261130.1'
LEGACY_RULE='pmje8-quality-aspects-20261129.1'
TZ=timezone(timedelta(hours=8))


def allowed(now=None,*,state=None,directory=None):
    now=(now or datetime.now(TZ)).astimezone(TZ)
    from .execution_window import allowed_at
    from .bootstrap_window import allowed as bootstrap_allowed
    return allowed_at(now) or bootstrap_allowed(state,now,directory)


def temporary_storage(state):
    """长正文的SQLite排序使用状态卷，避免挤满128MiB容器临时盘。"""
    folder=state/'tmp'
    if folder.is_symlink():raise ValueError('评审临时目录不能重定向到状态卷之外')
    folder.mkdir(parents=True,exist_ok=True,mode=0o700);os.chmod(folder,0o700)
    os.environ['SQLITE_TMPDIR']=str(folder);os.environ['TMPDIR']=str(folder)
    # 已加载的SQLite可能缓存了启动时的临时目录；直接核对其实际配置。
    import sqlite3
    with sqlite3.connect(':memory:') as database:
        database.execute("PRAGMA temp_store_directory='"+str(folder).replace("'","''")+"'")
        if database.execute('PRAGMA temp_store_directory').fetchone()!=(str(folder),):
            raise ValueError('SQLite临时目录未切换至状态卷')
    return folder


def source_snapshot(connection,root,cache,job,excluded):
    from ..source_snapshot import collect
    if not (root/'latest.json').exists():
        collect(connection,root,excluded,str(job['period_start'])+'T00:00:00+08:00',
            [job['user_id']],shared_root=cache)


def source_connection(dsn):
    import psycopg
    from psycopg.conninfo import conninfo_to_dict,make_conninfo
    config=conninfo_to_dict(dsn)
    options=config.get('options','')+' -c statement_timeout=180000 -c lock_timeout=5000'
    return psycopg.connect(make_conninfo(dsn,options=options),connect_timeout=10)


def freeze(root,source,timeline,job,excluded,*,provisional=False):
    scope=job.get('worktime_scope')
    if not (root/'manifest.json').exists():
        value=read(root/'scope/manifest.json') or freeze_period(timeline,source,root/'scope',str(job['user_id']),
            str(job['period_start'])+'T00:00:00+08:00',str(job['period_end'])+'T00:00:00+08:00',
            excluded,interaction_policy=INTERACTION_POLICY,worktime_scope=scope,through=job.get('through_date'))
        if provisional:
            value['source_complete']=False;value.pop('case_id');value['case_id']=digest(value)
        save(root/'manifest.json',value)
    if read(root/'manifest.json').get('unknown_legacy_rollup'):
        raise Incomplete('存在无法证明时间的旧审计聚合条目；保留已冻结来源，暂不调用模型或发布。')
    build_index(root)


def cached(state,user_id):
    # 每人至多三份最近完成的事实；过期、未完成和其他人的事实不进入当前模型。
    entries=[]
    for path in (state/'facts'/str(user_id)).glob('*.json'):
        entry=read(path)
        if entry:entries.append((path.stat().st_mtime,entry))
    return [row[1] for row in sorted(entries,reverse=True,key=lambda row:row[0])[:3]]


def remember(state,job,root):
    control=read(root/'production-state.json');execution=Path(control['execution_directory'])
    reused=read(execution/'closure-reuse.json')
    if reused:execution=Path(reused['parent'])
    candidate=read(execution/'submitted.json')
    if not candidate['analysis']['tasks']:return
    key=job['period_type']+'-'+str(job['period_start'])
    save(state/'facts'/str(job['user_id'])/(key+'.json'),dict(directory=str(execution),candidate_sha256=digest(candidate)))


def evaluate(state,job,root,runner,excluded,*,provisional=False):
    source,timeline=prepare_source(root/'source',root/'indexed',user_id=job['user_id'],user_email=job['user_email'],
        start=str(job['period_start']),end=str(job['period_end']),excluded_keys=excluded,worktime_scope=job.get('worktime_scope'))
    freeze(root,source,timeline,job,excluded,provisional=provisional)
    if not (root/'prior-task-memory.json').exists():save(root/'prior-task-memory.json',cached(state,job['user_id']))
    authorization=read(root/'resume-authorization.json') or {}
    report=runner.evaluate(root,provisional=provisional,resume_token=authorization.get('token'),
        rules_version=job.get('rules_version',RULE),reuse_from=() if job.get('recheck_report_id') else cached(state,job['user_id']))
    remember(state,job,root)
    return report


def publication_target(root,bundle):
    """旧包被凭证准入拒绝时另存导出修订，不覆盖原导入意图或重评。"""
    reports=[];changed=False
    for row in bundle['reports']:
        report=row['process_report'];projected=publication_report(report)
        changed=changed or projected is not report
        reports.append(convert(projected,user_email=row['user_email']) if projected is not report else row)
    if not changed:return root,bundle
    if (root/'import.json').exists() or (root/'import-checked.json').exists():
        raise ValueError('已接入报告不能自动替换导出正文，须走正式复评')
    quality=any(row['process_report'].get('publication_view') for row in reports)
    repaired=any(row['process_report'].get('publication_repairs') for row in reports)
    exported=dict(bundle,reports=reports);target=root/('publication-repair-v1' if repaired else 'publication-view-v1' if quality else 'redacted-publication-v1')
    proof=dict(version=PUBLICATION_REPAIR_VERSION if repaired else PUBLICATION_VERSION if quality else REDACTION_VERSION,source_bundle_sha256=digest(bundle),
               publication_bundle_sha256=digest(exported))
    previous=read(target/'publication-parent.json')
    if previous and previous!=proof:raise ValueError('脱敏导出修订与原包绑定不一致')
    if previous is None:save(target/'publication-parent.json',proof)
    return target,exported


def process(db,job,state,source_dsn,runner,excluded,send,import_candidate):
    import psycopg
    from disk_guard import require_space
    root=state/'jobs'/str(job['id']);require_space(state)
    def update(status,phase,message):
        db.execute('''UPDATE zhiyongli_jobs SET state=%s,phase=%s,message=%s,
            completed_units=%s,total_units=1,updated_at=now() WHERE id=%s''',
            (status,phase,message,1 if status=='completed' else 0,job['id']))
    try:
        root.mkdir(parents=True,exist_ok=True,mode=0o700)
        from .worktime import VERSION,contract
        if str(job['scope_key']).startswith(VERSION):
            job=dict(job,worktime_scope=contract(str(job['period_start']),str(job['period_end'])))
        identity={key:str(job[key]) for key in ['id','user_id','user_email','period_type','period_start','period_end','rules_version','scope_key']}
        previous=read(root/'job.json')
        if previous and previous!=identity:raise ValueError('本地作业目录与正式任务身份不一致')
        save(root/'job.json',identity)
        if job['phase']=='resume_requested':
            save(root/'resume-authorization.json',dict(token=str(job['updated_at']),job_id=job['id']))
            save(root/'retry.json',dict(attempts=0,not_before=0))
        update('running','collecting','采集完整周期来源')
        frozen=read(root/'import-bundle.json')
        if frozen is None:
            if not (root/'source/latest.json').exists():
                with source_connection(source_dsn) as source:
                    source_snapshot(source,root/'source',state/'source-cache',job,excluded)
            update('running','evaluating','Pi分析任务过程并评审八项质量')
            report=evaluate(state,job,root,runner,excluded)
            frozen=dict(schema_version=1,source_name='zhiyongli-process-production',reports=[convert(report,user_email=job['user_email'])])
        update('running','importing','接入已校验报告并发布')
        publication_root,frozen=publication_target(root,frozen)
        import_candidate(publication_root,job,frozen,send)
        update('completed','done','完整周期报告已接入并发布')
        save(root/'outcome.json',dict(state='completed',at=time.time()))
    except ExecutionSlotBusy:
        update('queued','waiting_slot','等待唯一模型执行槽')
    except WindowPaused:
        update('queued','waiting_window','运行窗口关闭或已受控停止，等待从检查点继续')
    except Exception as error:
        import traceback
        try:previous=read(root/'retry.json') or dict(attempts=0)
        except (OSError,ValueError):previous=dict(attempts=2)
        previous['attempts']+=1;previous['not_before']=time.time()+min(30*4**min(previous['attempts']-1,3),300)
        writable=True
        try:
            save(root/'retry.json',previous)
            save(root/'failure.json',dict(error_type=type(error).__name__,traceback=traceback.format_exc(),at=time.time()))
            save(root/'outcome.json',dict(state='failed',attempts=previous['attempts'],error_type=type(error).__name__,at=time.time()))
        except OSError:writable=False
        # 持续故障在三轮后告警并停止自动发送；其他人员继续执行。
        message='评审执行异常，已保留检查点；自动恢复中' if previous['attempts']<3 else '自动恢复次数用完，需处理执行故障；不影响其他人员评分'
        update('failed','execution_failed' if writable else 'checkpoint_unwritable',message if writable else '本地检查点不可写，需处理存储故障；不影响其他人员评分')


def tick(db,state,source_dsn,runner,excluded,send,import_candidate):
    from psycopg.rows import dict_row
    jobs=db.cursor(row_factory=dict_row).execute('''SELECT j.*,u.email AS user_email FROM zhiyongli_jobs j
        JOIN users u ON u.id=j.user_id WHERE (j.rules_version IN (%s,%s) OR j.rules_version LIKE 'plan:%%') AND j.state IN ('queued','running','failed')
        ORDER BY CASE WHEN j.state='failed' THEN 1 ELSE 0 END,
        CASE WHEN j.period_type='week' THEN 0 ELSE 1 END,j.period_start,j.id''',(RULE,LEGACY_RULE)).fetchall()
    for job in jobs:
        if not db.execute('SELECT pg_try_advisory_lock(245,%s::int)',(job['id'],)).fetchone()[0]:continue
        try:
            try:retry=read(state/'jobs'/str(job['id'])/'retry.json')
            except (OSError,ValueError):
                if job['phase']=='resume_requested':retry=None
                else:
                    db.execute("UPDATE zhiyongli_jobs SET state='failed',phase='checkpoint_corrupt',message='恢复回执损坏，需核对后明确恢复；不影响其他人员评分',updated_at=now() WHERE id=%s",(job['id'],))
                    continue
            if job['state']=='failed' and job['phase']=='checkpoint_unwritable':continue
            if job['state']=='failed' and retry and (retry['attempts']>=3 or retry['not_before']>time.time()):continue
            current=db.execute('SELECT state FROM zhiyongli_jobs WHERE id=%s',(job['id'],)).fetchone()[0]
            if current not in {'queued','running','failed'}:continue
            process(db,job,state,source_dsn,runner,excluded,send,import_candidate);return True
        finally:db.execute('SELECT pg_advisory_unlock(245,%s::int)',(job['id'],))
    return False


def preparation(plan,state,source_dsn,runner,excluded,*,bootstrap_only=False):
    import psycopg
    from disk_guard import require_space
    now=datetime.now(TZ);stamp=now.timestamp()
    journal=state/'preparation-queue.json';queue=read(journal) or {};candidates=[]
    from .bootstrap_window import authorization,allowed as bootstrap_allowed,PERMIT
    permit=authorization(state,now) if bootstrap_only else None
    if bootstrap_only and permit is None:return False
    week=date.fromisoformat(plan['week_start']);periods=[('week',week,week+timedelta(days=7))]
    if plan.get('month_start'):
        month=date.fromisoformat(plan['month_start']);end=(month.replace(day=28)+timedelta(days=4)).replace(day=1)
        periods.append(('month',month,end))
    from .preparation_cadence import due_round
    from .worktime import VERSION,contract,working_dates
    worktime=plan.get('scope_version')==VERSION
    # 先处理最久未准备的人和周期；每个交付准备批次只完成一次，避免重复复制整月索引。
    for kind,start,end in periods:
        if worktime:
            from .worktime import ready_at
            ready=ready_at(start,end)
            if ready is not None and now>=ready:continue
        number=due_round(kind,start,end,now,worktime=worktime)
        if number is None:continue
        if bootstrap_only and (kind!='week' or number!=permit.get('round',1) or str(start)!=permit['week_start']):continue
        for user in plan['users']:
            rule=plan.get('rules_versions',{}).get(kind,RULE)
            suffix=('-plan'+digest(rule)[:16]) if rule.startswith('plan:') else ''
            identity=f"{kind}-{start}-{user['user_id']}"+(f'-{VERSION}' if worktime else '')+suffix;entry=queue.get(identity,{})
            if bootstrap_only and permit['version']==2:
                # 白天恢复只认名单内已经登记的原作业，不能创建其他人员或轮次。
                if str(user['user_id']) not in permit['user_ids'] or entry.get('pending_round')!=permit['round'] or not entry.get('pending_directory'):continue
                expected=state/'preparation'/f"week-{start}-r{permit['round']}-{permit['scope_version']}"/str(user['user_id'])
                if Path(entry['pending_directory']).resolve()!=expected.resolve() or not expected.is_dir() or not bootstrap_allowed(state,now,expected):continue
            if entry.get('completed_round')==number or entry.get('not_before',0)>stamp:continue
            candidates.append((entry.get('last_attempted_at',0),0 if kind=='week' else 1,
                int(user['user_id']),identity,entry,kind,start,end,user,number))
    for _,_,_,identity,entry,kind,start,end,user,number in sorted(candidates):
        pending_round=entry.get('pending_round',number);bucket=f'{kind}-{start}-r{pending_round}'+(f'-{VERSION}' if worktime else '')
        rule=plan.get('rules_versions',{}).get(kind,RULE)
        suffix=('-plan'+digest(rule)[:16]) if rule.startswith('plan:') else ''
        bucket+=suffix
        root=Path(entry['pending_directory']) if entry.get('pending_directory') else state/'preparation'/bucket/str(user['user_id'])
        failed=state/'preparation-errors'/bucket/(str(user['user_id'])+'.json')
        require_space(state)
        job=dict(user_id=user['user_id'],user_email=user['user_email'],period_type=kind,period_start=start.isoformat(),period_end=end.isoformat(),rules_version=rule)
        if worktime:
            job['worktime_scope']=contract(start,end)
            if kind=='week':job['through_date']=str(working_dates(start,end)[pending_round-1])
        entry=dict(entry,pending_directory=str(root),pending_round=pending_round,last_attempted_at=stamp)
        queue[identity]=entry;save(journal,queue)
        try:
            root.mkdir(parents=True,exist_ok=True,mode=0o700)
            with source_connection(source_dsn) as source:source_snapshot(source,root/'source',state/'source-cache',job,excluded)
            evaluate(state,job,root,runner,excluded,provisional=True)
            save(root/'finished.json',dict(at=time.time(),state='facts_ready'))
            entry.update(completed_round=pending_round,not_before=0);entry.pop('pending_directory');entry.pop('pending_round')
            if kind=='week' and pending_round==1 and all(queue.get(f"week-{start}-{user['user_id']}",{}).get('completed_round',0)>=1 for user in plan['users']):
                if authorization(state,now):
                    save(state/'control/daytime-completed.json',dict(week_start=str(start),users=len(plan['users']),at=time.time()))
                    (state/PERMIT).unlink()
        except WindowPaused:
            save(journal,queue);return False
        except Exception as error:
            save(failed,dict(at=time.time(),state='preparation_failed',error_type=type(error).__name__))
            entry.update(not_before=stamp+24*3600)
        save(journal,queue)
        if permit and permit['version']==2 and all(queue.get(f"week-{permit['week_start']}-{uid}-{permit['scope_version']}",{}).get('completed_round',0)>=permit['round'] for uid in permit['user_ids']):
            save(state/'control/daytime-completed.json',dict(permit=permit,users=len(permit['user_ids']),at=time.time()))
            # 仅收回本次许可，避免覆盖运维刚更换的另一份许可。
            if authorization(state,datetime.now(TZ))==permit:(state/PERMIT).unlink()
        return True
    return False


def run(args,*,private_value,send,schedule,import_candidate):
    import psycopg
    if args.workers!=1 or args.source_connections!=1 or args.reading_concurrency!=1:raise ValueError('Pi正式评审固定1执行槽、1来源连接和顺序阅读')
    def dsn(name):
        file=os.environ.get(name+'_FILE');return private_value(file) if file else os.environ.get(name)
    product_dsn=dsn('ZHIYONGLI_DB_DSN');source_dsn=dsn('ZHIYONGLI_SOURCE_DSN')
    if not product_dsn or not source_dsn:raise ValueError('缺少正式产品库或只读来源库连接')
    state=args.state.resolve();state.mkdir(parents=True,exist_ok=True,mode=0o700);os.chmod(state,0o700)
    temporary_storage(state)
    runner=ProductionRunner(state,runtime=args.pi_runtime,model_config=os.environ['ZHIYONGLI_MODEL_CONFIG'],
        model_slot=state/'control/model-slot.lock',request_limit=args.max_requests_per_job,enforce_window=True)
    stopped=threading.Event()
    def stopping(*_):
        save(state/'control/stopping',dict(at=time.time()));stopped.set()
    for sig in (signal.SIGINT,signal.SIGTERM):signal.signal(sig,stopping)
    def heartbeat():
        while not stopped.is_set():
            save(state/'heartbeat.json',dict(pid=os.getpid(),at=time.time(),executor='pi',model_slots=1))
            stopped.wait(10)
    with local_lock(state/'control/worker.lock'):
        (state/'control/stopping').unlink(missing_ok=True)
        pulse=threading.Thread(target=heartbeat,daemon=True);pulse.start();plan=None;scheduled=0
        try:
            while not stopped.is_set():
                try:
                    if args.schedule_mode=='enabled' and time.time()-scheduled>=60:
                        result=schedule();plan=result.get('process_preparation');scheduled=time.time()
                        save(state/'schedule-status.json',dict(state='ready',at=scheduled,jobs=len(result.get('jobs',[]))))
                    worked=False
                    regular=allowed()
                    if allowed(state=state) and not (state/'pause-new-requests').exists():
                        from .retention import maintain
                        maintain(state)
                        if regular:
                            with psycopg.connect(product_dsn,autocommit=True,connect_timeout=10) as db:
                                worked=tick(db,state,source_dsn,runner,args.exclude_api_key_id,send,import_candidate)
                        if not worked and plan:worked=preparation(plan,state,source_dsn,runner,args.exclude_api_key_id,bootstrap_only=not regular)
                    if args.once:break
                    stopped.wait(0.2 if worked else 10)
                except Exception as error:
                    save(state/'worker-error.json',dict(at=time.time(),error_type=type(error).__name__))
                    if args.once:raise
                    stopped.wait(15)
        finally:
            stopped.set();pulse.join(timeout=2);(state/'heartbeat.json').unlink(missing_ok=True)
