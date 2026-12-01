"""仅在显式本机隔离库演练真实事务回退，不修改整批验收schema。"""
import importlib.util
import json
import os
from pathlib import Path
import time
import unittest

import psycopg
from psycopg import sql

spec = importlib.util.spec_from_file_location('publications', Path(__file__).with_name('publications.py'))
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class RollbackTests(unittest.TestCase):
    def setUp(self):
        config = os.environ.get('ZHIYONGLI_PRODUCTION_ACCEPTANCE_CONFIG')
        if not config:
            self.skipTest('需要显式本机隔离库配置')
        connection = psycopg.conninfo.conninfo_to_dict(json.loads(Path(config).read_text())['dsn'])
        if connection.get('host') != '127.0.0.1' or connection.get('port') != '55429':
            self.fail('仅允许本任务55429隔离库')
        self.db = psycopg.connect(**connection, autocommit=True)
        self.schema = 'zy_rollback_' + str(time.time_ns())
        self.db.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(self.schema)))
        self.db.execute(sql.SQL('SET search_path TO {}').format(sql.Identifier(self.schema)))
        self.db.execute("""CREATE TABLE zhiyongli_jobs(state text);
            CREATE TABLE zhiyongli_reports(id bigserial PRIMARY KEY,user_id bigint,period_type text,
                period_start date,revision int,body jsonb,publication_status text,published_at timestamptz DEFAULT now());
            CREATE UNIQUE INDEX current_publication ON zhiyongli_reports(user_id,period_type,period_start)
                WHERE publication_status='published'""")
        self.db.execute("""INSERT INTO zhiyongli_reports(user_id,period_type,period_start,revision,body,publication_status)
            VALUES(1,'week','2026-11-23',1,'{}','published')""")
        with self.db.transaction():
            self.before = module.snapshot(self.db)
        self.db.execute("UPDATE zhiyongli_reports SET publication_status='superseded'")
        body = json.dumps(dict(process_report=dict(version=module.VERSION)))
        for user in [1, 2]:
            self.db.execute("""INSERT INTO zhiyongli_reports(user_id,period_type,period_start,revision,body,publication_status)
                VALUES(%s,'week','2026-11-23',2,%s::jsonb,'published')""", (user, body))
        self.value = module.plan(self.db, self.before)

    def tearDown(self):
        if hasattr(self, 'db'):
            self.db.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(self.schema)))
            self.db.close()

    def test_restores_old_pointer_and_removes_new_publication_idempotently(self):
        timestamp = self.db.execute('SELECT published_at FROM zhiyongli_reports WHERE id=1').fetchone()[0]
        with self.db.transaction():
            self.assertEqual(module.rollback(self.db, self.value), dict(state='restored', reports=2))
        with self.db.transaction():
            self.assertEqual(module.rollback(self.db, self.value)['state'], 'already_restored')
        self.assertEqual(module.publications(self.db), self.before['publications'])
        self.assertEqual(self.db.execute('SELECT count(*) FROM zhiyongli_reports').fetchone()[0], 3)
        self.assertEqual(self.db.execute('SELECT published_at FROM zhiyongli_reports WHERE id=1').fetchone()[0], timestamp)

    def test_concurrent_publication_change_is_rejected(self):
        self.db.execute("UPDATE zhiyongli_reports SET body=body||'{\"changed\":true}'::jsonb WHERE id=3")
        with self.assertRaisesRegex(ValueError, '发生变化'), self.db.transaction():
            module.rollback(self.db, self.value)
        self.assertEqual(len(module.publications(self.db)), 2)

    def test_failure_halfway_rolls_back_every_pointer(self):
        self.db.execute("UPDATE zhiyongli_reports SET body='{\"changed\":true}' WHERE id=1")
        with self.assertRaisesRegex(ValueError, '旧公开修订'), self.db.transaction():
            module.rollback(self.db, self.value)
        self.assertEqual(module.publications(self.db), self.value['expected'])

    def test_running_worker_is_rejected(self):
        self.db.execute("INSERT INTO zhiyongli_jobs VALUES('running')")
        with self.assertRaisesRegex(ValueError, '仍有执行中'), self.db.transaction():
            module.rollback(self.db, self.value)


if __name__ == '__main__':
    unittest.main()
