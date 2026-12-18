"""从已提交的feature-zhiyongli构建应用；版本只使用源码VERSION，禁止模块标签覆盖。"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess

REPOSITORY = Path(__file__).resolve().parents[2]


def run(command, *, cwd=REPOSITORY, env=None):
    return subprocess.check_output(command,cwd=cwd,env=env,text=True).strip()


def fingerprint(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(output,cache,*,reproducible=False):
    branch=run(['git','branch','--show-current'])
    if branch!='feature-zhiyongli':raise ValueError('智用力生产应用必须从feature-zhiyongli构建')
    if run(['git','status','--porcelain','--untracked-files=normal']):raise ValueError('先提交本轮源码，再构建生产应用')
    commit=run(['git','rev-parse','HEAD'])
    backend=REPOSITORY/'backend';version=(backend/'cmd/server/VERSION').read_text().strip()
    if not re.fullmatch(r'\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?',version):raise ValueError('源码应用版本不是已登记的语义版本')
    assets=backend/'internal/web/dist'
    if not (assets/'index.html').is_file():raise ValueError('缺少已验收的嵌入前端文件')
    output=Path(output).resolve();output.mkdir(parents=True,exist_ok=True)
    cache=Path(cache).resolve();cache.mkdir(parents=True,exist_ok=True)
    # 同一提交从工作树及 git archive 构建时，不让墙钟时间和自动 VCS 元数据改变二进制。
    date=(run(['git','show','-s','--format=%cI',commit]) if reproducible
          else datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'))
    env=dict(os.environ,CGO_ENABLED='0',GOOS='linux',GOARCH='amd64',GOCACHE=str(cache))
    # 不注入main.Version，使用Go编译器嵌入的cmd/server/VERSION。
    flags=f'-s -w -X main.Commit={commit} -X main.Date={date}'
    options=['-buildvcs=false'] if reproducible else []
    subprocess.run(['go','build',*options,'-tags','embed','-trimpath','-ldflags',flags,
                    '-o',str(output/'sub2api'),'./cmd/server'],cwd=backend,env=env,check=True)
    if run(['git','rev-parse','HEAD'])!=commit or run(['git','status','--porcelain']):
        raise ValueError('构建期间源码发生变化，禁止发布本制品')
    result=dict(branch=branch,commit=commit,version=version,build_type='source',built_at=date,
                binary_sha256=fingerprint(output/'sub2api'),
                frontend_files={str(p.relative_to(assets)):fingerprint(p) for p in sorted(assets.rglob('*')) if p.is_file()})
    (output/'build.json').write_text(json.dumps(result,indent=2))
    print(json.dumps({k:v for k,v in result.items() if k!='frontend_files'}))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--cache',type=Path,required=True)
    parser.add_argument('--reproducible',action='store_true',help='使用提交时间，供归档重建比对')
    args=parser.parse_args();build(args.output,args.cache,reproducible=args.reproducible)
