# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for whole-session boot health evidence."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).with_name("analyze_boot60_health.py")
sys.path.insert(0, str(SCRIPT.parent))
import analyze_boot60_health as health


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
                "gpu_quiesced_not_clean": True, "memory_events_delta": delta,
                "collector_error_attribution": {
                    "summary_panel_request_errors": None, "error_sample_count": None,
                    "by_interval": {"prestart": None, "active": None, "stopping": None,
                                    "poststop": None, "overlap_unknown": None},
                    "reason": "missing or invalid host start/stop timestamps; legacy interval attribution unknown"}})
            warm = data["phases"]["warm"]
            self.assertTrue(all(value is None for key, value in warm.items()
                                if key != "collector_error_attribution"))
            self.assertIsNone(warm["collector_error_attribution"]["error_sample_count"])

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
            self.assertTrue(all(value is None for value in
                                cold["collector_error_attribution"]["by_interval"].values()))
            self.assertNotEqual(subprocess.run(command + [tmp, tmp], capture_output=True).returncode, 0)

    def test_sample_error_intervals_and_boundary_overlap(self):
        marks = (100, 200, 250)
        cases = ((1, 100, "prestart"), (100, 200, "active"),
                 (200, 250, "stopping"), (250, 300, "poststop"),
                 (90, 110, "overlap_unknown"), (190, 210, "overlap_unknown"),
                 (240, 260, "overlap_unknown"))
        for start, end, expected in cases:
            with self.subTest(start=start, end=end):
                self.assertEqual(health.classify_sample(start, end, *marks), expected)

    def test_error_samples_are_attributed_but_whole_session_total_is_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            phase = Path(tmp) / "cold"
            phase.mkdir()
            (phase / "result.json").write_text(json.dumps({
                "host_start_ns": 100, "host_stop_ns": 200, "host_stop_complete_ns": 250}))
            rows = [
                {"sample_start_monotonic_ns": 10, "sample_end_monotonic_ns": 20,
                 "panel": {"unknown": "early"}},
                {"sample_start_monotonic_ns": 110, "sample_end_monotonic_ns": 120,
                 "panel": {"unknown": "active"}},
                {"sample_start_monotonic_ns": 195, "sample_end_monotonic_ns": 205,
                 "panel": {"unknown": "boundary"}},
                {"sample_start_monotonic_ns": 260, "sample_end_monotonic_ns": 270,
                 "panel": {"unknown": "late"}},
            ]
            (phase / "metrics.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows))
            (phase / "metrics.jsonl.summary.json").write_text(json.dumps({"panel_request_errors": 9}))
            result = health.collector_error_attribution(phase, json.loads((phase / "result.json").read_text()))
            self.assertEqual(result["summary_panel_request_errors"], 9)
            self.assertEqual(result["error_sample_count"], 4)
            self.assertEqual(result["by_interval"], {"prestart": 1, "active": 1, "stopping": 0,
                                                       "poststop": 1, "overlap_unknown": 1})

    def test_missing_samples_or_timestamps_are_unknown_not_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            phase = Path(tmp) / "cold"
            phase.mkdir()
            result = health.collector_error_attribution(phase, {})
            self.assertIsNone(result["error_sample_count"])
            self.assertTrue(all(value is None for value in result["by_interval"].values()))
            (phase / "metrics.jsonl").write_text(json.dumps({
                "sample_start_monotonic_ns": 1, "sample_end_monotonic_ns": 2,
                "panel": {"unknown": "error"}}) + "\n")
            result = health.collector_error_attribution(
                phase, {"host_start_ns": 5, "host_stop_ns": 6, "host_stop_complete_ns": 7})
            self.assertEqual(result["by_interval"]["prestart"], 1)
            self.assertEqual(result["summary_panel_request_errors"], None)


if __name__ == "__main__":
    unittest.main()
