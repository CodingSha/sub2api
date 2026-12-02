"""巡检记录限额只处理本任务快照，保护latest及其他文件。"""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from . import monitor_retention as retention


class MonitorRetentionTests(unittest.TestCase):
    def test_expiry_quota_latest_and_other_files(self):
        with tempfile.TemporaryDirectory() as name:
            root=Path(name).resolve();now=datetime.now(timezone.utc)
            latest=root/'latest.json';latest.write_text('{"accounts":103,"checked_at":"observed"}')
            old=root/'20260101-old.json';old.write_text('old');os.utime(old,(0,0))
            recent=root/'20261202-recent.json';recent.write_text('x'*200)
            other=root/'user-notes.txt';other.write_text('keep')
            with patch.object(retention,'ROOT',root),patch.object(retention,'LIMIT',100):result=retention.cleanup(now=now)
            self.assertFalse(old.exists());self.assertFalse(recent.exists());self.assertTrue(latest.exists());self.assertTrue(other.exists())
            self.assertFalse(result['over_limit']);self.assertEqual(json.loads(next((root/'daily').glob('*.json')).read_text())['accounts'],103)

    def test_symlink_cannot_write_or_delete_other_directory(self):
        with tempfile.TemporaryDirectory() as name:
            root=Path(name).resolve();foreign=root/'other';foreign.mkdir();protected=foreign/'original';protected.write_text('keep')
            monitor=root/'monitor';monitor.mkdir();(monitor/'daily').symlink_to(foreign,target_is_directory=True)
            with patch.object(retention,'ROOT',monitor):
                with self.assertRaises(ValueError):retention.cleanup()
            self.assertEqual(protected.read_text(),'keep')
