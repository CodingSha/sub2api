"""发布前保存公开修订指针，回退时保留全部报告、事实与执行记录。"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import tempfile

import psycopg


VERSION = 'zhiyongli-process-report-20261129.3'


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                    separators=(',', ':')).encode()).hexdigest()


def save(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=path.name + '.')
    try:
        with os.fdopen(descriptor, 'w') as output:
            json.dump(value, output, ensure_ascii=False, indent=2)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def identity(db):
    row = db.execute('SELECT current_database(),current_schema()').fetchone()
    return dict(host=db.info.host, port=db.info.port, database=row[0], schema=row[1])


def publications(db):
    rows = db.execute("""SELECT id,user_id,period_type,period_start::text,revision,
        md5(body::text),body->'process_report'->>'version' FROM zhiyongli_reports
        WHERE publication_status='published' ORDER BY user_id,period_type,period_start""").fetchall()
    return [dict(zip(('id', 'user_id', 'period_type', 'period_start', 'revision', 'body_md5', 'version'), row))
            for row in rows]


def scope(row):
    return row['user_id'], row['period_type'], row['period_start']


def snapshot(db):
    # 与应用导入/发布使用同一事务锁，确保水位与公开指针来自同一时刻。
    db.execute('SELECT pg_advisory_xact_lock(241241)')
    return dict(version=1, target=identity(db), publications=publications(db),
                max_report_id=db.execute('SELECT COALESCE(max(id),0) FROM zhiyongli_reports').fetchone()[0])


def plan(db, before):
    if identity(db) != before['target']:
        raise ValueError('快照与目标数据库/schema不一致')
    current = publications(db)
    prior = {scope(row): row for row in before['publications']}
    present = {scope(row): row for row in current}
    changes = []
    for key in prior.keys() | present.keys():
        old, new = prior.get(key), present.get(key)
        if old == new:
            continue
        if not new or new['id'] <= before['max_report_id'] or new['version'] != VERSION:
            raise ValueError('公开修订存在非本次正式流程的变动，须核对后重新制定回退计划')
        changes.append(dict(current=new, restore=old))
    changes.sort(key=lambda row: row['current']['id'])
    return dict(version=1, target=before['target'], before_sha256=digest(before),
                expected=current, restored=before['publications'], changes=changes)


def rollback(db, value):
    if identity(db) != value['target']:
        raise ValueError('回退计划与目标数据库/schema不一致')
    db.execute('SELECT pg_advisory_xact_lock(241241)')
    # 停止Worker后执行；表锁也阻止遗漏的队列更新或非应用路径并发改指针。
    db.execute('LOCK TABLE zhiyongli_reports,zhiyongli_jobs IN SHARE ROW EXCLUSIVE MODE')
    if db.execute("SELECT EXISTS(SELECT 1 FROM zhiyongli_jobs WHERE state='running')").fetchone()[0]:
        raise ValueError('仍有执行中的作业，先停止Worker并核对检查点')
    current = publications(db)
    if current == value['restored']:
        return dict(state='already_restored', reports=0)
    if current != value['expected']:
        raise ValueError('制定计划后公开修订发生变化，拒绝覆盖，请重新核对')
    for change in value['changes']:
        new, old = change['current'], change['restore']
        if old:
            row = db.execute("""SELECT user_id,period_type,period_start::text,revision,md5(body::text),
                publication_status FROM zhiyongli_reports WHERE id=%s FOR UPDATE""", (old['id'],)).fetchone()
            expected = (old['user_id'], old['period_type'], old['period_start'], old['revision'], old['body_md5'], 'superseded')
            if row != expected:
                raise ValueError('旧公开修订缺失、正文变化或状态异常，整次回退取消')
        db.execute("UPDATE zhiyongli_reports SET publication_status='superseded' WHERE id=%s", (new['id'],))
        if old:
            db.execute("UPDATE zhiyongli_reports SET publication_status='published' WHERE id=%s", (old['id'],))
    if publications(db) != value['restored']:
        raise ValueError('回退后公开指针对账不一致，整次事务取消')
    return dict(state='restored', reports=len(value['changes']))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['snapshot', 'plan-rollback', 'apply-rollback'])
    parser.add_argument('--dsn-file', type=Path, required=True)
    parser.add_argument('--input', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    # 连接文件绝不进入日志和回执；异常只记录类型，凭据留在私有目录。
    try:
        connection = psycopg.conninfo.conninfo_to_dict(args.dsn_file.read_text().strip())
        connection['options'] = connection.get('options', '') + ' -c lock_timeout=5s -c statement_timeout=30s'
        with psycopg.connect(**connection, connect_timeout=10) as db:
            value = json.loads(args.input.read_text()) if args.input else None
            if args.action != 'snapshot' and not value:
                raise ValueError('此操作需要输入快照或已复核的回退计划')
            result = snapshot(db) if args.action == 'snapshot' else plan(db, value) if args.action == 'plan-rollback' else rollback(db, value)
        save(args.output, result)
        print(json.dumps(dict(state='saved', action=args.action, changes=len(result.get('changes', [])))))
    except ValueError as error:
        raise SystemExit(str(error)) from None
    except Exception as error:
        raise SystemExit('数据库操作失败：' + type(error).__name__ + '；请在私有环境检查连接与服务状态') from None


if __name__ == '__main__':
    main()
