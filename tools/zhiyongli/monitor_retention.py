"""本机智用力巡检汇总：明细30天、日汇总90天、总量50MiB；不处理Codex会话。"""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re

ROOT = Path.home()/'.codex/private/zhiyongli-production-checks'
STAMP = re.compile(r'\d{8}(?:T\d{6})?[-.].*\.json')
LIMIT = 50*1024*1024
TZ = timezone(timedelta(hours=8))


def cleanup(*, now=None):
    root=ROOT
    if root.is_symlink() or root.resolve()!=root:raise ValueError('巡检清理目录不能重定向')
    now=now or datetime.now(TZ);removed=[];root.mkdir(parents=True,exist_ok=True)
    latest=root/'latest.json';daily=root/'daily'
    if latest.is_symlink() or daily.is_symlink():raise ValueError('巡检文件不能重定向')
    daily.mkdir(exist_ok=True)
    if latest.exists():
        current=json.loads(latest.read_text())
        summary={k:current[k] for k in ('checked_at','scope_version','period_start','preparation_round','accounts',
            'completed_with_source','completed_zero_source','blocked_ids','pending_entries','requests_sent_current_executions',
            'worker_error','current_preparation_errors') if k in current}
        target=daily/(str(now.date())+'.json')
        if target.is_symlink():raise ValueError('日汇总文件不能重定向')
        target.write_text(json.dumps(summary,ensure_ascii=False,indent=2))
    paths=[]
    for folder,days in ((root,30),(daily,90)):
        for path in folder.iterdir():
            if path.is_symlink() or not path.is_file():continue
            if folder==root and not STAMP.fullmatch(path.name):continue
            if folder==daily and not re.fullmatch(r'\d{4}-\d{2}-\d{2}\.json',path.name):continue
            cutoff=(now-timedelta(days=days)).timestamp()
            if path.stat().st_mtime<cutoff:path.unlink();removed.append(path.name)
            else:paths.append(path)
    total=sum(p.stat().st_size for folder in (root,daily) for p in folder.iterdir() if p.is_file() and not p.is_symlink())
    for path in sorted(paths,key=lambda p:p.stat().st_mtime):
        if total<=LIMIT:break
        total-=path.stat().st_size;path.unlink();removed.append(str(path.relative_to(root)))
    return dict(removed=removed,bytes=total,limit_bytes=LIMIT,over_limit=total>LIMIT)


if __name__=='__main__':print(json.dumps(cleanup(),ensure_ascii=False))
