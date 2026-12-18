"""在唯一 Worker 停止后只读核对回退边界，不写库或替换调度文件。"""
import argparse
from datetime import date, timedelta
import json
import os
from pathlib import Path


def schedule(config, periods, today):
    if config.get('version') != 4 or config.get('enabled') is not True:
        raise ValueError('须提供原启用的 v4 调度配置')
    week = date.fromisoformat(config['first_week'])
    month = date.fromisoformat(config['first_month'])
    if week.weekday() or month.day != 1 or month < week.replace(day=1):
        raise ValueError('原周月起点不正确')
    for kind, start, end, complete in sorted(periods):
        if not complete:
            raise ValueError('存在未完成、缺报告或规则冲突的登记周期，禁止重派')
        if kind == 'week' and start.weekday() == 0 and end == start + timedelta(days=7):
            week = max(week, end)
        elif kind == 'month' and start.day == 1 and end == (start.replace(day=28)+timedelta(days=4)).replace(day=1):
            month = max(month, end)
        else:
            raise ValueError('登记周期边界错误')
    if week > today:
        raise ValueError('本周已按 v116 封口，须等下一周再启用旧调度')
    if month < week.replace(day=1):
        raise ValueError('移动周起点会跳过尚未核清的月评，请先核对月交付')
    return dict(config, first_week=str(week), first_month=str(month))


def inspect(db, config):
    db.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
    today, = db.execute("SELECT (now() AT TIME ZONE 'Asia/Shanghai')::date").fetchone()
    raw = os.environ.get('ZHIYONGLI_EXCLUDED_USER_IDS', '')
    excluded = [int(s) for s in raw.split(',')] if raw else []
    if len(set(excluded)) != len(excluded) or any(not 0 < uid < 2**63 for uid in excluded):
        raise ValueError('个人排除配置有误')
    # 旧调度从首周开始补排。任何已发布的登记周期都不能重新派给 PMJE。
    rows = db.execute("""WITH periods AS (
        SELECT period_type,period_start,period_end FROM zhiyongli_jobs WHERE rules_version='reviewed:v116'
        UNION SELECT period_type,period_start,period_end FROM zhiyongli_reports
            WHERE body #>> '{policy_versions,rules}'='reviewed:v116' AND publication_status='published'
    ) SELECT p.period_type,p.period_start,p.period_end,
        array_agg(DISTINCT j.user_id ORDER BY j.user_id) = ARRAY(
            SELECT u.id FROM users u WHERE u.deleted_at IS NULL AND u.id <> ALL(%s::bigint[])
            AND NOT EXISTS (SELECT 1 FROM audit_whitelist_users w WHERE w.user_id=u.id) ORDER BY u.id)
        AND bool_and(j.id IS NOT NULL AND j.state='completed' AND j.rules_version='reviewed:v116'
            AND j.period_end=p.period_end AND r.id IS NOT NULL AND r.period_end=p.period_end
            AND (r.body #>> '{policy_versions,rules}') IS NOT DISTINCT FROM 'reviewed:v116')
        FROM periods p LEFT JOIN zhiyongli_jobs j USING(period_type,period_start)
        LEFT JOIN zhiyongli_reports r ON r.user_id=j.user_id AND r.period_type=p.period_type
             AND r.period_start=p.period_start AND r.publication_status='published'
        GROUP BY p.period_type,p.period_start,p.period_end""", (excluded,)).fetchall()
    return schedule(config, rows, today)


if __name__ == '__main__':
    import psycopg
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--schedule', type=Path, required=True)
    parser.add_argument('--product-dsn-file', type=Path, required=True)
    args = parser.parse_args()
    with psycopg.connect(args.product_dsn_file.read_text().strip(), connect_timeout=10) as db:
        proposed = inspect(db, json.loads(args.schedule.read_text()))
    print(json.dumps(dict(proposed_schedule=proposed, applied=False)))
