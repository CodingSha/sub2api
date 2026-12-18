"""执行指定 v116 队列中的一个隔离影子作业。

队列、冻结来源和运行时快照均由调用方显式传入；默认不允许把历史队列
或生产路径当成当前候选的证据。
"""
import argparse
import json
import os
import shutil
import sys
import time
from pathlib import Path


def sha256(path):
    import hashlib

    value = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(block)
    return value.hexdigest()


def load(path):
    return json.loads(Path(path).read_text())


def runtime_files(runtime):
    # 与 exposure.cjs 的 prepare 同步；加载冻结执行器前不能导入工作树的 rebuild。
    source = Path(runtime) / 'tools/zhiyongli/rebuild'
    files = {p.name: sha256(p) for p in source.iterdir() if p.suffix in {'.py', '.cjs', '.mjs'}}
    files.update({'../plan/'+p.name: sha256(p) for p in (source.parent/'plan').glob('*.py')
                  if not p.name.startswith('test_')})
    return files


def scheduled_source(job, manifest, rule):
    from tools.zhiyongli.rebuild.worktime import VERSION, contract
    period = manifest['period']
    start, end = job['period_start'], job['period_end']
    if (rule != 'reviewed:v116' or job['rules_version'] != rule or job['scope_key'] != VERSION+':'+rule
            or job['state'] != 'queued' or job.get('recheck_report_id') is not None
            or str(job['user_id']) != str(manifest['user_id']) or job['period_type'] != 'week'
            or period['start'] != start+'T00:00:00+08:00' or period['end'] != end+'T00:00:00+08:00'
            or period['worktime_scope'] != contract(start, end) or not manifest.get('source_complete', True)):
        raise ValueError('调度作业与冻结人员、规则或工作时段不符')


def save(path, value):
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = target.with_name("." + target.name + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n")
    os.chmod(temporary, 0o600)
    os.replace(temporary, target)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--queue", type=Path, required=True)
    parser.add_argument("--frozen", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--runtime", type=Path, default=Path("/opt/pi"))
    parser.add_argument("--model-config", type=Path, default=Path("/run/zhiyongli-model.json"))
    parser.add_argument("--preflight-only", action="store_true")
    parser.add_argument('--scheduled-job', type=Path, help='隔离调度交接，仅限断网零来源验证')
    parser.add_argument('--resolve-conflicts',action='store_true')
    parser.add_argument("--resume-parent", type=Path)
    parser.add_argument("--resume-review", type=Path)
    parser.add_argument("--resume-case", type=Path)
    args = parser.parse_args()
    os.umask(0o077)

    queue = load(args.queue)
    runtime = Path(queue["runtime_source_root"])
    sys.path.insert(0, str(runtime))
    from tools.zhiyongli.rebuild import candidate_protocol as protocol
    from tools.zhiyongli.rebuild import candidate_run
    from tools.zhiyongli.rebuild.inventory import file_fingerprint

    if protocol.VERSION != queue["version"]:
        raise ValueError("候选协议版本与队列不一致")
    if not Path(candidate_run.__file__).resolve().is_relative_to(runtime.resolve()):
        raise ValueError("影子执行器未使用队列登记的运行时快照")
    if {
        name: file_fingerprint(runtime / "tools/zhiyongli/rebuild" / name)["sha256"]
        for name in queue["code"]
    } != queue["code"]:
        raise ValueError("评分运行时快照指纹不一致")
    if {
        name: file_fingerprint(runtime / "tools/zhiyongli/plan" / name)["sha256"]
        for name in queue["plan_files"]
    } != queue["plan_files"]:
        raise ValueError("方案运行时快照指纹不一致")
    if {
        name: file_fingerprint(runtime / "tools/zhiyongli" / name)["sha256"]
        for name in queue["helper_files"]
    } != queue["helper_files"]:
        raise ValueError("辅助实现指纹不一致")

    manifest = protocol.load(args.frozen / "manifest.json")
    row = next((item for item in queue["rows"] if item["source_case_id"] == manifest["case_id"]), None)
    if row is None or Path(row["frozen_source"]).resolve() != args.frozen.resolve():
        raise ValueError("冻结来源不在当前队列中")
    if sha256(args.frozen / "manifest.json") != row["source_manifest_sha256"]:
        raise ValueError("冻结来源清单摘要不一致")
    if args.output.exists():
        raise ValueError("输出目录已存在，禁止覆盖或重跑")
    if args.output.resolve() == args.frozen.resolve() or args.output.resolve() in args.frozen.resolve().parents:
        raise ValueError("输出不能覆盖冻结来源")

    cgroup = Path("/sys/fs/cgroup")
    if cgroup.exists():
        if os.getuid() != 1000 or os.getgid() != 1000:
            raise ValueError("影子作业UID/GID不符合合同")
        if (cgroup / "cpu.max").read_text().strip() != "100000 100000":
            raise ValueError("CPU合同不符合1核")
        if int((cgroup / "memory.max").read_text()) != 2147483648:
            raise ValueError("内存合同不符合2GiB")
        if int((cgroup / "pids.max").read_text()) != 48:
            raise ValueError("PID合同不符合48")

    if len(manifest['records']) != row['records']:
        raise ValueError('冻结记录数不符')
    if args.scheduled_job:
        if (manifest['records'] or args.preflight_only or args.resume_case or args.resume_review
                or args.resume_parent or args.resolve_conflicts or args.model_config.exists()):
            raise ValueError('日间调度验收禁止模型、续跑和非空来源')
        job = load(args.scheduled_job)
        scheduled_source(job, manifest, 'reviewed:v116')
    if row.get('incremental'):
        from tools.zhiyongli.v116_capacity_run import replay_month
        incremental = replay_month(manifest)
    else:
        incremental = None
    if args.preflight_only:
        # 旧路径可能只在宿主可见。用冻结执行器在容器内验证证据，不输出原文。
        import hashlib
        import tempfile
        import zlib
        from tools.zhiyongli.rebuild.evidence import Evidence
        with tempfile.TemporaryDirectory(dir=os.environ['TMPDIR']) as temp:
            case = Path(temp)
            shutil.copyfile(args.frozen/'manifest.json', case/'manifest.json')
            protocol.initialize(case)
            evidence = Evidence(case)
            try:
                for item in manifest['records']:
                    event = evidence._row(item['event_id'])
                    body = evidence.db.execute('SELECT compressed FROM bodies WHERE sha256=?',
                                               (event['body_sha256'],)).fetchone()
                    if not body or hashlib.sha256(zlib.decompress(body[0])).hexdigest() != item['body_sha256']:
                        raise ValueError('原文与冻结来源摘要不符')
            finally:
                evidence.close()
        if args.resume_case:
            import subprocess
            previous = args.resume_case.resolve()
            if (load(previous/'manifest.json') != manifest or
                    load(previous/'implementation-manifest.json')['files'] != runtime_files(runtime)):
                raise ValueError('续接来源或执行快照不符')
            from tools.zhiyongli.rebuild.execution import stage_boundary
            stage_boundary(previous,load(previous/'run-state.json'))
            ledger = candidate_run.audit(previous,persist=False)
            if ledger['cumulative_requests'] != 29 or ledger['issues'] or ledger['unknown_requests'] or ledger['known_failures']:
                raise ValueError('原请求账簿不满足续接条件')
            with tempfile.TemporaryDirectory(dir=os.environ['TMPDIR']) as tmp:
                target = Path(tmp)/'assessment'
                candidate_run.recover(previous,target,1,preserve_implementation=True)
                source = previous/'implementation/tools/zhiyongli/rebuild'
                config = Path(tmp)/'offline.json'
                save(config,dict(model='deepseek-v4.1-flash-local',base_url='https://ai.apsatcom.com',timeout_seconds=30))
                # 不挂任何凭据且断网，在初始化预算和业务阶段之后、读取 SDK 时止步。
                proc = subprocess.run(['node',str(source/'pi_probe.mjs'),'--contract',str(source/'candidate_contract.cjs'),
                    '--runtime',str(Path(tmp)/'offline-no-sdk'),'--output',str(target),'--model-config',str(config)],
                    capture_output=True,timeout=90,env=dict(os.environ,ZHIYONGLI_REBUILD_PYTHON=sys.executable))
                state = load(target/'run-state.json')
                if (not proc.returncode or state['resume_requests'] != 29 or state['request_limit'] != 100
                        or state['requests'] or state['business_stage']['name'] != 'task_grades' or state['inherited_tool_errors'] != 2
                        or 'offline-no-sdk' not in load(target/'failure.json')['message']
                        or sha256(target/'candidate-selection.json') != sha256(previous/'candidate-selection.json')):
                    raise ValueError('隔离续接预检未到达预期边界')
                print(json.dumps(dict(resume_requests=state['resume_requests'],request_limit=state['request_limit'],
                    inherited_tool_errors=state['inherited_tool_errors'],stage=state['business_stage']['name'],requests=state['requests'])))
        print(json.dumps({
            "state": "v116_shadow_entry_verified",
            "job": row["job"],
            "records": row["records"],
            "verified_bodies": len(manifest['records']),
            "version": queue["version"],
            "runtime_source_root": str(runtime),
            "new_model_requests": 0,
            'incremental': incremental,
            "production_touched": False,
        }, ensure_ascii=False))
        return

    if bool(args.resume_parent) != bool(args.resume_review):
        raise ValueError("续接复核须同时提供原评估目录和检查点，初评续接只提供一个检查点")
    if args.resume_case and (args.resume_parent or args.resume_review):
        raise ValueError("初评续接不能与复核续接参数同时使用")

    def preserve_assessment():
        if not args.resume_parent or not args.output.exists():
            return
        assessment = args.output / "assessment"
        if not assessment.exists():
            shutil.copytree(args.resume_parent, assessment)

    started = time.monotonic()
    if args.resume_case or args.resume_review:
        previous = (args.resume_case or args.resume_review).resolve()
        if (load(previous / 'manifest.json') != manifest or
                load(previous / 'implementation-manifest.json')['files'] != runtime_files(runtime)):
            raise ValueError('拒绝跨来源或跨实现续跑')
        phase = 'candidate_assessment' if args.resume_case else 'candidate_independent_review'
        if load(previous / 'run-state.json')['phase'] != phase:
            raise ValueError('续接阶段不符')
    if args.resume_case:
        result = candidate_run.continue_case(previous, args.output, args.runtime, args.model_config)
    elif args.resume_review:
        parent = args.resume_parent.resolve()
        previous_review = args.resume_review.resolve()
        if not parent.is_dir() or not previous_review.is_dir():
            raise ValueError("续接来源目录不存在")
        if load(parent / "manifest.json").get("case_id") != manifest.get("case_id"):
            raise ValueError("续接评估目录与当前冻结来源不一致")
        try:
            result = candidate_run.continue_review(previous_review, args.output, args.runtime, args.model_config)
        except Exception as error:
            preserve_assessment()
            from tools.zhiyongli.rebuild.candidate_faults import classify
            summary = candidate_run.execution_summary(args.output)
            save(args.output / "acceptance.json", {
                "version": queue["version"],
                "state": "technical_pending",
                "error_type": type(error).__name__,
                "failure": classify(error, execution_segments=summary["execution_segments"]),
                **summary,
                "production_import_allowed": False,
                "production_touched": False,
            })
            raise
        else:
            preserve_assessment()
            save(args.output / "continuation.json", {
                "version": queue["version"],
                "kind": "same_candidate_review_continuation",
                "parent_assessment": str(parent),
                "previous_review": str(previous_review),
                "inherited_requests": result.get("previous_cumulative_requests"),
                "production_import_allowed": False,
                "production_touched": False,
            })
    else:
        source = args.frozen
        if incremental:
            from tools.zhiyongli.rebuild.inventory import save as save_frozen
            source = args.output.with_name(args.output.name+'-incremental')
            source.mkdir(mode=0o700)
            save_frozen(source/'manifest.json',manifest)
            if sha256(source/'manifest.json')!=row['source_manifest_sha256']:
                raise ValueError('完整增量来源与冻结文件字节不符')
            save(source/'checkpoints.json',incremental)
        result = candidate_run.run(source, args.output, args.runtime, args.model_config)
    if args.resolve_conflicts and result['state']=='needs_review':
        from tools.zhiyongli.rebuild import candidate_resolution
        from tools.zhiyongli.rebuild.replay_scheduler import local_lock
        target = args.output/'resolution'
        with local_lock(args.output.parent/'candidate-model-slot.lock') as slot:
            candidate_resolution.prepare(result['assessment_directory'],result['review_directory'],target)
            final, ledger = candidate_run.phase(target,'candidate_resolution_contract.cjs',args.runtime,args.model_config,slot)
            save(args.output/'resolution-result.json',dict(directory=str(final),cumulative_requests=ledger['cumulative_requests']))
    save(args.output / "shadow-job-context.json", {
        "version": queue["version"],
        "batch_id": queue["batch_id"],
        "job": row["job"],
        "shadow_job_id": row["shadow_job_id"],
        "source_case_id": row["source_case_id"],
        "source_manifest_sha256": row["source_manifest_sha256"],
        "runtime_source_root": str(runtime),
        "runtime_repair": queue.get("repair"),
        "continuation": bool(args.resume_review or args.resume_case),
        "elapsed_seconds": round(time.monotonic() - started, 3),
        'incremental': incremental,
        "production_import_allowed": False,
        "production_touched": False,
    })
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
