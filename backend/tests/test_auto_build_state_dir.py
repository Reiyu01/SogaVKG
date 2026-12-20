"""The auto-build tools keep their run records under tools/ and adopt records from the old per-user folder."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[2] / "tools"
sys.path.insert(0, str(TOOLS))
import bulk_auto_build as bulk  # noqa: E402
import drive_auto_build as drive  # noqa: E402


class AutoBuildStateDirTests(unittest.TestCase):
    def test_state_lives_under_tools(self):
        self.assertEqual(bulk.state_root(), TOOLS / "auto_build_state" / "runs")
        self.assertEqual(drive.RUN_ROOT, TOOLS / "auto_build_state" / "drive")

    def test_legacy_records_are_copied_once_and_kept(self):
        with tempfile.TemporaryDirectory() as temp:
            temp = Path(temp)
            legacy = temp / "xdg" / "sogavkg-auto-build"
            (legacy / "drive" / "runs").mkdir(parents=True)
            (legacy / "drive" / "runs" / "run-1.json").write_text("{}", encoding="utf-8")
            (legacy / "drive" / "build.lock").write_text("", encoding="utf-8")
            target = temp / "tools" / "auto_build_state"
            with patch.dict("os.environ", {"XDG_STATE_HOME": str(temp / "xdg")}), \
                    patch.object(bulk, "state_base", return_value=target):
                bulk.adopt_legacy_state()
                self.assertTrue((target / "drive" / "runs" / "run-1.json").exists())
                self.assertFalse((target / "drive" / "build.lock").exists())
                self.assertTrue((legacy / "drive" / "runs" / "run-1.json").exists())
                (target / "drive" / "runs" / "run-1.json").write_text('{"new": true}', encoding="utf-8")
                bulk.adopt_legacy_state()
                self.assertEqual((target / "drive" / "runs" / "run-1.json").read_text(encoding="utf-8"), '{"new": true}')

    def test_nothing_happens_without_legacy_records(self):
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / "tools" / "auto_build_state"
            with patch.dict("os.environ", {"XDG_STATE_HOME": str(Path(temp) / "none")}), \
                    patch.object(bulk, "state_base", return_value=target):
                bulk.adopt_legacy_state()
            self.assertFalse(target.exists())


if __name__ == "__main__":
    unittest.main()
