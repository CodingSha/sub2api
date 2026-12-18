"""从真实影子目录封装登记规则，在无网络的临时 PostgreSQL 中核验接入与回退。"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

from . import reviewed_formal as formal
from .capacity_v116 import go_verified_proof
from .release_gate_v116 import file_sha256, REQUIRED_C_OPERATIONS
from .v116_shadow_host import DEFAULT_LIMA, DEFAULT_ROOT, DOCKER, IMAGE as PI_IMAGE, legacy_source_mount

TEST = 'TestReviewedPythonZeroImportsAndRecoversInIsolatedPostgres'
IMAGE = 'sha256:160c9d77c84f677c94b26bd4756374f9e5a482a2d225b727776e4d8ad864bf58'
SCRIPT = '''set -eu
initdb -D /tmp/db --no-locale -E UTF8 -A trust >/dev/null
pg_ctl -D /tmp/db -o "-k /tmp -h 127.0.0.1" -l /tmp/postgres.log -w start
createdb -h 127.0.0.1 zhiyongli_test
export ZHIYONGLI_TEST_DSN='postgres://postgres@127.0.0.1/zhiyongli_test?sslmode=disable'
export ZHIYONGLI_REVIEWED_RULE_REGISTRY=/input/registry.json
export ZHIYONGLI_REVIEWED_FORMAL_FIXTURE=/input/bundle.json
export ZHIYONGLI_REVIEWED_STATE_ROOT=/input
exec /input/check -test.v -test.run "^${1}$"
'''


def verify_nonempty(queue, run, out, root):
    manifest = run/'assessment/manifest.json'
    if not any(r['records'] and r['source_manifest_sha256']==file_sha256(manifest) for r in queue['rows']):
        raise ValueError('非空来源未登记')
    out.mkdir(mode=0o700)
    rule = formal.registration('reviewed:v116',queue['runtime_source_root'])
    registry = out/'registry.json'
    formal.save(registry,dict(schema_version=1,rules=[rule]))
    resolution = run/'resolution'
    if (run/'resolution-result.json').is_file():
        resolution = Path(formal.load(run/'resolution-result.json')['directory']).resolve()
        if not resolution.is_relative_to(run.resolve()):
            raise ValueError('裁定结果目录越界')
    proof = out/'proof.json'
    report = formal.build(run,registry=registry,rule_id=rule['rule_id'],state_root=out,proof_file=proof,
                          resolution_directory=resolution if resolution.exists() else None)
    formal.save(out/'bundle.json',formal.bundle(report,user_email='shadow-v116@example.test'))
    env = dict(os.environ, TMPDIR=str(root/'tmp/host'), GOMODCACHE=str(root/'cache/go-mod'),
               GOCACHE=str(root/'cache/go-native'), GOPROXY='off', ZHIYONGLI_REVIEWED_STATE_ROOT=str(out),
               ZHIYONGLI_REVIEWED_RULE_REGISTRY=str(registry), ZHIYONGLI_REVIEWED_FORMAL_FIXTURE=str(out/'bundle.json'))
    test = 'TestReviewedFormalPythonFixture'
    log = out/'go-test.log'
    with log.open('x') as stream:
        subprocess.run(['go','test','-count=1','-v','-run','^'+test+'$','./internal/zhiyongli'],check=True,
                       cwd=Path(__file__).resolve().parents[2]/'backend',env=env,stdout=stream,stderr=subprocess.STDOUT)
    if not go_verified_proof(log.read_bytes(),file_sha256(proof)):
        raise ValueError('未实际通过 Go 独立准入')
    data = formal.load(proof)
    result = dict(candidate_version=rule['candidate_version'],implementation_sha256=rule['implementation_sha256'],
        cumulative_requests=data['cumulative_requests'],sample=formal.load(manifest)['case_id'],initial_review=True,
        independent_review=True,resolution=data['kind']=='native_resolution',same_implementation_chain=True,
        python_verification=True,go_verification=True,proof_path=str(proof),proof_sha256=file_sha256(proof),
        go_log=str(log),go_log_sha256=file_sha256(log),production_import_allowed=False,production_touched=False)
    formal.save(out/'receipt.json',result)
    return result


def scheduled_empty(job, queue_path, frozen, out, repo, env, image):
    work = out/'worker'
    work.mkdir(mode=0o700)
    formal.save(out/'scheduled-job.json', job)
    root = DEFAULT_ROOT
    mounts = [(root, 'readonly'), (repo, 'readonly'), (work, 'rw')]
    command = [str(DEFAULT_LIMA), 'shell', 'z', '--', *DOCKER, 'run', '--rm', '--network', 'none',
               '--read-only', '--user', '1000:1000', '--cpus', '1', '--memory', '2g', '--memory-swap', '2g',
               '--pids-limit', '48', '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges',
               '--entrypoint', 'python3', '--workdir', '/app', '-e', 'PYTHONPATH=/app',
               '-e', f'TMPDIR={work}', '-e', f'SQLITE_TMPDIR={work}',
               '-e', 'ZHIYONGLI_PROCESS_CALENDAR=/app/backend/internal/zhiyongli/process-calendar.json']
    for path, mode in mounts:
        command.extend(['--mount', f'type=bind,src={path},dst={path}'+(',readonly' if mode=='readonly' else '')])
    # 冻结清单仍保留迁移前的时间线身份，只挂只读别名，不改来源或预算。
    frozen = Path(frozen)
    command.extend(legacy_source_mount(root, frozen, formal.load(frozen/'manifest.json')))
    command.extend([image, '-B', '/app/tools/zhiyongli/worker.py', '--v116-shadow', '--queue', str(queue_path),
                    '--scheduled-job', str(out/'scheduled-job.json'), '--frozen', str(frozen), '--output', str(work/'run')])
    with (out/'worker.log').open('x') as log:
        subprocess.run(command, env=env, check=True, stdout=log, stderr=subprocess.STDOUT, timeout=65)
    report = formal.build(work/'run', registry=out/'registry.json', rule_id=job['rules_version'],
                          state_root=work, proof_file=work/'proof.json')
    formal.save(work/'bundle.json', formal.bundle(report, user_email=job['user_email']))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--queue', type=Path, required=True)
    parser.add_argument('--run', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--nonempty',action='store_true')
    parser.add_argument('--dispatch-image', help='以指定本机候选镜像实测隔离 v4 调度交接')
    args = parser.parse_args()
    os.umask(0o077)
    repo = Path(__file__).resolve().parents[2]
    root = DEFAULT_ROOT
    out = args.output.resolve()
    if not out.is_relative_to(root/'receipts'):
        parser.error('只允许写指定 SSD 回执目录')
    queue = formal.load(args.queue)
    if args.dispatch_image and (args.nonempty or not args.dispatch_image.startswith('sha256:') or args.dispatch_image == PI_IMAGE):
        parser.error('只允许已构建的候选 Worker 验证零来源调度')
    rule = formal.registration('reviewed:v116', queue['runtime_source_root'])
    if rule['candidate_version'] != queue['version'] or queue['version'] != 'zhiyongli-evidence-candidate-20261210.116':
        parser.error('不是 v116 的冻结实现')
    if args.nonempty:
        result = verify_nonempty(queue,args.run.resolve(),out,root)
        print(json.dumps({'resolution':result['resolution'],'go_verification':result['go_verification']}))
        return
    manifest = args.run/'assessment/manifest.json'
    if not any(r['source_manifest_sha256'] == file_sha256(manifest) and r['records'] == 0 for r in queue['rows']):
        parser.error('零来源不在指定队列')
    out.mkdir(mode=0o700)
    registry = out/'registry.json'
    formal.save(registry, dict(schema_version=1, rules=[rule]))
    report = formal.build(args.run, registry=registry, rule_id=rule['rule_id'], state_root=out, proof_file=out/'proof.json')
    formal.save(out/'bundle.json', formal.bundle(report, user_email='shadow-v116@example.test'))
    env = dict(os.environ, TMPDIR=str(root/'tmp/host'), GOMODCACHE=str(root/'cache/go-mod'),
               GOCACHE=str(root/'cache/go-native'), GOPROXY='off', GOOS='linux', GOARCH='arm64', CGO_ENABLED='0',
               LIMA_HOME='/Volumes/Gary SSD 1T/CodexWork/scratch/zy-lima-1129')
    subprocess.run(['go','test','-c','-tags','integration','-o',str(out/'check'),'./internal/zhiyongli'],
                   cwd=repo/'backend', env=env, check=True)
    log = out/'go-test.log'
    command = [str(DEFAULT_LIMA),'shell','z','--',*DOCKER,'run','--rm','--network','none','--read-only',
               '--user','postgres','--tmpfs','/tmp:rw,nosuid,nodev,size=256m,mode=1777',
               '--mount',f'type=bind,src={out},dst=/input,readonly',
               '--mount',f'type=bind,src={repo}/backend/internal/zhiyongli/testdata,dst=/work/testdata,readonly',
               '--workdir','/work','--entrypoint','sh',IMAGE,'-c',SCRIPT,'sh',TEST]
    if args.dispatch_image:
        command[command.index('--entrypoint'):command.index('--entrypoint')] = ['-e', 'ZHIYONGLI_TEST_SCHEDULE_EXPORT=1']
    with log.open('x') as stream, subprocess.Popen(command, env=env, stdout=subprocess.PIPE,
                                                  stderr=subprocess.STDOUT, text=True) as result:
        for line in result.stdout:
            stream.write(line)
            stream.flush()
            if args.dispatch_image and line.startswith('scheduled_job='):
                job = json.loads(line.split('=', 1)[1])
                frozen = next(r['frozen_source'] for r in queue['rows'] if r['source_manifest_sha256']==file_sha256(manifest))
                scheduled_empty(job, args.queue.resolve(), frozen, out, repo, env, args.dispatch_image)
    text = log.read_text()
    if (result.returncode or '--- PASS: '+TEST not in text or '--- SKIP:' in text
            or (args.dispatch_image and 'worker_handoff_verified' not in text)):
        sys.exit(f'隔离接入未通过，详见 {log}')
    formal.save(out/'receipt.json', dict(candidate_version=queue['version'], tested_version=rule['candidate_version'],
        implementation_sha256=rule['implementation_sha256'], go_test_log=str(log), go_test_log_sha256=file_sha256(log),
        test_binary_sha256=file_sha256(out/'check'), postgres_image=IMAGE, fixture_kind='source_empty',
        scheduled_worker_image=args.dispatch_image, scheduled_worker_verified=bool(args.dispatch_image),
        operations={key:dict(status='passed', test=TEST) for key in REQUIRED_C_OPERATIONS},
        transactional_database_verified=True, old_pmje_results_unchanged=True,
        production_touched=False, production_import_allowed=False))
    print(out/'receipt.json')


if __name__ == '__main__':
    main()
