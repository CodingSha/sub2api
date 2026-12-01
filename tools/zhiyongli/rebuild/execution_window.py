"""按现有单执行槽和业务时间窗口判断全量回填与周期增量是否可交付。"""
from __future__ import annotations

import math
from datetime import time
from zoneinfo import ZoneInfo


NIGHT_START = time(23, 0)
NIGHT_END = time(9, 0)
WEEKEND_HOURS = 48
WEEKDAY_NIGHTS = 5
# 周一23:00至下周一09:00：四个10小时夜间、周五1小时、周末48小时及封口后9小时。
# 周六凌晨不重复计入周五夜间；封口后9小时用于补齐周日增量和最终发布。
WEEKLY_AVAILABLE_HOURS = 4 * 10 + 1 + WEEKEND_HOURS + 9


def estimate(*, candidate_inputs, candidate_chars, requests_per_input,
             seconds_per_request, available_hours=WEEKLY_AVAILABLE_HOURS):
    """估算一批事实分析的活跃时间，并标记是否应转为增量计划。"""
    for value in (candidate_inputs, candidate_chars, requests_per_input, seconds_per_request, available_hours):
        if not isinstance(value, (int, float)) or value < 0:
            raise ValueError("容量参数必须为非负数")
    requests = math.ceil(candidate_inputs * requests_per_input)
    active_seconds = requests * seconds_per_request
    capacity_seconds = available_hours * 3600
    return dict(candidate_inputs=int(candidate_inputs), candidate_chars=int(candidate_chars),
                estimated_requests=requests, active_seconds=round(active_seconds, 3),
                active_hours=round(active_seconds / 3600, 3), available_hours=available_hours,
                fits_window=active_seconds <= capacity_seconds,
                recommendation="incremental_delta" if active_seconds > capacity_seconds else "eligible_for_window")


def weekly_window():
    return dict(weekday_start="23:00", weekday_end="09:00", weekday_nights=5,
                weekend_hours=WEEKEND_HOURS, available_hours=WEEKLY_AVAILABLE_HOURS,
                seal="周日24:00", deadline="周一09:00前", timezone="Asia/Shanghai")


def allowed_at(moment):
    """真实执行时段取并集，周末全天可用，工作日仅23:00至次日09:00。"""
    if moment.tzinfo is None:raise ValueError('执行时刻须明确时区')
    local=moment.astimezone(ZoneInfo('Asia/Shanghai'))
    return local.weekday()>=5 or local.time()>=NIGHT_START or local.time()<NIGHT_END


def phase_capacity(jobs,*,phase_minutes=15,maximum_attempts=2,available_hours=WEEKLY_AVAILABLE_HOURS):
    if type(jobs) is not int or jobs<0:raise ValueError('作业数须为非负整数')
    if type(maximum_attempts) is not int or not 1<=maximum_attempts<=2:raise ValueError('最多预留原预算内的一次续跑')
    maximum=jobs*phase_minutes*maximum_attempts/60
    return dict(jobs=jobs,maximum_model_phase_minutes=phase_minutes,maximum_attempts=maximum_attempts,
        first_attempt_hours=jobs*phase_minutes/60,maximum_model_hours=maximum,
        available_hours=available_hours,model_phases_fit=maximum<=available_hours,
        limitation='包含一次原累计请求预算内的续跑预留；索引、报告和共享模型吞吐另据实测记录，不等于全员评分成功。')


__all__ = ["estimate", "weekly_window", "allowed_at", "phase_capacity", "WEEKLY_AVAILABLE_HOURS"]
