"""从本地验收提交构建隔离制品；不调用生产部署脚本，不读取生产 env。"""
import argparse
import gzip
import json
import os
import plistlib
import shutil
import subprocess
import sys
import tarfile
import hashlib
import uuid
import re
from datetime import datetime
import zlib
from pathlib import Path

from .release_gate_v116 import CANDIDATE, REQUIRED_D_ARTIFACTS, digest, file_sha256, load, verify_release_build
from .reviewed_formal import registration, save
from .v116_integration import IMAGE as POSTGRES
from .v116_snapshot import OVERLAY, require_release_head
from .v116_shadow_host import DEFAULT_LIMA, DEFAULT_ROOT as ROOT, DOCKER, IMAGE

BASE_RELEASE = ROOT.parent/'aihub-audit-0.2.30-20261218'
BASE_APP = BASE_RELEASE/'runs/release-package'
BASE_FRONTEND = BASE_RELEASE/'sources/app'
BASE_COMMIT = 'bc86070fd8dc3fe3f5622bd065f2617d11050148'
APP_SHA = '397c55376356dc5b6fa586978e7fd67546d65680ae0f5a06a1a289ada3c441cb'
APP_IMAGE = 'sha256:f70ceb163ef3de38a080b06b73e43c36e5d7866cbd674ef5ab25f6705e436760'
GO_MOD_CACHE = ROOT.parent/'aihub-upgrade-0.2.29-20261216/cache/go-mod'
PRODUCTION_DIRECTORY = '/data/sub2api/deploy'
PRODUCTION_COMPOSE = [PRODUCTION_DIRECTORY+'/'+name for name in (
    'docker-compose.local.yml', 'docker-compose.override.yml',
    'docker-compose.zhiyongli.yml', 'docker-compose.zhiyongli.host.yml')]
PRODUCTION_ENV = [PRODUCTION_DIRECTORY+'/.env', '/data/zhiyongli/private/compose.env']
# 回退目标必须是本次切换前的实际唯一 Worker，而不是更早的历史镜像。
OLD_WORKER = 'sha256:72eef184399084dde1149675a8ab59ba38a59f72f065a0106fddc3ab0385946e'
REDIS = 'redis@sha256:7f7d30b7fdd09467bac58198a1f166dd69789d348d4fe859cccb20e0cf287fbe'
REPO = Path(__file__).resolve().parents[2]
ROLLBACK_CHECK = 'tools/zhiyongli/v116_rollback.py'


def docker(*args, **kw):
    return subprocess.check_output([str(DEFAULT_LIMA), 'shell', 'z', '--', *DOCKER, *args], **kw).decode().strip()


def git(*args):
    return subprocess.check_output(['git', *args], cwd=REPO).decode().strip()


def record(d, name, path):
    d['artifacts'][name] = dict(path=str(path), sha256=file_sha256(path))


def validate_production_config(value):
    """只接受实查的完整组合和环境摘要，不使用历史 env 文件名替代现网。"""
    if (set(value) != {'schema_version', 'observed_at', 'project_directory', 'compose_files',
                      'environment_files', 'application', 'worker', 'production_touched'}
            or value['schema_version'] != 1 or value['production_touched'] is not False
            or value['project_directory'] != PRODUCTION_DIRECTORY
            or datetime.fromisoformat(value['observed_at']).utcoffset() is None):
        raise ValueError('缺少明确的只读生产配置基线')
    for field, expected in [('compose_files', PRODUCTION_COMPOSE), ('environment_files', PRODUCTION_ENV)]:
        rows = value[field]
        if ([row['path'] for row in rows] != expected or any(
                set(row) != {'path', 'sha256'} or not re.fullmatch('[0-9a-f]{64}', row['sha256']) for row in rows)):
            raise ValueError('生产完整 Compose 或环境文件摘要不符')
    for field, expected in [('application', APP_IMAGE), ('worker', OLD_WORKER)]:
        row = value[field]
        if (set(row) != {'container_id', 'image', 'environment_sha256', 'started_at'} or row['image'] != expected
                or any(not re.fullmatch('[0-9a-f]{64}', row[key]) for key in ('container_id', 'environment_sha256'))
                or datetime.fromisoformat(row['started_at'].replace('Z', '+00:00')).utcoffset() is None):
            raise ValueError('生产容器或环境摘要不符')
    return value


def production_config(d):
    item = d['artifacts']['production_baseline']
    if file_sha256(item['path']) != item['sha256']:
        raise ValueError('生产基线回执已变化')
    value = validate_production_config(load(item['path']))
    if value != d['production_baseline'] or digest(value) != d['production_baseline_sha256']:
        raise ValueError('制品未绑定同一生产配置基线')
    return value


def application(out, d):
    commit = d['source_commit']
    release = d.get('release_commit') is not None
    if release:
        if d['release_commit'] != commit or d['frozen_test_differences']:
            raise ValueError('正式源码不可替换提交或冻结文件')
        require_release_head(commit)
    if (commit != d['clean_snapshot_commit'] or git('rev-parse',commit+'^{tree}') != d['source_tree']
            or d['baseline_commit'] != BASE_COMMIT or d['candidate_version'] != CANDIDATE):
        raise ValueError('快照与本地提交不一致')
    for item in d['artifacts'].values():
        if file_sha256(item['path']) != item['sha256']:
            raise ValueError('归档摘要不符')
    src = out/'src'
    src.mkdir()
    archive = out/'verified.tar.gz'
    git('archive','--format=tar.gz','--output='+str(archive),commit)
    if file_sha256(archive) != d['artifacts']['source_archive']['sha256']:
        raise ValueError('源码归档并非该提交')
    subprocess.run(['tar','-xzf',str(archive),'-C',str(src)],check=True)
    backend = src/'backend'
    assets = backend/'internal/web/dist'
    frontend = REPO if release else BASE_FRONTEND
    shutil.copytree(frontend/'backend/internal/web/dist',assets)
    files = {str(p.relative_to(assets)):file_sha256(p) for p in assets.rglob('*') if p.is_file()}
    old = load(BASE_APP/'build.json')
    if (old['commit'] != BASE_COMMIT or old['binary_sha256'] != APP_SHA or file_sha256(BASE_APP/'sub2api') != APP_SHA
            or old['version'] != d['baseline_version'] or old['frontend_files'] != files
            or (backend/'cmd/server/VERSION').read_text().strip() != old['version']):
        raise ValueError('应用版本、回滚基线或嵌入前端不符')
    date = git('show','-s','--format=%cI',commit)
    binary = out/'sub2api'
    env = dict(os.environ, GOOS='linux', GOARCH='amd64', CGO_ENABLED='0', GOPROXY='off',
               GOCACHE=str(ROOT/'cache/go/v116-app-build-20261213-b'), GOMODCACHE=os.environ.get('GOMODCACHE', str(GO_MOD_CACHE)), GOTOOLCHAIN='local')
    subprocess.run(['go','build','-buildvcs=false','-tags','embed','-trimpath','-ldflags',f'-s -w -X main.Commit={commit} -X main.Date={date}',
                    '-o',str(binary),'./cmd/server'],cwd=backend,env=env,check=True)
    binary.chmod(0o700)
    if release:
        official = out/'release'
        subprocess.run([sys.executable, '-B', str(REPO/'tools/zhiyongli/build_app.py'), '--reproducible',
                        '--output', str(official), '--cache', env['GOCACHE']], cwd=REPO, env=env, check=True)
        require_release_head(commit)
        if file_sha256(binary) != file_sha256(official/'sub2api'):
            raise ValueError('正式应用与归档重建的二进制不一致')
        record(d,'archive_rebuild',binary)
        record(d,'release_build',official/'build.json')
        binary = official/'sub2api'
    record(d,'application_binary',binary)
    d.update(application_binary_built=True,frontend_embedded=True,frontend_files_sha256=digest(files),
             frontend_count=len(files),build_date=date,
             go_version=subprocess.check_output(['go','version'],env=env,text=True).strip())
    if release:
        verify_release_build(d)


def export_image(image, path):
    with path.open('xb') as stream:
        subprocess.run([str(DEFAULT_LIMA),'shell','z','--',*DOCKER,'save',image],stdout=stream,check=True)
    if image not in image_ids(path):
        raise ValueError('导出镜像与实测 ID 不符')


def verify_legacy_layers(archive, layers, config):
    # 旧版 docker save 没有 OCI 索引，配置只绑定解压后的各层摘要。
    expected = json.loads(config)['rootfs']['diff_ids']
    if not isinstance(expected, list) or len(layers) != len(expected):
        raise ValueError('镜像层数与配置不符')
    for name, diff_id in zip(layers, expected):
        sha = hashlib.sha256()
        with archive.extractfile(name) as stream:
            compressed = stream.peek(2)[:2] == b'\x1f\x8b'
            try:
                with gzip.GzipFile(fileobj=stream, mode='rb') if compressed else stream as data:
                    for block in iter(lambda: data.read(1048576), b''):
                        sha.update(block)
            except (gzip.BadGzipFile, EOFError, zlib.error) as exc:
                raise ValueError('镜像层解压失败') from exc
        if 'sha256:'+sha.hexdigest() != diff_id:
            raise ValueError('镜像层内容或顺序与配置不符')


def image_ids(path):
    with (tarfile.open(fileobj=path) if hasattr(path,'read') else tarfile.open(path)) as archive:
        meta, = json.load(archive.extractfile('manifest.json'))
        if not meta['Layers'] or any(not archive.getmember(layer).isfile() or not archive.getmember(layer).size
                                     for layer in meta['Layers']):
            raise ValueError('镜像缺层')
        raw = archive.extractfile(meta['Config']).read()
        config = 'sha256:'+hashlib.sha256(raw).hexdigest()
        if 'index.json' not in archive.getnames():
            verify_legacy_layers(archive, meta['Layers'], raw)
            return {config}
        item, = json.load(archive.extractfile('index.json'))['manifests']
        def blob(ref):
            return 'blobs/'+ref['digest'].replace(':','/')
        def checked(ref, *, metadata=False):
            with archive.extractfile(blob(ref)) as stream:
                sha = hashlib.sha256()
                for block in iter(lambda:stream.read(1048576),b''):
                    sha.update(block)
                if 'sha256:'+sha.hexdigest() != ref['digest'] or stream.tell() != ref['size']:
                    raise ValueError('镜像归档损坏')
            if metadata:
                return json.load(archive.extractfile(blob(ref)))

        ids = {config, item['digest']}
        manifest = checked(item, metadata=True)
        if 'manifests' in manifest:
            # 旧发布包的索引同时含运行镜像与构建证明，证明不能作为回滚镜像。
            images = []
            for ref in manifest['manifests']:
                child = checked(ref, metadata=True)
                if ref.get('annotations', {}).get('vnd.docker.reference.type') == 'attestation-manifest':
                    for part in [child['config'], *child['layers']]:
                        checked(part)
                else:
                    images.append((ref, child))
            (ref, manifest), = images
            ids.add(ref['digest'])
        if (manifest['config']['digest'] != config or blob(manifest['config']) != meta['Config']
                or [blob(r) for r in manifest['layers']] != meta['Layers']):
            raise ValueError('镜像清单与配置或层不符')
        for ref in manifest['layers']:
            checked(ref)
        return ids


def worker(out, d):
    src = out/'src'
    registry = dict(schema_version=1,rules=[registration('reviewed:v116',src)])
    if registry['rules'][0]['implementation_sha256'] != d['implementation_sha256']:
        raise ValueError('冻结运行时不一致')
    context = out/'worker'
    context.mkdir()
    for key in ('worker_package','rules_bundle'):
        subprocess.run(['tar','-xzf',d['artifacts'][key]['path'],'-C',str(context)],check=True)
    save(context/'registry.json',registry)
    overlay_sha = file_sha256(src/OVERLAY)
    if file_sha256(context/OVERLAY) != overlay_sha:
        raise ValueError('Worker 启用配置与源码不符')
    expected = {str(p.relative_to(context)):file_sha256(p) for p in context.rglob('*') if p.is_file()
                and p.relative_to(context).parts[0] in ('tools','backend','registry.json')}
    if any(file_sha256(src/k) != sha for k,sha in expected.items() if k != 'registry.json'):
        raise ValueError('Worker 或规则不是同一归档')
    recipe = (context/'deploy/zhiyongli-process-20261130/Dockerfile.worker').read_text()
    # 基线可能含已删除的模块，不能用覆盖复制留下旧实现。
    recipe = recipe.replace('USER root\n','USER root\nRUN rm -rf /app/tools/zhiyongli\n')
    recipe += ('\nCOPY backend/ /app/backend/\nCOPY registry.json /app/registry.json\nUSER root\n'
               'RUN chmod -R a+rX /app/backend /app/tools/zhiyongli /app/registry.json\nUSER 1000:1000\n')
    (context/'Dockerfile').write_text(recipe)
    tag = 'zhiyongli-worker:local-'+d['source_commit'][:12]
    base = 'zhiyongli-worker:process-20261202-plan-df8383111'
    if docker('image','inspect','--format','{{.Id}}',base) != IMAGE:
        raise ValueError('Pi 基线不符')
    epoch = git('show','-s','--format=%ct',d['source_commit'])
    images = []
    for _ in range(2):
        docker('build','--no-cache','--network=none','--platform=linux/amd64','--provenance=false','--pull=false',
               '--build-arg','SOURCE_DATE_EPOCH='+epoch,'--output','type=docker,rewrite-timestamp=true',
               '-t',tag,'--build-arg','WORKER_BASE='+base,
               '--build-arg','ZHIYONGLI_IMAGE_ID='+tag,'--label','org.opencontainers.image.revision='+d['source_commit'],str(context))
        images.append(docker('image','inspect','--format','{{.Id}}',tag))
    if images[0] != images[1]:
        raise ValueError('两个独立的 Worker 构建摘要不一致')
    image = images[0]
    check = '''import json,hashlib,pathlib
root=pathlib.Path('/app')
files=list((root/'tools/zhiyongli').rglob('*'))+[root/p for p in json.loads(__import__('sys').argv[1]) if not p.startswith('tools/')]
print(json.dumps({str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest() for p in files if p.is_file()}))'''
    actual = json.loads(docker('run','--rm','--network','none','--read-only','--entrypoint','python3',image,
                              '-B','-c',check,json.dumps([k for k in expected if not k.startswith('tools/')])))
    if actual != expected:
        raise ValueError('镜像内文件与源码不一致')
    export_image(image,out/'worker.tar')
    record(d,'worker_image_archive',out/'worker.tar')
    save(out/'runtime.json',dict(source_commit=d['source_commit'],worker_image=image,registry=registry,
         files=expected,reproduced_worker_image_ids=images,production_baseline=production_config(d),
         production_baseline_sha256=d['production_baseline_sha256'],
         registry_path='/app/registry.json',compose_overlay=OVERLAY,compose_overlay_sha256=overlay_sha,
         automatic_activation=False,production_import_allowed=False))
    record(d,'runtime_config',out/'runtime.json')
    d.update(worker_image_built=True,worker_image=image,rules_bound=True,config_bound=True)


def version(out, d):
    binary = Path(d['artifacts']['application_binary']['path'])
    if file_sha256(binary) != d['artifacts']['application_binary']['sha256']:
        raise ValueError('二进制与构建回执不一致')
    # 只有本次临时容器共享断网的回环接口，不映射宿主端口。
    pg = docker('run','-d','--network','none','--read-only','--tmpfs','/tmp:mode=1777,size=512m',
                '--user','postgres','--entrypoint','sh',POSTGRES,'-c',
                'initdb -D /tmp/db --no-locale -E UTF8 -A trust >/dev/null && exec postgres -D /tmp/db -k /tmp -h 127.0.0.1')
    containers = [pg]
    try:
        net = 'container:'+pg
        containers.append(docker('run','-d','--network',net,'--read-only','--tmpfs','/data',REDIS,
                                 'redis-server','--save','','--appendonly','no'))
        docker('exec',pg,'sh','-ec','for i in $(seq 30); do pg_isready -h 127.0.0.1 && exit 0; sleep 1; done; exit 1')
        common = ['--network',net,'--user','0:0','--platform','linux/amd64','--read-only','--tmpfs','/tmp:mode=1777','-w','/tmp',
                  '--mount',f'type=bind,src={binary},dst=/sub2api,readonly','--entrypoint','/sub2api']
        raw_cli = docker('run','--rm',*common,IMAGE,'-version',stderr=subprocess.STDOUT)
        (out/'version-cli.log').write_text(raw_cli+'\n')
        # 保留原始采样日志，但不将日志时间戳混入可复现版本回执。
        cli = f"Sub2API {d['baseline_version']} (commit: {d['source_commit']}, built: {d['build_date']})"
        if raw_cli.split('\t').count(cli) != 1:
            raise ValueError('实际二进制版本不符')
        settings = ['DATA_DIR=/tmp','AUTO_SETUP=true','DATABASE_HOST=127.0.0.1','DATABASE_USER=postgres',
                    'DATABASE_DBNAME=postgres','DATABASE_SSLMODE=disable','REDIS_HOST=127.0.0.1',
                    'SERVER_HOST=127.0.0.1','ADMIN_EMAIL=local@example.test','ADMIN_PASSWORD='+uuid.uuid4().hex]
        containers.append(docker('run','-d',*common,*[arg for s in settings for arg in ('-e',s)],IMAGE))
        path = '/api/v1/settings/public'
        command = '''for i in $(seq 90); do
if wget -S -T 2 -O /tmp/response http://127.0.0.1:8080/api/v1/settings/public 2>/tmp/header; then
grep 'HTTP/' /tmp/header | tail -1; cat /tmp/response; exit 0; fi; sleep 1; done; exit 1'''
        header,body = docker('exec',pg,'sh','-ec',command).split('\n',1)
        status = int(header.split()[1])
        value = json.loads(body)['data']['version']
        if status != 200 or value != d['baseline_version']:
            raise ValueError('应用版本接口不符')
        save(out/'version.json',dict(source_commit=d['source_commit'],binary_sha256=file_sha256(binary),
             application_version_source=d['baseline_version'],http_path=path,http_status=status,
             response={'data':{'version':value}},body_sha256=hashlib.sha256(body.encode()).hexdigest(),cli=cli))
        record(d,'version_interface_receipt',out/'version.json')
        d.update(version_interface_runtime_verified=True)
    finally:
        for container in reversed(containers):
            docker('rm','-fv',container)


def rollback(out, d, old_image):
    if old_image is None:
        d['rollback_blocker'] = 'missing_original_worker_image:'+OLD_WORKER
        return
    if OLD_WORKER not in image_ids(old_image) or file_sha256(BASE_APP/'sub2api') != APP_SHA:
        raise ValueError('旧 Worker 或旧应用不是已登记生产基线')
    config = load(d['artifacts']['runtime_config']['path'])
    check = out/'src'/ROLLBACK_CHECK
    save(out/'rollback.json',dict(source_commit=d['source_commit'],application_sha256=APP_SHA,
         schedule_check_sha256=file_sha256(check),require_schedule_check=True,
         worker_id=OLD_WORKER,worker_archive_sha256=file_sha256(old_image),
         production_baseline=config['production_baseline'],production_baseline_sha256=d['production_baseline_sha256'],
         preserve_database=True,preserve_checkpoints=True))
    with tarfile.open(out/'rollback.tar','x') as archive:
        for path,name in [(out/'rollback.json','rollback.json'),(BASE_APP/'sub2api','sub2api'),(old_image,'worker.tar'),
                          (check,'v116_rollback.py')]:
            info = tarfile.TarInfo(name)
            info.mtime = int(git('show','-s','--format=%ct',d['source_commit']))
            info.mode = 0o700 if name == 'sub2api' else 0o600
            info.size = path.stat().st_size
            with path.open('rb') as stream:
                archive.addfile(info, stream)
    record(d,'rollback_package',out/'rollback.tar')
    d['rollback_bound_to_snapshot'] = True


def verify_bundle(d):
    artifacts = d['artifacts']
    cfg = load(artifacts['runtime_config']['path'])
    for key in ('source_archive','worker_package'):
        with tarfile.open(artifacts[key]['path']) as archive:
            entries = [m for m in archive if m.name == OVERLAY]
            if (cfg.get('compose_overlay') != OVERLAY or len(entries) != 1 or not entries[0].isfile()
                    or hashlib.sha256(archive.extractfile(entries[0]).read()).hexdigest() != cfg.get('compose_overlay_sha256')):
                raise ValueError('启用配置未与源码、Worker 包和运行清单共同绑定')
    rule, = cfg['registry']['rules']
    if (cfg['source_commit'] != d['source_commit'] or rule['implementation_sha256'] != d['implementation_sha256']
            or rule['candidate_version'] != CANDIDATE or cfg['automatic_activation'] is not False
            or cfg['worker_image'] != d['worker_image'] or cfg.get('reproduced_worker_image_ids') != [d['worker_image']]*2
            or cfg['production_baseline'] != production_config(d)
            or cfg['production_baseline_sha256'] != d['production_baseline_sha256']
            or d['worker_image'] not in image_ids(artifacts['worker_image_archive']['path'])):
        raise ValueError('制品绑定不一致')
    with tarfile.open(artifacts['rollback_package']['path']) as archive:
        if sorted(archive.getnames()) != ['rollback.json','sub2api','v116_rollback.py','worker.tar']:
            raise ValueError('回滚包组成不符')
        old = json.load(archive.extractfile('rollback.json'))
        with tarfile.open(artifacts['source_archive']['path']) as source:
            check = source.extractfile(ROLLBACK_CHECK).read()
        if (old.get('require_schedule_check') is not True or not archive.getmember('v116_rollback.py').isfile()
                or old.get('schedule_check_sha256') != hashlib.sha256(check).hexdigest()
                or archive.extractfile('v116_rollback.py').read() != check):
            raise ValueError('回滚包缺少同版调度检查')
        if (old['source_commit'] != d['source_commit'] or old['worker_id'] != OLD_WORKER
                or old['application_sha256'] != APP_SHA or old['production_baseline'] != cfg['production_baseline']
                or old['production_baseline_sha256'] != d['production_baseline_sha256'] or old['preserve_database'] is not True
                or old['preserve_checkpoints'] is not True):
            raise ValueError('回滚目标不符')
        for name,sha in [('sub2api',APP_SHA),('worker.tar',old['worker_archive_sha256'])]:
            hasher = hashlib.sha256()
            with archive.extractfile(name) as stream:
                for chunk in iter(lambda:stream.read(1048576),b''):
                    hasher.update(chunk)
            if hasher.hexdigest() != sha:
                raise ValueError('回滚制品内容不符')
        with archive.extractfile('worker.tar') as stream:
            if OLD_WORKER not in image_ids(stream):
                raise ValueError('回滚镜像不符')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--snapshot',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--rollback-worker',type=Path,help='原 Worker 的 docker save 归档')
    parser.add_argument('--production-config',type=Path,required=True,help='实查完整 Compose 与运行容器环境的脱敏摘要')
    args = parser.parse_args()
    os.umask(0o077)
    out = args.output.resolve()
    volume = plistlib.loads(subprocess.check_output(['diskutil','info','-plist','/Volumes/Gary SSD 1T']))
    if (volume.get('VolumeUUID','').upper() != 'D5E8BEBA-511B-4B30-855E-2A2BD54A30B2'
            or not os.access(ROOT,os.W_OK) or not out.is_relative_to(ROOT/'cache/artifacts')):
        parser.error('仅允许指定 SSD 私有制品目录')
    os.environ.update(TMPDIR=str(ROOT/'tmp/host'), SQLITE_TMPDIR=str(ROOT/'tmp/host'),
                      XDG_CACHE_HOME=str(ROOT/'cache'), LIMA_HOME='/Volumes/Gary SSD 1T/CodexWork/scratch/zy-lima-1129')
    d = load(args.snapshot)
    d['production_baseline'] = validate_production_config(load(args.production_config))
    d['production_baseline_sha256'] = digest(d['production_baseline'])
    record(d,'production_baseline',args.production_config.resolve())
    out.mkdir(mode=0o700)
    application(out,d)
    save(out/'application.json',d)
    worker(out,d)
    save(out/'worker.json',d)
    version(out,d)
    rollback(out,d,args.rollback_worker)
    if d.get('release_commit') is not None:
        require_release_head(d['source_commit'])
    d['missing'] = sorted(set(REQUIRED_D_ARTIFACTS)-set(d['artifacts']))
    if not d['missing']:
        verify_bundle(d)
        d['manifest_consistent'] = True
    save(out/'manifest.json',d)
    print(json.dumps(dict(manifest=str(out/'manifest.json'),missing=d['missing'])))
    if d['missing']:
        raise SystemExit(2)


if __name__ == '__main__':
    main()
