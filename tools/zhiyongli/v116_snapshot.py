"""从干净候选提交生成归档，不移动分支、不合入其他工作区内容。"""
import argparse
import os
from pathlib import Path
import plistlib
import subprocess
import tarfile
import re
import hashlib

from .release_gate_v116 import CANDIDATE, digest, file_sha256, load, REQUIRED_D_ARTIFACTS
from .reviewed_formal import implementation_files, registration, save
from .v116_shadow_host import DEFAULT_ROOT
from .build_app import run

OVERLAY = 'deploy/zhiyongli-process-20261130/reviewed-v116.yml'


def require_release_head(commit):
    # 不使用本地验收快照的临时索引，必须核实真实工作区和远端分支。
    branch = 'feature-zhiyongli'
    if ('GIT_INDEX_FILE' in os.environ or run(['git','branch','--show-current']) != branch
            or run(['git','rev-parse','HEAD']) != commit or run(['git','status','--porcelain'])):
        raise ValueError('正式制品必须使用干净的 feature-zhiyongli 指定提交')
    ref = 'refs/heads/'+branch
    if run(['git','ls-remote','--heads','origin',ref]) != commit+'\t'+ref:
        raise ValueError('正式提交与 origin/feature-zhiyongli 不一致')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--queue', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--baseline-commit', required=True, help='已核验现网应用基线提交')
    parser.add_argument('--release-commit', help='直接归档已推送的正式提交，不新建本地验收提交')
    args = parser.parse_args()
    os.umask(0o077)
    root = DEFAULT_ROOT
    volume = plistlib.loads(subprocess.check_output(['diskutil','info','-plist','/Volumes/Gary SSD 1T']))
    out = args.output.resolve()
    if (volume.get('VolumeUUID','').upper() != 'D5E8BEBA-511B-4B30-855E-2A2BD54A30B2'
            or not os.access(root, os.W_OK) or not out.is_relative_to(root/'cache/artifacts')):
        parser.error('须使用已核验 SSD 私有制品目录')
    repo = Path(__file__).resolve().parents[2]
    def git(*argv):
        return run(['git', *argv], cwd=repo)

    queue = load(args.queue)
    runtime = Path(queue['runtime_source_root'])
    rule = registration('reviewed:v116', runtime)
    if queue['version'] != CANDIDATE or rule['candidate_version'] != CANDIDATE:
        parser.error('运行时与候选版本不符')
    frozen = implementation_files(runtime)
    if implementation_files(repo) != frozen:
        parser.error('工作树执行实现与影子快照不符')
    commit = git('rev-parse', 'HEAD')
    if git('status', '--porcelain') or queue.get('source_commit') != commit or (args.release_commit and args.release_commit != commit):
        parser.error('只归档验收清单绑定的干净候选提交')
    if args.release_commit:
        require_release_head(commit)
    base = args.baseline_commit
    if not re.fullmatch('[0-9a-f]{40}', base) or subprocess.run(
            ['git','merge-base','--is-ancestor',base,commit],cwd=repo,check=False).returncode:
        parser.error('候选不是已核验应用基线的后继')
    tree = git('rev-parse',commit+'^{tree}')
    changes = []
    out.mkdir(mode=0o700)
    artifacts = {}
    for name, paths in [('source_archive', []), ('rules_bundle',['backend/internal/zhiyongli/process-rule-20261130.json',
            'backend/internal/zhiyongli/process-decision-policy-20261210-v12.json','backend/internal/zhiyongli/process-calendar.json']),
            ('worker_package',['tools/zhiyongli','deploy/zhiyongli-process-20261130/Dockerfile.worker',OVERLAY])]:
        path = out/(name+'.tar.gz')
        git('archive','--format=tar.gz','--output='+str(path),commit,'--',*paths)
        artifacts[name] = dict(path=str(path),sha256=file_sha256(path))
        if name != 'rules_bundle':
            with tarfile.open(path) as archive:
                if archive.extractfile(OVERLAY).read() != (repo/OVERLAY).read_bytes():
                    parser.error(name+' 未包含同版常驻入口配置')
                actual = {}
                for member in archive:
                    p = Path(member.name)
                    if not member.isfile():
                        continue
                    if p.parent.as_posix() == 'tools/zhiyongli/rebuild' and p.suffix in {'.py','.mjs','.cjs'}:
                        key = p.name
                    elif p.parent.as_posix() == 'tools/zhiyongli/plan' and p.suffix == '.py' and not p.name.startswith('test_'):
                        key = '../plan/'+p.name
                    else:
                        continue
                    actual[key] = hashlib.sha256(archive.extractfile(member).read()).hexdigest()
                if actual != frozen:
                    parser.error(name+' 与实际影子实现不符：'+str(sorted(k for k in actual.keys()|frozen.keys() if actual.get(k)!=frozen.get(k))))
    save(out/'registry.json',dict(schema_version=1,rules=[rule]))
    version = git('show',base+':backend/cmd/server/VERSION')
    result = dict(candidate_version=CANDIDATE, baseline_commit=base, baseline_version=version,
                  source_commit=commit, clean_snapshot_commit=commit, source_tree=tree, release_commit=args.release_commit,
                  implementation_sha256=digest(frozen), queue_sha256=file_sha256(args.queue),
                  frozen_test_differences=changes, artifacts=artifacts, manifest_consistent=False,
                  missing=sorted(set(REQUIRED_D_ARTIFACTS)-artifacts.keys()),
                  production_touched=False,production_import_allowed=False)
    save(out/'snapshot.json', result)
    print(commit, version, result['missing'])


if __name__ == '__main__':
    main()
