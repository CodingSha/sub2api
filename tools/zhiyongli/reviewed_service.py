"""显式选择 v116 时使用的单 Worker 入口；不创建第二个调度进程。"""
import argparse
from datetime import date, datetime, timedelta
import os
from pathlib import Path
import signal
import threading
import time

from . import reviewed_worker as reviewed
from .rebuild import production_worker as legacy, worktime
from .rebuild.inventory import save
from .rebuild.production_runner import ProductionRunner, WindowPaused, read
from .rebuild.replay_scheduler import ExecutionSlotBusy, local_lock


def legacy_month(plan, runner, source_dsn, excluded):
    """跨生效周的旧月仍按原队列、原目录、原执行器准备，不传入新周。"""
    start = date.fromisoformat(plan['month_start'])
    end = (start.replace(day=28)+timedelta(days=4)).replace(day=1)
    now = datetime.now(worktime.TZ)
    number = reviewed.due_round('month', start, end, now, worktime=True)
    if not number or now >= worktime.ready_at(start,end):
        return False
    state = runner.root
    journal = state/'preparation-queue.json'
    queue = read(journal) or {}
    for user in plan['users']:
        uid = str(int(user['user_id']))
        key = f'month-{start}-{uid}-{worktime.VERSION}'
        entry = queue.get(key, {})
        if entry.get('completed_round', 0) >= number or entry.get('not_before', 0) > now.timestamp():
            continue
        pending = entry.get('pending_round', number)
        bucket = f'month-{start}-r{pending}-{worktime.VERSION}'
        folder = state/'preparation'/bucket/uid
        if (pending not in (1,2) or pending > number or folder.resolve() != folder
                or entry.get('pending_directory', str(folder)) != str(folder)):
            raise ValueError('原 PMJE 月准备检查点与本期不符')
        reviewed.check_window(state)
        reviewed.require_space(state)
        job = dict(user, period_type='month', period_start=str(start), period_end=str(end),
                   rules_version=legacy.RULE, worktime_scope=worktime.contract(start,end))
        queue[key] = dict(entry, pending_directory=str(folder), pending_round=pending,
                          last_attempted_at=now.timestamp())
        save(journal, queue)
        try:
            folder.mkdir(parents=True, exist_ok=True, mode=0o700)
            with legacy.source_connection(source_dsn) as source:
                legacy.source_snapshot(source, folder/'source', state/'source-cache', job, excluded)
            legacy.evaluate(state, job, folder, runner, excluded, provisional=True)
            save(folder/'finished.json',dict(at=time.time(), state='facts_ready'))
            queue[key].update(completed_round=pending, not_before=0)
            del queue[key]['pending_directory'], queue[key]['pending_round']
        except (WindowPaused, ExecutionSlotBusy):
            raise
        except Exception as error:
            save(state/'preparation-errors'/bucket/(uid+'.json'),
                 dict(at=time.time(),state='preparation_failed',error_type=type(error).__name__))
            queue[key]['not_before'] = time.time()+86400
        save(journal, queue)
        return True
    return False


def prepare(plan, runner, source_dsn, excluded):
    reviewed.check_window(runner.root)
    effective = date.fromisoformat(os.environ['ZHIYONGLI_PLAN_EFFECTIVE_WEEK'])
    if effective.weekday() or plan['scope_version'] != worktime.VERSION:
        raise ValueError('登记调度范围或生效周不正确')
    rules = plan['rules_versions']
    for kind in ('week','month'):
        start = plan[kind+'_start']
        expected = reviewed.RULE if start and date.fromisoformat(start) >= effective else legacy.RULE
        if rules[kind] != expected:
            raise ValueError('调度与 Worker 生效周期不一致，禁止准备')
    if rules['week'] == legacy.RULE:
        # 月初可能早于本周周一，也可能晚于周一；新月不能进入旧执行器。
        original = plan if rules['month'] == legacy.RULE else dict(plan,month_start='')
        if legacy.preparation(original,runner.root,source_dsn,runner,excluded):
            return True
    elif plan['month_start'] and rules['month'] == legacy.RULE:
        if legacy_month(plan,runner,source_dsn,excluded):
            return True
    return reviewed.prepare_registered(plan,source_dsn,runner,excluded)


def legacy_turn(db, runner, source_dsn, excluded, send, import_candidate):
    """切换后仍按原规则执行旧作业，但不能把没有原现场的运行作业当首次执行。"""
    from psycopg.rows import dict_row
    rows = db.cursor(row_factory=dict_row).execute('''SELECT j.*,u.email AS user_email
        FROM zhiyongli_jobs j JOIN users u ON u.id=j.user_id
        WHERE (j.rules_version IN (%s,%s) OR j.rules_version LIKE 'plan:%%')
        AND j.state IN ('queued','running','failed')
        ORDER BY j.state='failed', j.period_type<>'week',j.period_start,j.id''',
        (legacy.RULE,legacy.LEGACY_RULE)).fetchall()
    for job in rows:
        jid = job['id']
        if not db.execute('SELECT pg_try_advisory_lock(245,%s::int)',(jid,)).fetchone()[0]:
            continue
        try:
            if not db.execute('SELECT 1 FROM zhiyongli_jobs WHERE id=%s AND state=%s AND updated_at=%s',
                              (jid,job['state'],job['updated_at'])).fetchone():
                continue
            folder = runner.root/'jobs'/str(jid)
            if job['phase'] == 'checkpoint_unwritable':
                continue
            if ((job['state'] != 'queued' or job['phase'] in {'resume_requested','waiting_slot','waiting_window'})
                    and not (folder/'job.json').is_file()
                    or job['phase'] == 'importing' and not (folder/'import-bundle.json').is_file()):
                warning = runner.root/'control/legacy-missing'/f'{jid}.json'
                if not warning.exists():
                    save(warning,dict(job_id=jid,at=time.time(),state='missing_checkpoint'))
                continue
            if job['state'] == 'failed':
                try:
                    retry = read(folder/'retry.json')
                    if not retry or retry['attempts'] >= 3 or retry['not_before'] > time.time():
                        continue
                except (OSError,ValueError,KeyError,TypeError):
                    continue
            reviewed.check_window(runner.root)
            legacy.process(db,job,runner.root,source_dsn,runner,excluded,send,import_candidate)
            return True
        finally:
            db.execute('SELECT pg_advisory_unlock(245,%s::int)',(jid,))
    return False


def turn(db, plan, runner, source_dsn, excluded, send, import_candidate):
    """每轮最多一个作业；保留切换前尚未结束的原规则作业。"""
    try:
        reviewed.check_window(runner.root)
        if legacy_turn(db,runner,source_dsn,excluded,send,import_candidate):
            return True
        if reviewed.run_registered(db,source_dsn,runner,excluded,send,import_candidate):
            return True
        return bool(plan) and prepare(plan,runner,source_dsn,excluded)
    except (WindowPaused, ExecutionSlotBusy):
        return False


def run(runner, product_dsn, source_dsn, excluded, schedule, send, import_candidate, *, once=False):
    import psycopg
    from .rebuild.retention import maintain
    state = runner.root
    if (os.environ.get('ZHIYONGLI_REVIEW_PLAN') != reviewed.RULE or not state.is_dir()
            or not excluded or not runner.enforce_window or runner.request_limit != 100
            or not product_dsn or not source_dsn or runner.model_slot != state/'control/model-slot.lock'):
        raise ValueError('登记 Worker 未显式启用或运行合同不一致')
    reviewed.state_root(runner)
    stopped = threading.Event()

    def stop(*_):
        stopped.set()
        save(state/'control/stopping',dict(at=time.time()))

    def heartbeat():
        while not stopped.is_set():
            save(state/'heartbeat.json',dict(pid=os.getpid(),at=time.time(),executor='pi',model_slots=1))
            stopped.wait(10)

    with local_lock(state/'control/worker.lock'):
        legacy.temporary_storage(state)
        (state/'control/stopping').unlink(missing_ok=True)
        handlers = {sig: signal.signal(sig,stop) for sig in (signal.SIGINT,signal.SIGTERM)}
        pulse = threading.Thread(target=heartbeat,daemon=True)
        pulse.start()
        scheduled, plan = None, None
        try:
            while not stopped.is_set():
                worked = False
                try:
                    if scheduled is None or time.monotonic()-scheduled >= 60:
                        result = schedule()
                        plan = result.get('process_preparation')
                        scheduled = time.monotonic()
                        save(state/'schedule-status.json',dict(state='ready',at=time.time(),jobs=len(result['jobs'])))
                    reviewed.check_window(state)
                    maintain(state)
                    with psycopg.connect(product_dsn,autocommit=True,connect_timeout=10) as db:
                        worked = turn(db,plan,runner,source_dsn,excluded,send,import_candidate)
                except (WindowPaused, ExecutionSlotBusy):
                    pass
                except Exception as error:
                    save(state/'worker-error.json',dict(at=time.time(),error_type=type(error).__name__))
                    if once:
                        raise
                if once:
                    return worked
                stopped.wait(0.2 if worked else 10)
        finally:
            stopped.set()
            pulse.join(timeout=2)
            (state/'heartbeat.json').unlink(missing_ok=True)
            for sig, handler in handlers.items():
                signal.signal(sig,handler)


def main():
    from . import worker
    from .personal_scope import excluded_api_key_ids
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state',type=Path,required=True)
    parser.add_argument('--backend-url',required=True)
    parser.add_argument('--company-api',action='store_true',required=True)
    parser.add_argument('--exclude-api-key-id',type=int,action='append',required=True)
    parser.add_argument('--executor',choices=['pi'],required=True)
    parser.add_argument('--pi-runtime',type=Path,default=Path('/opt/pi'))
    parser.add_argument('--max-requests-per-job',choices=[100],type=int,required=True)
    parser.add_argument('--workers',choices=[1],type=int,required=True)
    parser.add_argument('--schedule-mode',choices=['enabled'],required=True)
    args = parser.parse_args()
    os.umask(0o077)
    def dsn(name):
        filename = os.environ.get(name+'_FILE')
        return worker.private_value(filename) if filename else os.environ.get(name)
    key = os.environ['ZHIYONGLI_WORKER_KEY_FILE']
    state = args.state.resolve()
    runner = ProductionRunner(state,runtime=args.pi_runtime,model_config=os.environ['ZHIYONGLI_MODEL_CONFIG'],
        model_slot=state/'control/model-slot.lock',request_limit=100,enforce_window=True)
    run(runner,dsn('ZHIYONGLI_DB_DSN'),dsn('ZHIYONGLI_SOURCE_DSN'),excluded_api_key_ids(args.exclude_api_key_id),
        lambda:worker.schedule_request(args.backend_url,key),worker.importer(args.backend_url,key),worker.import_candidate)


if __name__ == '__main__':
    main()
