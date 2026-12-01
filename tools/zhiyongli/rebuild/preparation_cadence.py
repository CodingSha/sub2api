"""按交付节点准备，避免每六小时复制整月索引和反复重评。"""
from datetime import datetime,time,timedelta


def due_round(kind,start,end,now,*,worktime=False):
    """周评三轮、月评两轮；封口后由正式队列处理，不再准备旧周期。"""
    begin=datetime.combine(start,time(),tzinfo=now.tzinfo)
    close=datetime.combine(end,time(),tzinfo=now.tzinfo)
    if now<begin or now>=close:return None
    if kind=='week':
        if worktime:
            from .worktime import working_dates
            moments=[datetime.combine(d,time(23),tzinfo=now.tzinfo) for d in working_dates(start,end)]
            return next((n for n in range(len(moments),0,-1) if now>=moments[n-1]),None)
        # 周一开始本周准备，周五刷新，周日18点补齐封口前事实。
        moments=[begin+timedelta(hours=23),begin+timedelta(days=4,hours=23),
                 begin+timedelta(days=6,hours=18)]
    elif kind=='month':
        if worktime:
            from .worktime import working_dates
            days=working_dates(start,end)
            if not days:return None
            last=days[-1];saturday=last-timedelta(days=(last.weekday()-5)%7)
            moments=[max(begin,datetime.combine(saturday,time(),tzinfo=now.tzinfo)),
                     datetime.combine(last,time(23),tzinfo=now.tzinfo)]
            return next((n for n in range(len(moments),0,-1) if now>=moments[n-1]),None)
        last=end-timedelta(days=1)
        saturday=last-timedelta(days=(last.weekday()-5)%7)
        # 最后一天再刷新一次，避免月底工作日的新数据全部留到封口后处理。
        final_hour=23 if last.weekday()<5 else 18
        moments=[max(begin,datetime.combine(saturday,time(),tzinfo=now.tzinfo)),
                 datetime.combine(last,time(final_hour),tzinfo=now.tzinfo)]
    else:raise ValueError('准备周期只支持周或月')
    return next((number for number in range(len(moments),0,-1) if now>=moments[number-1]),None)
