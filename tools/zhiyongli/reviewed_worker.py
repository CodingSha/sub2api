"""唯一 Worker 的登记规则分流。只接受已封口的 v116 周/月作业。"""
from datetime import date, datetime, timedelta
import os
from pathlib import Path
import time
from urllib.error import HTTPError, URLError

from . import reviewed_formal as formal
from .disk_guard import require_space
from .rebuild import candidate_run, collection, production_worker, worktime
from .rebuild.candidate_protocol import VERSION
from .rebuild.execution_window import allowed_at
from .rebuild.inventory import file_fingerprint
from .rebuild.preparation_cadence import due_round
from .rebuild.production_runner import WindowPaused
from .rebuild.replay_scheduler import ExecutionSlotBusy, local_lock
from .rebuild.timeline import digest

RULE = 'reviewed:v116'
SCOPE = worktime.VERSION + ':' + RULE


def period(job, effective_week):
    start = date.fromisoformat(str(job['period_start']))
    end = date.fromisoformat(str(job['period_end']))
    effective = date.fromisoformat(effective_week)
    week = start.weekday() == 0 and end == start + timedelta(days=7)
    month = start.day == 1 and end == (start.replace(day=28) + timedelta(days=4)).replace(day=1)
    ready = worktime.ready_at(start, end) if week or month else None
    if (job['rules_version'] != RULE or job['scope_key'] != SCOPE or effective.weekday() != 0
            or start < effective or job.get('recheck_report_id') is not None
            or not {'week': week, 'month': month}.get(job['period_type'])
            or ready is None or datetime.now(worktime.TZ) < ready):
        raise ValueError('非已生效、已封口的登记周/月作业')
    return str(start), str(end)


def frozen_source(job, root, source_dsn, effective_week, excluded):
    """只认本任务的封口快照，跨任务仅复用正文缓存。"""
    start, end = period(job, effective_week)
    frozen = root/'sources'/str(int(job['id']))
    ready = worktime.ready_at(date.fromisoformat(start), date.fromisoformat(end))
    return collect_period(job, root, frozen, source_dsn, excluded, ready, provisional=False)


def collect_period(job, root, frozen, source_dsn, excluded, ready, *, provisional):
    start, end = str(job['period_start']), str(job['period_end'])
    if not root.is_absolute() or frozen.resolve() != frozen or not root.is_dir():
        raise ValueError('登记规则来源目录不能重定向')
    require_space(root)
    source = frozen/'source'
    if not (source/'latest.json').exists():
        with production_worker.source_connection(source_dsn) as conn:
            production_worker.source_snapshot(conn, source, root/'source-cache', job, excluded)
    snapshot = collection.signed(source, formal.load(source/'latest.json'))
    if (datetime.fromisoformat(snapshot['snapshot_at']) < ready
            or snapshot['since'] != start+'T00:00:00+08:00'
            or sorted(snapshot['excluded_api_key_ids']) != sorted(set(excluded))
            or snapshot['users'] != [dict(id=job['user_id'], email=job['user_email'])]):
        raise ValueError('快照不符合正式封口时间、来源范围或账户身份')
    scope = worktime.contract(start, end)
    origin, timeline = collection.prepare(source, frozen/'indexed', user_id=job['user_id'],
        user_email=job['user_email'], start=start, end=end, excluded_keys=excluded, worktime_scope=scope)
    production_worker.freeze(frozen, origin, timeline, dict(job, worktime_scope=scope), excluded,
                             provisional=provisional)
    if formal.load(frozen/'manifest.json').get('source_complete', True) is not (not provisional):
        raise ValueError('准备来源与正式封口状态不一致')
    return frozen


def state_root(runner):
    root = Path(os.environ['ZHIYONGLI_REVIEWED_STATE_ROOT'])
    if (not root.is_absolute() or root.resolve() != root or not root.is_dir()
            or root.is_relative_to(runner.root) or runner.root.is_relative_to(root)):
        raise ValueError('必须挂载独立于 PMJE 的登记规则状态卷')
    return root


def prepare_registered(plan, source_dsn, runner, excluded):
    """逐人准备 v116 来源，封口前不启动模型，不把准备轮次记为正式作业。"""
    if os.environ.get('ZHIYONGLI_REVIEW_PLAN') != RULE:
        return False
    check_window(runner.root)
    root = state_root(runner)
    effective = date.fromisoformat(os.environ['ZHIYONGLI_PLAN_EFFECTIVE_WEEK'])
    if effective.weekday() or plan['scope_version'] != worktime.VERSION or not excluded:
        raise ValueError('准备范围或生效周不符')
    now = datetime.now(worktime.TZ)
    for kind in ('week', 'month'):
        if not plan[kind+'_start'] or plan['rules_versions'][kind] != RULE:
            continue
        start = date.fromisoformat(plan[kind+'_start'])
        if start < effective or (start.weekday() if kind == 'week' else start.day != 1):
            raise ValueError('登记准备周期未生效或起点错误')
        end = start + timedelta(days=7) if kind == 'week' else (start.replace(day=28)+timedelta(days=4)).replace(day=1)
        ready = worktime.ready_at(start, end)
        number = due_round(kind, start, end, now, worktime=True)
        if not number or not ready or now >= ready:
            continue
        days = worktime.working_dates(start, end)
        if kind == 'week':
            opening = datetime.combine(days[number-1], datetime.min.time(), worktime.TZ).replace(hour=23)
        else:
            saturday = days[-1] - timedelta(days=(days[-1].weekday()-5)%7)
            opening = datetime.combine(max(start, saturday) if number == 1 else days[-1],
                                       datetime.min.time(), worktime.TZ).replace(hour=0 if number == 1 else 23)
        for user in plan['users']:
            folder = root/'preparation'/'v116'/kind/str(start)/f'r{number}'/str(int(user['user_id']))
            if folder.resolve() != folder:
                raise ValueError('准备目录不能重定向')
            done, failure = folder/'finished.json', folder/'failure.json'
            if done.exists() or (failure.exists() and formal.load(failure)['not_before'] > time.time()):
                continue
            check_window(runner.root)
            job = dict(user, period_type=kind, period_start=str(start), period_end=str(end), rules_version=RULE)
            if kind == 'week':
                job['through_date'] = str(days[number-1])
            try:
                collect_period(job, root, folder, source_dsn, excluded, opening, provisional=True)
                formal.save(done, dict(state='source_ready', rules_version=RULE, round=number,
                            manifest_sha256=file_fingerprint(folder/'manifest.json')['sha256']))
            except Exception as error:
                formal.save(failure, dict(error_type=type(error).__name__, not_before=time.time()+86400))
            return True
    return False


def check_window(state):
    if (not allowed_at(datetime.now(worktime.TZ)) or (state/'pause-new-requests').exists()
            or (state/'control/stopping').exists()):
        raise WindowPaused('正常执行窗口关闭或 Worker 已暂停')


def acceptance(run):
    return run/'continued' if (run/'continued/acceptance.json').exists() else run


def evaluate(frozen, folder, runner):
    """在原生产单槽内调用同一候选执行器，不通过重进重置预算。"""
    from . import reviewed_pause
    try:
        return execute(frozen, folder, runner)
    except (WindowPaused, ExecutionSlotBusy):
        raise
    except RuntimeError as error:
        # 仅有原生拒发证据时等待下一窗口；其他故障不自动恢复。
        try:
            reviewed_pause.checkpoint(folder/'run',frozen)
        except (ValueError,KeyError,OSError,TypeError):
            raise error
        raise WindowPaused('窗口已关闭，已核对暂停时的原始账簿') from error


def execute(frozen, folder, runner):
    from .rebuild import candidate_resolution
    from . import reviewed_pause
    run = folder/'run'
    receipt = None
    paused = False
    if run.exists():
        # 续接必须先核清原账簿；已完成的原生包由交付路径重新验证。
        if not (run/'acceptance.json').is_file():
            raise ValueError('已有未完成的评审现场，禁止重新执行')
        receipt = formal.load(acceptance(run)/'acceptance.json')
        paused = receipt['state']=='technical_pending' or (receipt['state']=='needs_review'
                  and (run/'resolution').exists() and not (run/'resolution-result.json').exists())
        if paused and not (run/'assessment/run-state.json').exists():
            raise ValueError('原生执行未完成，请先核验原检查点')
        if not paused and receipt['state'] not in {'sampled_separate_session_model_agreement', 'needs_review'}:
            raise ValueError('没有可接续的原生检查点')
        if not paused and (receipt['state'] != 'needs_review' or (run/'resolution-result.json').exists()):
            return
    preload = Path(__file__).with_name('reviewed_window.cjs')
    node_option = '--require=' + ('"'+str(preload)+'"' if any(c.isspace() for c in str(preload)) else str(preload))
    if (not runner.enforce_window or runner.request_limit != 100 or not preload.is_file()
            or runner.model_slot != runner.root/'control/model-slot.lock'
            or os.environ.get('ZHIYONGLI_REVIEWED_CONTROL_ROOT') != str(runner.root)
            or os.environ.get('NODE_OPTIONS') != node_option):
        raise ValueError('登记规则必须使用原模型锁、100 次预算和逐请求窗口检查')
    check_window(runner.root)
    with local_lock(runner.model_slot) as slot:
        check_window(runner.root)
        if paused:
            receipt = reviewed_pause.resume(run,frozen,runner,slot)
            if receipt is None:
                return
        elif receipt is None:
            if run.exists():
                raise ValueError('等待模型锁期间出现新的评审现场')
            receipt = candidate_run.run(frozen, run, runner.runtime, runner.model_config)
        if receipt['state'] == 'needs_review':
            check_window(runner.root)
            target = run/'resolution'
            if target.exists():
                raise ValueError('已有裁定现场，禁止重复裁定')
            parent, review = (Path(receipt[key]) for key in ('assessment_directory','review_directory'))
            if any(path.resolve().parent != run or formal.load(path/'manifest.json') != formal.load(frozen/'manifest.json')
                   for path in (parent, review)):
                raise ValueError('初评或复核不属于本任务')
            candidate_resolution.prepare(parent, review, target)
            final, ledger = candidate_run.phase(target, 'candidate_resolution_contract.cjs',
                                                runner.runtime, runner.model_config, slot)
            formal.save(run/'resolution-result.json', dict(directory=str(final),
                        cumulative_requests=ledger['cumulative_requests']))


def location(job, root, registry, effective_week):
    start, end = period(job, effective_week)
    rule = formal.registered(registry, RULE)
    if (rule['candidate_version'] != VERSION or
            rule != formal.registration(RULE, Path(__file__).resolve().parents[2])):
        raise ValueError('Worker 与只读登记实现不一致')
    identity = {k: str(job[k]) for k in ('id','user_id','user_email','period_type','period_start',
                                        'period_end','scope_key','rules_version')}
    identity['registration_sha256'] = digest(rule)
    # 同人同周期不能借新作业号取得第二份预算。
    folder = root/'v116'/job['period_type']/start/str(int(job['user_id']))
    if not root.is_absolute() or folder.resolve() != folder or not root.is_dir():
        raise ValueError('登记规则私有状态目录不能重定向')
    return folder, identity


def bind(job, frozen, root, registry, effective_week, excluded):
    folder, identity = location(job, root, registry, effective_week)
    start, end = identity['period_start'], identity['period_end']
    manifest = formal.load(frozen/'manifest.json')
    scope = manifest['period']
    if (not excluded or scope['excluded_service_key_ids'] != sorted(set(excluded))
            or scope['worktime_scope'] != worktime.contract(start, end)
            or scope['start'] != start+'T00:00:00+08:00' or scope['end'] != end+'T00:00:00+08:00'
            or str(job['user_id']) != str(manifest['user_id'])
            or manifest.get('source_complete', True) is not True
            or not isinstance(manifest['records'], list)):
        raise ValueError('作业人员、工作时段、排除范围或封口来源不一致')
    identity['source_sha256'] = file_fingerprint(frozen/'manifest.json')['sha256']
    if folder.exists():
        if formal.load(folder/'identity.json') != identity:
            raise ValueError('登记作业已经绑定其他来源、实现或任务，禁止覆盖')
    else:
        folder.mkdir(parents=True, mode=0o700)
        formal.save(folder/'identity.json', identity)
    return folder


def validated_bundle(job, frozen, folder, root, registry):
    """仅零来源可直接程序完成。非空只能消费本作业已完成的原生执行链。"""
    run = folder/'run'
    manifest = formal.load(frozen/'manifest.json')
    if file_fingerprint(frozen/'manifest.json')['sha256'] != formal.load(folder/'identity.json')['source_sha256']:
        raise ValueError('绑定后的冻结来源已变化')
    if not run.exists() and manifest['records'] == []:
        candidate_run.run(frozen, run, Path('/opt/pi'), Path('/run/zhiyongli-model.json'))
    if not (run/'acceptance.json').is_file() or formal.load(run/'assessment/manifest.json') != manifest:
        raise ValueError('缺少同源原生评审或检查点待恢复，禁止另起执行')
    receipt = formal.load(acceptance(run)/'acceptance.json')
    resolution = None
    if receipt['state'] == 'needs_review':
        resolution = Path(formal.load(run/'resolution-result.json')['directory']).resolve()
        if not resolution.is_relative_to(run.resolve()):
            raise ValueError('裁定必须在当前作业内')
    report = formal.build(acceptance(run), registry=registry, rule_id=RULE, state_root=root,
                          proof_file=folder/'proof.json', resolution_directory=resolution)
    return formal.bundle(report, user_email=job['user_email'])


def transition(db, job, state, phase, message=''):
    row = db.execute('''UPDATE zhiyongli_jobs SET state=%s,phase=%s,completed_units=%s,message=%s,
        total_units=1,updated_at=now() WHERE id=%s AND rules_version=%s AND scope_key=%s
        AND state IN ('queued','running') AND updated_at=%s AND recheck_report_id IS NULL
        RETURNING updated_at''', (state, phase, int(state=='completed'), message, job['id'], RULE,
                                 SCOPE, job['updated_at'])).fetchone()
    if not row:
        raise ValueError('登记任务领取后发生变化，保留原件待核')
    job.update(state=state, phase=phase, updated_at=row[0])


def original_bundle(job, root, registry, effective_week, excluded):
    """重发不依赖来源库、索引或模型。原端点和已核回执由 import_candidate 再核。"""
    folder, identity = location(job, root, registry, effective_week)
    for name in ('identity.json', 'import-input.json', 'import-bundle.json', 'proof.json'):
        path = folder/name
        if path.is_symlink() or not path.is_file():
            raise ValueError('接入检查点缺失或重定向：'+name)
    saved = formal.load(folder/'identity.json')
    source_sha = saved.pop('source_sha256')
    if saved != identity or not isinstance(source_sha, str) or len(source_sha) != 64:
        raise ValueError('接入作业人员、周期或实现已变更')
    intent = formal.load(folder/'import-input.json')
    bundle = formal.load(folder/'import-bundle.json')
    row, = bundle['reports']
    report = row['process_report']
    proof = folder/'proof.json'
    if (intent['job_id'] != job['id'] or intent['bundle_sha256'] != digest(bundle)
            or any(row[k] != identity[k] for k in ('period_type','period_start','period_end','user_email'))
            or not excluded or report['period']['excluded_service_key_ids'] != sorted(set(excluded))
            or report['period']['worktime_scope'] != worktime.contract(identity['period_start'],identity['period_end'])
            or report['rule']['rule_id'] != RULE or report['reviewed_execution'] != dict(
                version=formal.PROOF_VERSION, registration_sha256=identity['registration_sha256'],
                proof_path=proof.relative_to(root).as_posix(), proof_sha256=file_fingerprint(proof)['sha256'])):
        raise ValueError('接入原包、来源范围或证明与登记任务不符')
    return folder, bundle


def deliver(db, job, folder, bundle, send, import_candidate):
    if getattr(send, 'draft_only', False):
        raise ValueError('登记周/月作业不能以草稿接入冒充完成')
    transition(db, job, 'running', 'importing')
    receipt = import_candidate(folder, job, bundle, send)
    transition(db, job, 'completed', 'done')
    return receipt


def collection_identity(job, root, registry, effective, excluded):
    folder, identity = location(job, root, registry, effective)
    scope = worktime.contract(identity['period_start'], identity['period_end'])
    return folder, dict(identity=digest(identity), worktime=digest(scope), excluded=sorted(set(excluded)))


def run_registered(db, source_dsn, runner, excluded, send, import_candidate):
    """供唯一常驻循环调用；未显式选择 v116 时不打开来源或领取任务。"""
    selected = os.environ.get('ZHIYONGLI_REVIEW_PLAN')
    if selected != RULE:
        return False
    effective = os.environ['ZHIYONGLI_PLAN_EFFECTIVE_WEEK']
    registry = Path(os.environ['ZHIYONGLI_REVIEWED_RULE_REGISTRY'])
    root = state_root(runner)
    check_window(runner.root)

    def process(job):
        check_window(runner.root)
        retry = root/'import-retries'/f"{job['id']}.json"
        collection_failure = root/'collection-errors'/f"{job['id']}.json"
        sending = False
        try:
            retrying = retry.exists()
            previous = formal.load(retry) if retrying else dict(attempts=0, not_before=0)
            manual = job['phase'] == 'resume_requested'
            # 管理员恢复后若在取数时重启，仍须核对同一失败记录。导入重试只认原包。
            resume_collection = (not retrying and job['phase'] != 'importing'
                                 and (collection_failure.exists() or collection_failure.is_symlink()))
            if resume_collection:
                folder, expected = collection_identity(job, root, registry, effective, excluded)
                if (job['phase'] not in ('resume_requested', 'collecting') or folder.exists()
                        or collection_failure.resolve() != collection_failure or not collection_failure.is_file()
                        or formal.load(collection_failure) != expected):
                    raise ValueError('取数失败记录与当前任务不符或已有评审现场')
            if not manual and previous['attempts'] >= 3:
                raise ValueError('同包自动接入次数用尽')
            if not manual and previous['not_before'] > time.time():
                return False
            if job['phase'] == 'importing' or retrying or (manual and not resume_collection):
                folder, bundle = original_bundle(job, root, registry, effective, excluded)
            else:
                transition(db, job, 'running', 'collecting')
                try:
                    frozen = frozen_source(job, root, source_dsn, effective, excluded)
                except Exception:
                    if not resume_collection and collection_failure.resolve() == collection_failure:
                        folder, expected = collection_identity(job, root, registry, effective, excluded)
                        if not folder.exists() and not collection_failure.exists():
                            formal.save(collection_failure, expected)
                    raise
                if resume_collection:
                    collection_failure.unlink()
                folder = bind(job, frozen, root, registry, effective, excluded)
                if formal.load(frozen/'manifest.json')['records']:
                    transition(db, job, 'running', 'evaluating')
                    evaluate(frozen, folder, runner)
                bundle = validated_bundle(job, frozen, folder, root, registry)
            check_window(runner.root)
            sending = True
            deliver(db, job, folder, bundle, send, import_candidate)
        except (WindowPaused, ExecutionSlotBusy):
            raise
        except Exception as error:
            retryable = (isinstance(error, (URLError, TimeoutError, ConnectionError))
                         and (not isinstance(error, HTTPError) or 500 <= error.code < 600))
            if sending and job['phase'] == 'importing' and retryable:
                attempts = previous['attempts'] + 1
                formal.save(retry, dict(attempts=attempts, not_before=time.time()+30*attempts))
                if attempts < 3 and (not manual or resume_collection):
                    return True
            transition(db, job, 'failed', 'execution_failed',
                       '登记规则执行异常，已保留原检查点：'+type(error).__name__)
        return True

    return tick(db, selected=selected, effective_week=effective, process=process)


def tick(db, *, selected, effective_week, process):
    """由单槽循环在正常窗口内调用。锁内重读，不自动重发失败或复评作业。"""
    if selected != RULE:
        return False
    from psycopg.rows import dict_row
    if not db.autocommit:
        raise ValueError('不能跨评审过程持有数据库事务')
    due = """j.rules_version=%s AND j.scope_key=%s AND j.period_start >= %s::date
             AND j.state IN ('queued','running') AND j.recheck_report_id IS NULL"""
    args = (RULE, SCOPE, effective_week)
    ids = db.execute('SELECT j.id FROM zhiyongli_jobs j WHERE '+due+
                     " ORDER BY CASE WHEN j.period_type='week' THEN 0 ELSE 1 END,j.period_start,j.id", args).fetchall()
    for (jid,) in ids:
        if not db.execute('SELECT pg_try_advisory_lock(245,%s::int)', (jid,)).fetchone()[0]:
            continue
        try:
            job = db.cursor(row_factory=dict_row).execute('''SELECT j.*,u.email AS user_email
                FROM zhiyongli_jobs j JOIN users u ON u.id=j.user_id WHERE '''+due+' AND j.id=%s',
                (*args, jid)).fetchone()
            if not job:
                continue
            if process(job) is not False:
                return True
        finally:
            db.execute('SELECT pg_advisory_unlock(245,%s::int)', (jid,))
    return False
