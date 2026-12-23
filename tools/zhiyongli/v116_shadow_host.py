"""在隔离 Linux 容器中执行 v116 影子作业，不连接生产 Docker。"""
import argparse
import hashlib
import json
import os
import plistlib
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tools.zhiyongli.rebuild.inventory import save
from tools.zhiyongli.rebuild.replay_scheduler import local_lock
from tools.zhiyongli.rebuild.execution_window import allowed_at
from tools.zhiyongli.rebuild.preparation_cadence import due_round
from tools.zhiyongli.rebuild.worktime import TZ, VERSION as WORKTIME_VERSION, ready_at
from tools.zhiyongli.v116_shadow_cohort import prior_jobs


DEFAULT_ROOT = Path("/Volumes/Gary SSD 1T/CodexWork/private/zhiyongli/review-validation-20261206")
DEFAULT_REPO = Path("/Users/garysmini/.codex/worktrees/zhiyongli-review-validation/sub2api")
DEFAULT_LIMA = Path("/Volumes/Gary SSD 1T/CodexWork/scratch/zhiyongli-production-readiness-20261129/runtimes/lima/bin/limactl")
IMAGE = "sha256:49a419512d23d7866cdc5356074f08e24a5242e355e170a9946efe4c6172ae37"
DOCKER = ["sudo", "docker", "--host", "unix:///run/zhiyongli-candidate-docker/docker.sock"]


def daytime_ticket(ticket, now):
    """白天授权只认明确单份、原来源及原100次，不从普通票据推导。"""
    if ticket.get('scope') != 'v116-daytime-once':
        return False
    start, end = (datetime.fromisoformat(ticket[key]) for key in ('start', 'end'))
    expected = DEFAULT_ROOT/'linux-state/runs'/('job-'+str(ticket['job'])+'-v116-repaired-h')
    if (ticket.get('daytime_version') != 1 or ticket.get('max_requests') != 100
            or ticket.get('resource_policy') != 'normal-config-no-local-idle-gate'
            or ticket.get('terminal_preparation_failures_allowed') is not True
            or ticket.get('output_root') != str(expected)
            or not re.fullmatch('[0-9a-f]{64}', ticket.get('source_case_id', ''))
            or not str(ticket.get('frozen_manifest', '')).startswith(str(DEFAULT_ROOT/'candidate-validation')+'/')
            or not timedelta(0) < end-start <= timedelta(hours=12)
            or not start <= now < end):
        raise ValueError('单次白天许可无效或已到期')
    return True


def check_first_job(ticket, queue_bytes, row, now):
    start, end = (datetime.fromisoformat(ticket[key]) for key in ('start', 'end'))
    daytime = daytime_ticket(ticket, now)
    if not start <= now < end - timedelta(hours=1) or not (allowed_at(now) or daytime):
        raise ValueError('不在单次领取窗口')
    if (ticket['queue_sha256'] != hashlib.sha256(queue_bytes).hexdigest()
            or ticket['job'] != row['job'] or ticket['source_sha256'] != row['source_manifest_sha256']
            or row['records'] <= 0 or row['historical_research_requests'] != 0 or row['historical_segments']):
        raise ValueError('单次任务与非空未用来源不符')
    if daytime and (ticket['source_case_id'] != row['source_case_id']
                    or ticket['frozen_manifest'] != str(Path(row['frozen_source'])/'manifest.json')):
        raise ValueError('白天许可未绑定原冻结来源')


def check_checkout(repo, root, queue, ticket):
    """精确绑定 SSD 上的干净提交，不能借用旧队列或旧宿主工作树。"""
    commit = ticket.get('source_commit', '')
    if (not repo.is_relative_to(root/'cache') or not re.fullmatch('[0-9a-f]{40}', commit)
            or queue.get('source_commit') != commit or queue.get('first_model_job') != ticket['job']
            or Path(queue['runtime_source_root']).resolve() != repo
            or Path(__file__).resolve().parents[2] != repo):
        raise ValueError('单次任务未绑定指定候选提交')
    head = subprocess.check_output(['git', '-C', str(repo), 'rev-parse', 'HEAD'], text=True).strip()
    status = subprocess.check_output(['git', '-C', str(repo), 'status', '--porcelain'], text=True)
    if head != commit or status:
        raise ValueError('单次任务的候选提交已变化或工作树不干净')


def legacy_source_mount(root, frozen, manifest):
    """为已冻结的 cohort 路径提供只读别名，不修改清单或基础库。"""
    suffix = Path('candidate-validation/production-shadow-20261206/cohort107')
    cohort = root/suffix
    if frozen.parent != cohort/'periods':
        return []
    alias = DEFAULT_REPO/'.codex/private'/suffix
    legacy_timeline = alias/'periods'/frozen.name/'timeline.sqlite'
    if Path(manifest['timeline']) != legacy_timeline:
        return []
    if (alias.resolve(strict=True) != cohort.resolve(strict=True)
            or legacy_timeline.resolve(strict=True) != (frozen/'timeline.sqlite').resolve(strict=True)):
        raise ValueError('冻结来源的旧路径未只读映射到指定 SSD')
    return ['--mount', f'type=bind,src={cohort},dst={alias},readonly']


def check_observation(ticket, queue_bytes, row, observation, now):
    check_first_job(ticket, queue_bytes, row, now)
    start = datetime.fromisoformat(ticket['start'])
    observed = datetime.fromisoformat(observation['sampled_at'])
    if observed < start or not timedelta(0) <= now-observed <= timedelta(minutes=5):
        raise ValueError('生产观察已过期或时间不符')
    total = observation.get('participants')
    local = now.astimezone(TZ)
    week = local.date() - timedelta(days=local.weekday())
    end = week + timedelta(days=7)
    ready = ready_at(week, end)
    sampled = observed.astimezone(TZ)
    if ready is None:
        raise ValueError('生产本周无可核对的正式交付范围')
    if local >= ready:
        # 最后工作日23点后不再排准备轮；必须实查正式周评与发布人数。
        if sampled < ready:
            raise ValueError('封口前的观察不能证明正式周评完成')
        completed = [observation.get('formal_week_completed'), observation.get('formal_week_published')]
    else:
        required = due_round('week', week, end, local, worktime=True)
        if not required or due_round('week', week, end, sampled, worktime=True) != required:
            raise ValueError('生产观察未覆盖当前准备轮次')
        completed = [observation.get(f'round{required}_completed')]
    daytime = daytime_ticket(ticket, now)
    if daytime:
        pending = observation.get('pending_preparations')
        if (type(pending) is not int or pending < 0
                or observation.get('terminal_preparation_failures') != pending
                or observation.get('nonterminal_pending_preparations') != 0):
            raise ValueError('未完成生产准备并非已核清的终态失败')
    if (observation.get('week_start') != week.isoformat()
            or observation.get('scope_version') != WORKTIME_VERSION
            or observation.get('worker_healthy') is not True or observation.get('schedule') != 'ready'
            or type(total) is not int or total <= 0 or (not daytime and any(type(n) is not int or n != total for n in completed))
            or any(type(observation.get(key)) is not int or observation[key] != 0
                   for key in (('running_jobs', 'queued_jobs', 'retryable_jobs', 'active_model_requests') if daytime else
                               ('pending_preparations', 'running_jobs', 'queued_jobs', 'retryable_jobs', 'active_model_requests')))):
        raise ValueError('生产尚未完成或缺少无竞争证明')
    return observed, total


def can_supersede_ticket(reserved, replacement, job):
    """只允许新绑定明确替代同一作业的未领取旧票据。"""
    if replacement is None:
        return False
    try:
        value = json.loads(replacement.read_text())
        superseded = {value.get('supersedes_ticket_sha256')}
        if value.get('scope') == 'v116-daytime-once':
            previous = json.loads(reserved.read_text())
            if previous.get('source_sha256') != value.get('source_sha256'):
                return False
            superseded.update(value.get('supersedes_unclaimed_ticket_sha256s', []))
        if (value.get('job') != job
                or hashlib.sha256(reserved.read_bytes()).hexdigest() not in superseded
                or reserved.with_suffix('.claimed').exists()
                or replacement.resolve() == reserved.resolve()):
            return False
        return True
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return False


def claim_first_job(path, ticket, queue_bytes, row, observation, now):
    observed, total = check_observation(ticket, queue_bytes, row, observation, now)
    with path.with_suffix('.claimed').open('x') as claim:
        json.dump(dict(job=row['job'], started_at=now.timestamp(), queue_sha256=ticket['queue_sha256'],
                       observed_at=observed.isoformat(), participants=total), claim)


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("job")
    parser.add_argument("--queue", type=Path, required=True)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--repo", type=Path, default=DEFAULT_REPO)
    parser.add_argument("--lima", type=Path, default=DEFAULT_LIMA)
    parser.add_argument("--variant", default="repaired-h", choices=("repaired-b", "repaired-c", "repaired-d", "repaired-e", "repaired-f", "repaired-g", "repaired-h"))
    parser.add_argument("--resume-parent", type=Path)
    parser.add_argument("--resume-review", type=Path)
    parser.add_argument("--resume-case", type=Path)
    parser.add_argument('--resolve-conflicts',action='store_true')
    parser.add_argument('--preflight-only', action='store_true', help='断网检查，不领取作业或加载模型凭据')
    parser.add_argument('--first-job-ticket', type=Path, help='限定单次领取窗口、队列和来源，完成后独立核验')
    parser.add_argument('--production-observation', type=Path, help='单次领取前五分钟内的只读生产观察')
    args = parser.parse_args()
    if not args.job.isdigit():
        raise ValueError("必须提供已冻结的数字作业编号")
    root = args.root.resolve()
    repo = args.repo.resolve()
    queue_path = args.queue.resolve()
    candidate_state = Path("/Users/garysmini/.codex/private/zhiyongli-candidate-linux-20261206")
    candidate_secrets = Path("/Users/garysmini/.codex/private/zhiyongli-validation-secrets-20261206")
    queue_bytes = queue_path.read_bytes()
    queue = json.loads(queue_bytes)
    row = next((item for item in queue["rows"] if item["job"] == args.job), None)
    if row is None:
        raise ValueError("作业不在当前 v116 队列中")
    replacement_ticket = json.loads(args.first_job_ticket.read_text()) if args.first_job_ticket else None
    if not args.preflight_only:
        for reserved in (root/'receipts').glob('h-first-*.json'):
            if (json.loads(reserved.read_text()).get('job') == args.job
                    and reserved != args.first_job_ticket
                    and not can_supersede_ticket(reserved, args.first_job_ticket, args.job)):
                parser.error('已预留首件不允许无票、换票或批量启动')
    if (not args.preflight_only and queue.get('source_commit')
            and queue.get('first_model_job') == args.job and not args.first_job_ticket):
        parser.error('绑定提交的首件必须用单次票据及现查生产观察')
    if args.first_job_ticket:
        if (args.preflight_only or args.resume_case or args.resume_parent or args.resume_review
                or root != DEFAULT_ROOT or args.lima != DEFAULT_LIMA
                or args.variant != 'repaired-h' or not args.resolve_conflicts
                or args.first_job_ticket.resolve().parent != root/'receipts'
                or not args.preflight_only and (not args.production_observation or args.production_observation.resolve().parent != root/'receipts')):
            parser.error('单次任务仅允许指定隔离环境、核准的检查点和按需裁定')
        ticket = replacement_ticket
        check_first_job(ticket, queue_bytes, row, datetime.now(timezone.utc))
        check_checkout(repo, root, queue, ticket)
    if not args.preflight_only and not (allowed_at(datetime.now(timezone.utc))
            or args.first_job_ticket and daytime_ticket(ticket, datetime.now(timezone.utc))):
        raise ValueError('当前不在模型执行窗口')
    volume = plistlib.loads(subprocess.check_output(["diskutil", "info", "-plist", "/Volumes/Gary SSD 1T"]))
    if volume.get("VolumeUUID", "").upper() != "D5E8BEBA-511B-4B30-855E-2A2BD54A30B2" or not os.access(root, os.W_OK):
        raise ValueError("指定 SSD 未挂载或不可写")
    suffix = "v116-" + args.variant
    output = root / "linux-state/runs" / ("job-" + args.job + "-" + suffix)
    if output.exists():
        raise ValueError("输出目录已存在，禁止覆盖或重跑")
    frozen = Path(row["frozen_source"])
    name = "zhiyongli-candidate-" + args.job + "-" + suffix
    state_root = root / "linux-state"
    env = dict(
        os.environ,
        LIMA_HOME="/Volumes/Gary SSD 1T/CodexWork/scratch/zy-lima-1129",
        TMPDIR=str(root / "tmp/host"),
        SQLITE_TMPDIR=str(root / "tmp/host"),
        XDG_CACHE_HOME=str(root / "cache"),
        PYTHONPYCACHEPREFIX=str(root / "cache/python"),
    )
    prefix = [str(args.lima), "shell", "z", "--"]
    if not args.preflight_only:
        proof = json.loads((root / "receipts/local-review-key-production-exclusion-v69.json").read_text())
        if proof.get("transaction_read_only") != "on" or not proof.get("matched_key_excluded"):
            raise ValueError("缺少生产排除证明")
        config_check = "import hashlib,json;from pathlib import Path;c=Path('/run/zhiyongli-candidate-secrets/model.json');k=Path('/run/zhiyongli-candidate-secrets/model.key');print(json.dumps(dict(config_sha256=hashlib.sha256(c.read_bytes()).hexdigest(),key_md5=hashlib.md5(k.read_text().strip().encode()).hexdigest())))"
        current = json.loads(subprocess.check_output(prefix + ["sudo", "python3", "-B", "-c", config_check], env=env, text=True))
        if current["config_sha256"] != proof["local_config_sha256"] or current["key_md5"] != proof["local_key_md5"]:
            raise ValueError("模型配置不是已登记的隔离配置")
    preload = repo/'tools/zhiyongli/v116_window.cjs'
    command = prefix + DOCKER + [
        "run", *(['--rm'] if args.preflight_only else ['--name', name]),
        "--label", "zhiyongli.candidate-model=true", "--platform", "linux/amd64",
        "--network", "none" if args.preflight_only else "host", "--entrypoint", "python3", "--user", "1000:1000", "--cpus", "1", "--memory", "2g",
        "--memory-swap", "2g", "--pids-limit", "48", "--read-only", "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges", "--tmpfs", "/tmp:rw,nosuid,nodev,size=134217728",
        "--env", "PYTHONDONTWRITEBYTECODE=1", "--env", "PYTHONPATH=" + str(repo),
        "--env", 'NODE_OPTIONS=--require="'+str(preload)+'"',
        "--env", 'V116_STATE_ROOT='+str(state_root),
        "--env", "TMPDIR=" + str(root / "tmp/container"), "--env", "SQLITE_TMPDIR=" + str(root / "tmp/container"),
        "--env", "XDG_CACHE_HOME=" + str(root / "cache"), "--workdir", str(repo),
        # Docker daemon 在 Lima 虚机内运行，必须传入 daemon 可见的真实挂载路径；
        # /run 下的兼容符号链接只对 shell 可见，不能作为 bind source。
        "--mount", "type=bind,src=" + str(root) + ",dst=" + str(root) + ",readonly",
        "--mount", "type=bind,src=" + str(candidate_state) + ",dst=/Users/garysmini/.codex/private/zhiyongli-candidate-linux-20261206,readonly",
        "--mount", "type=bind,src=" + str(repo) + ",dst=" + str(repo) + ",readonly",
        "--mount", "type=bind,src=" + str(root / "tmp/container") + ",dst=" + str(root / "tmp/container"),
    ]
    command.extend(legacy_source_mount(root, frozen, json.loads((frozen/'manifest.json').read_text())))
    if args.first_job_ticket and daytime_ticket(ticket, datetime.now(timezone.utc)):
        command.extend(['--env', 'V116_DAYTIME_TICKET='+str(args.first_job_ticket.resolve())])
    if not args.preflight_only:
        command.extend([
            "--mount", "type=bind,src=" + str(root / "cache") + ",dst=" + str(root / "cache"),
            "--mount", "type=bind,src=" + str(root / "linux-state/runs") + ",dst=" + str(root / "linux-state/runs"),
            "--mount", "type=bind,src=" + str(candidate_secrets / "model.json") + ",dst=/run/zhiyongli-model.json,readonly",
            "--mount", "type=bind,src=" + str(candidate_secrets / "model.key") + ",dst=/run/zhiyongli-model.key,readonly",
        ])
    command.extend([
        IMAGE, "-B", str(repo / "tools/zhiyongli/worker.py"), "--v116-shadow", "--queue", str(queue_path),
        "--frozen", str(frozen), "--output", str(output), "--runtime", "/opt/pi", "--model-config", "/run/zhiyongli-model.json",
    ])
    if bool(args.resume_parent) != bool(args.resume_review):
        raise ValueError("续接复核须同时提供原评估目录和检查点，初评续接只提供一个检查点")
    if args.resume_case and (args.resume_parent or args.resume_review):
        raise ValueError("初评续接不能与复核续接参数同时使用")
    if args.resume_parent:
        command.extend(["--resume-parent", str(args.resume_parent), "--resume-review", str(args.resume_review)])
    if args.resume_case:
        command.extend(["--resume-case", str(args.resume_case)])
    if args.resolve_conflicts:
        command.append('--resolve-conflicts')
    (root / "tmp/container").mkdir(parents=True, exist_ok=True, mode=0o700)
    note = state_root / ("runner-" + args.job + "-" + suffix + ".json")
    started = time.time()
    with local_lock(root / "candidate-validation/candidate-model-slot.lock") as slot:
        if not args.resume_case and not args.resume_review and args.job in prior_jobs(state_root/'runs', [row]):
            raise ValueError('该作业已有 v116 记录，不能更换目录重置预算')
        active = subprocess.check_output(prefix + DOCKER + ["ps", "--filter", "label=zhiyongli.candidate-model=true", "--format", "{{.Names}}"], env=env, text=True)
        if active.strip():
            raise ValueError("已有隔离候选模型容器活动")
        if note.exists():
            raise ValueError('已有启动回执，禁止覆盖或重复领取')
        existing = subprocess.check_output(
            prefix + DOCKER + ["ps", "-aq", "--filter", "name=^/" + name + "$"], env=env, text=True
        ).strip()
        if existing:
            raise ValueError('同名容器存在，保留现场并核账')
        if args.preflight_only:
            subprocess.run(command + ['--preflight-only'], env=env, check=True)
            return
        if args.first_job_ticket:
            check_checkout(repo, root, queue, ticket)
            if (any(state_root.glob(f"runner-{args.job}-*.json"))
                    or any((state_root/'runs').glob(f"job-{args.job}-*"))):
                raise ValueError('该首件已有执行现场，禁止重开')
            verification = args.first_job_ticket.with_suffix('.verification')
            if verification.exists():
                raise ValueError('已有核验目录')
            now = datetime.now(timezone.utc)
            observation = json.loads(args.production_observation.read_text())
            claim_first_job(args.first_job_ticket, ticket, queue_path.read_bytes(), row, observation, now)
        save(note, {"version": queue["version"], "state": "started", "container": name, "image": IMAGE, "output": str(output), "started_at": started, "production_touched": False})
        log_path = state_root / ("runner-" + args.job + "-" + suffix + ".log")
        retry = 1
        while log_path.exists():
            log_path = state_root / ("runner-" + args.job + "-" + suffix + ".retry-" + str(retry) + ".log")
            retry += 1
        with log_path.open("x") as log:
            process = subprocess.Popen(command, env=env, stdout=log, stderr=subprocess.STDOUT, pass_fds=(slot.fileno(),))
            code = process.wait()
        inspected = json.loads(subprocess.check_output(prefix + DOCKER + ['inspect',name], env=env, text=True))[0]
        limits = {k:inspected['HostConfig'][k] for k in ('NanoCpus','Memory','MemorySwap','PidsLimit','ReadonlyRootfs')}
        limits['User'] = inspected['Config']['User']
        result = {"version": queue["version"], "state": "exited", "exit_code": code, "container": name, "image": IMAGE, "output": str(output), "elapsed_seconds": round(time.time() - started, 3), "container_state": inspected['State'], "production_touched": False,
                  'started_at':started,'finished_at':time.time(),'limits':limits,'production_import_allowed':False}
        save(note, result)
        print(json.dumps(result, ensure_ascii=False))
        if code:
            raise SystemExit(code)
    if args.first_job_ticket:
        from tools.zhiyongli.v116_integration import verify_nonempty
        checked = verify_nonempty(queue, output, verification, root)
        print(json.dumps({key: checked[key] for key in ('cumulative_requests', 'resolution', 'python_verification', 'go_verification')}))


if __name__ == "__main__":
    main()
