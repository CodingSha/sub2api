"""明确批准的首周白天补跑许可；限本周首轮，过期自动失效。"""
from datetime import datetime,timedelta
import json
import os
from pathlib import Path
import stat
from zoneinfo import ZoneInfo

PERMIT='control/daytime-once.json'


def authorization(state,now):
    if state is None:return None
    try:
        path=Path(state)/PERMIT;info=path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_size>2048 or info.st_uid!=os.getuid() or stat.S_IMODE(info.st_mode) not in {0o400,0o600}:return None
        value=json.loads(path.read_text())
        if set(value)!={'version','scope','week_start','not_before','expires_at'} or value['version']!=1 or value['scope']!='first-week-preparation':return None
        start=datetime.fromisoformat(value['not_before']);end=datetime.fromisoformat(value['expires_at'])
        if start.utcoffset() is None or end.utcoffset() is None or not timedelta(0)<end-start<=timedelta(days=1):return None
        local=now.astimezone(ZoneInfo('Asia/Shanghai'))
        if value['week_start']!=(local.date()-timedelta(days=local.weekday())).isoformat() or not start<=now<end:return None
        return value
    except (OSError,ValueError,TypeError,KeyError):return None


def allowed(state,now,directory=None):
    value=authorization(state,now)
    if value is None:return False
    if directory is None:return True
    root=Path(state).resolve()/'preparation'/('week-'+value['week_start']+'-r1')
    return root.resolve()==root and Path(directory).resolve().is_relative_to(root)
