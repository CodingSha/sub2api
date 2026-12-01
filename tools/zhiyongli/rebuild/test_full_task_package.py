import json
import unittest

from .evidence import freeze_period
from .full_task_package import prepare, read
from . import test_evidence as fixtures


class FullTaskPackageTests(unittest.TestCase):
    def test_package_covers_every_source_record_and_is_signed(self):
        fixtures.EvidenceTests.setUp(self)
        try:
            scope = self.root / "period"
            freeze_period(self.root / "timeline.sqlite", self.root / "source.sqlite", scope,
                          "fixture", "2026-11-01T00:00:00+08:00",
                          "2026-12-01T00:00:00+08:00", [179, 230])
            package = prepare(scope, self.root / "package", max_chars=100, max_inputs=1)
            self.assertTrue(package["coverage"]["all_records"])
            self.assertEqual(package["coverage"]["records"], len(json.loads((scope / "manifest.json").read_text())["records"]))
            self.assertGreaterEqual(package["coverage"]["shards"], 1)
            self.assertEqual(read(self.root / "package")["sha256"], package["sha256"])
        finally:
            fixtures.EvidenceTests.tearDown(self)

    def test_existing_package_cannot_be_replaced(self):
        fixtures.EvidenceTests.setUp(self)
        try:
            scope = self.root / "period"
            freeze_period(self.root / "timeline.sqlite", self.root / "source.sqlite", scope,
                          "fixture", "2026-11-01T00:00:00+08:00",
                          "2026-12-01T00:00:00+08:00", [179, 230])
            target = self.root / "package"
            prepare(scope, target)
            with self.assertRaisesRegex(ValueError, "不能隐式覆盖"):
                prepare(scope, target)
        finally:
            fixtures.EvidenceTests.tearDown(self)


if __name__ == "__main__":
    unittest.main()
