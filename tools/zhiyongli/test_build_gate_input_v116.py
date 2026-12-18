import json
import tempfile
import unittest
from pathlib import Path

from .build_gate_input_v116 import build


class BuildGateInputV116Tests(unittest.TestCase):
    def test_rejects_mixed_candidate_versions(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            values = {
                "queue": {"version": "v116", "runtime_source_root": "/runtime", "rows": []},
                "shadow": {"version": "v115", "runtime_source_root": "/runtime"},
                "c": {"candidate_version": "v116"},
                "d": {"candidate_version": "v116", "source_commit": "clean", "clean_snapshot_commit": "clean"},
            }
            paths = {}
            for key, value in values.items():
                path = root / (key + ".json")
                path.write_text(json.dumps(value))
                paths[key] = path
            with self.assertRaisesRegex(ValueError, "shadow_version_mismatch"):
                build(paths["queue"], paths["shadow"], paths["c"], paths["d"])


if __name__ == "__main__":
    unittest.main()
