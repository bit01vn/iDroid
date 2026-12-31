# SPDX-License-Identifier: GPL-3.0-or-later
"""Focused policy tests for report_boot60."""
import csv
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import report_boot60 as report
from test_report_boot90 import T0, fixture as base_fixture


def fixture(run: Path, phase: str, *, upper=None, swipe=True, logs=True, counters=True):
    d = base_fixture(run, phase, a_ns=T0 + 45_000_000_000,
                     b_ns=T0 + 50_000_000_000)
    p = d / "observation.json"
    obs = json.loads(p.read_text())
    obs["a"]["first"]["published_ns"] = T0 + 20_000_000_000
    upper = upper if upper is not None else T0 + 60_000_000_000
    obs["b"]["readiness_upper_bound_ns"] = upper
    obs["swipe_attempts"] = ([{"dispatch_ns": T0 + 47_000_000_000,
                               "completed_ns": T0 + 47_100_000_000,
                               "success": True}] if swipe else [])
    p.write_text(json.dumps(obs))
    p = d / "result.json"
    result = json.loads(p.read_text())
    result["home_response_ns"] = upper
    result.update(soak_started_ns=upper + 1_000_000_000,
                  soak_ends_at_ns=upper + 31_000_000_000,
                  soak_ended_ns=upper + 31_000_000_000)
    p.write_text(json.dumps(result))
    p = d / "metrics.jsonl.summary.json"
    summary = json.loads(p.read_text())
    summary["whole_run_cgroup_window"] = {
        "memory_events_delta": ({"max": 0, "oom": 0, "oom_kill": 0} if counters else {})}
    p.write_text(json.dumps(summary))
    if logs:
        (d / "ikernel.log").write_text("normal guest session\n")
        (d / "gpu-host.log").write_text("GPU session complete\n")
    return d


class Boot60Tests(unittest.TestCase):
    def test_exact_limit_passes_and_one_ns_over_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp) / "r1"
            fixture(run, "cold")
            self.assertEqual(report.phase_row(run, "cold")["pass"], "yes")
            p = run / "cold" / "observation.json"
            obs = json.loads(p.read_text())
            obs["b"]["readiness_upper_bound_ns"] += 1
            p.write_text(json.dumps(obs))
            p = run / "cold" / "result.json"
            result = json.loads(p.read_text())
            result["home_response_ns"] += 1
            p.write_text(json.dumps(result))
            row = report.phase_row(run, "cold")
            self.assertEqual((row["valid"], row["within_budget"], row["pass"]), ("yes", "no", "no"))

    def test_missing_real_upper_bound_is_invalid(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp) / "r1"
            fixture(run, "cold")
            p = run / "cold" / "observation.json"
            obs = json.loads(p.read_text())
            del obs["b"]["readiness_upper_bound_ns"]
            p.write_text(json.dumps(obs))
            self.assertIn("readiness_upper_bound", report.phase_row(run, "cold")["reason"])

    def test_bad_swipe_and_incomplete_soak_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp) / "r1"
            fixture(run, "cold", swipe=False)
            self.assertIn("swipe", report.phase_row(run, "cold")["reason"])
            fixture(run, "warm")
            p = run / "warm" / "result.json"
            result = json.loads(p.read_text())
            result["soak_ends_at_ns"] = result["soak_started_ns"] + 29_000_000_000
            p.write_text(json.dumps(result))
            self.assertIn("soak", report.phase_row(run, "warm")["reason"])

    def test_every_swipe_attempt_requires_ordered_timestamps(self):
        for attempts, message in (
                ([{"dispatch_ns": T0 + 47_000_000_000, "success": True}], "completed_ns"),
                ([{"dispatch_ns": True, "completed_ns": T0 + 47_000_000_000,
                   "success": True}], "dispatch_ns"),
                ([{"dispatch_ns": T0 + 47_000_000_000, "completed_ns": T0 + 48_000_000_000,
                   "success": True},
                  {"dispatch_ns": T0 + 47_500_000_000, "completed_ns": T0 + 49_000_000_000,
                   "success": True}], "chronological"),
                ([{"dispatch_ns": T0 + 47_000_000_000, "completed_ns": T0 + 51_000_000_000,
                   "success": True}], "after B")):
            with self.subTest(message=message), tempfile.TemporaryDirectory() as tmp:
                run = Path(tmp) / "r1"
                fixture(run, "cold")
                p = run / "cold" / "observation.json"
                obs = json.loads(p.read_text())
                obs["swipe_attempts"] = attempts
                p.write_text(json.dumps(obs))
                self.assertIn(message, report.phase_row(run, "cold")["reason"])

    def test_health_unknown_when_logs_or_memory_counters_missing(self):
        for options in ({"logs": False}, {"counters": False}):
            with self.subTest(options=options), tempfile.TemporaryDirectory() as tmp:
                run = Path(tmp) / "r1"
                fixture(run, "cold", **options)
                row = report.phase_row(run, "cold")
                self.assertEqual((row["valid"], row["healthy"], row["pass"]), ("yes", "unknown", "no"))

    def test_positive_memory_max_fails_health_but_shed_and_abort_are_diagnostic(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp) / "r1"
            fixture(run, "cold")
            (run / "cold" / "ikernel.log").write_text("shed at memory level; abort_with_payload\n")
            self.assertEqual(report.phase_row(run, "cold")["healthy"], "yes")
            p = run / "cold" / "metrics.jsonl.summary.json"
            summary = json.loads(p.read_text())
            summary["whole_run_cgroup_window"]["memory_events_delta"]["max"] = 1
            p.write_text(json.dumps(summary))
            row = report.phase_row(run, "cold")
            self.assertEqual((row["healthy"], row["pass"]), ("no", "no"))

    def test_watchdog_does_not_hide_fatal_or_memory_pressure(self):
        for log, counter in (("watchdog panic", None), ("watchdog", "oom")):
            with self.subTest(log=log, counter=counter), tempfile.TemporaryDirectory() as tmp:
                run = Path(tmp) / "r1"
                fixture(run, "cold")
                (run / "cold" / "ikernel.log").write_text(log + "\n")
                if counter:
                    p = run / "cold" / "metrics.jsonl.summary.json"
                    summary = json.loads(p.read_text())
                    summary["whole_run_cgroup_window"]["memory_events_delta"][counter] = 1
                    p.write_text(json.dumps(summary))
                row = report.phase_row(run, "cold")
                self.assertEqual(row["healthy"], "no")
                self.assertIn("watchdog", row["health_detail"])

    def test_health_scope_is_explicitly_limited(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp) / "r1"
            fixture(run, "cold")
            row = report.phase_row(run, "cold")
            self.assertIn("limited scan", row["health_scope"])

    def test_duplicate_paths_and_missing_warm_return_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp) / "same"
            fixture(run, "cold")
            out = __import__("io").StringIO()
            self.assertFalse(report.report([run, run / ".." / "same"], out))
            rows = list(csv.DictReader(out.getvalue().splitlines()))
            self.assertIn("duplicate", rows[-1]["reason"])
            self.assertEqual(report.phase_row(run, "warm")["valid"], "no")


if __name__ == "__main__":
    unittest.main()
