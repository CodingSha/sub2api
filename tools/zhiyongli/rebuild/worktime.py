"""周/月共用的法定工作时段合同；日历缺年时报错，不猜测补班。"""
from datetime import date, datetime, time, timedelta, timezone
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path

from ..work_calendar import Calendar

VERSION = 'process-worktime-20261201.1'
TZ = timezone(timedelta(hours=8))
DEFAULT = Path(__file__).resolve().parents[3] / 'backend/internal/zhiyongli/process-calendar.json'


@lru_cache(maxsize=1)
def calendar():
    raw = Path(os.environ.get('ZHIYONGLI_PROCESS_CALENDAR', DEFAULT)).read_bytes()
    value = json.loads(raw)
    if value.get('version') != 'process-calendar-20261201.1':
        raise ValueError('工作时段日历版本未登记')
    return Calendar(value['documents']), hashlib.sha256(raw).hexdigest()


def working_dates(start, end):
    cal, _ = calendar()
    return [start + timedelta(days=n) for n in range((end-start).days)
            if cal.working(start + timedelta(days=n))]


def contract(start, end):
    if isinstance(start, str): start = date.fromisoformat(start[:10])
    if isinstance(end, str): end = date.fromisoformat(end[:10])
    return dict(version=VERSION, calendar_sha256=calendar()[1], timezone='Asia/Shanghai',
                start_time='08:00:00', end_time='18:00:00', boundary='[start,end)',
                working_dates=[str(d) for d in working_dates(start, end)],
                history_policy='latest_input_first_observed_v1')


def contains(scope, epoch):
    local = datetime.fromtimestamp(epoch, TZ)
    return str(local.date()) in scope['working_dates'] and time(8) <= local.time() < time(18)


def ready_at(start, end):
    days = working_dates(start, end)
    if not days:return None
    ready=datetime.combine(days[-1],time(23),TZ)
    next_month=(start.replace(day=28)+timedelta(days=4)).replace(day=1)
    if start.day==1 and end==next_month:
        return max(ready,datetime.combine(end,time(),TZ))
    return ready


def deadline(end):
    """自然周期结束后，下一有工作日的周首工作日08点；空周自动略过。"""
    cal, _ = calendar()
    while not cal.working(end): end += timedelta(days=1)
    return datetime.combine(end, time(8), TZ)
