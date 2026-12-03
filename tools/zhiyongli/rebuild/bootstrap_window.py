"""明确批准的单次白天补跑许可；限定轮次、原作业和期限。"""
from datetime import datetime,timedelta
import json
import os
import re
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
        if not isinstance(value,dict) or type(value.get('version')) is not int:return None
        base={'version','scope','week_start','not_before','expires_at'}
        if value.get('version')==1:
            if set(value)!=base or value['scope']!='first-week-preparation':return None
        elif value.get('version')==2:
            if set(value)!=base|{'round','scope_version','user_ids'} or value['scope']!='preparation-recovery':return None
            if type(value['round']) is not int or not 1<=value['round']<=7:return None
            if not isinstance(value['scope_version'],str) or not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9._-]{0,79}',value['scope_version']):return None
            ids=value['user_ids']
            if not isinstance(ids,list) or not ids or any(not isinstance(uid,str) or not re.fullmatch(r'[1-9][0-9]{0,17}',uid) for uid in ids) or len(set(ids))!=len(ids):return None
        else:return None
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
    bucket='week-'+value['week_start']+'-r'+str(value.get('round',1))
    if value['version']==2:bucket+='-'+value['scope_version']
    root=Path(state).resolve()/'preparation'/bucket
    target=Path(directory).resolve()
    if root.resolve()!=root or not target.is_relative_to(root):return False
    if value['version']==1:return True
    relative=target.relative_to(root)
    if not relative.parts or relative.parts[0] not in value['user_ids']:return False
    user_root=root/relative.parts[0]
    return user_root.resolve()==user_root
