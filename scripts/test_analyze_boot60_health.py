# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for whole-session boot health evidence."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).with_name("analyze_boot60_health.py")


class HealthTest(unittest.TestCase):
    def test_logs_and_missing_artifacts(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp) / "one" / "run"
            cold = run / "cold"
            cold.mkdir(parents=True)
            (cold / "ikernel.log").write_text(
                "x shed at memory level 2\n"
                "shed at memory level 2\n"
                "abort_with_payload (/usr/libexec/asd)\n"
                "abort_with_payload (/usr/libexec/asd-helper)\n"
                "watchdog watchdog\nWATCHDOG\nwatchdogs\ncrashed\n")
            (cold / "gpu-host.log").write_text("quiesced (not clean)\n")
            delta = {"max": 0, "oom": 2, "other": {"status": "unknown"}}
            (cold / "metrics.jsonl.summary.json").write_text(json.dumps(
                {"whole_run_cgroup_window": {"memory_events_delta": delta}}))
            result = subprocess.run([sys.executable, str(SCRIPT), str(run)],
                                    check=True, capture_output=True, text=True)
            data = json.loads(result.stdout)["runs"][0]
            self.assertEqual(data["run_id"], str(run.resolve()))
            self.assertEqual(data["phases"]["cold"], {
                "shed_line_count": 1, "asd_abort_line_count": 1,
                "watchdog_regex_line_count": 2, "crash_regex_line_count": 1,
                "gpu_quiesced_not_clean": True, "memory_events_delta": delta})
            self.assertTrue(all(value is None for value in data["phases"]["warm"].values()))

    def test_empty_and_duplicate_runs(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp)
            (run / "cold").mkdir()
            (run / "cold" / "ikernel.log").write_text("")
            (run / "cold" / "gpu-host.log").write_text("")
            (run / "cold" / "metrics.jsonl.summary.json").write_text("{}")
            command = [sys.executable, str(SCRIPT)]
            data = json.loads(subprocess.check_output(command + [tmp], text=True))
            cold = data["runs"][0]["phases"]["cold"]
            self.assertEqual(cold["shed_line_count"], 0)
            self.assertIs(cold["gpu_quiesced_not_clean"], False)
            self.assertIsNone(cold["memory_events_delta"])
            self.assertNotEqual(subprocess.run(command + [tmp, tmp], capture_output=True).returncode, 0)


if __name__ == "__main__":
    unittest.main()
