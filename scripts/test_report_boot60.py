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
    obs["a"]["first"]["published_ns"] = T0 + 44_000_000_000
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

    def test_home_a_and_full_session_have_separate_budgets(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp) / "r1"
            fixture(run, "cold", upper=T0 + 65_000_000_000)
            row = report.phase_row(run, "cold")
            self.assertEqual((row["home_a_within_budget"], row["within_budget"],
                              row["full_interactive_within_budget"], row["pass"]),
                             ("yes", "no", "no", "no"))
            self.assertEqual((row["home_a_s"], row["home_b_s"], row["observer_u_s"]),
                             (45, 50, 65))
            self.assertEqual(row["services_alive"], "unknown")

    def test_missing_b_retains_primary_timing_and_independent_health(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp) / "r1"
            fixture(run, "cold")
            path = run / "cold" / "observation.json"
            obs = json.loads(path.read_text())
            obs["b"] = None
            path.write_text(json.dumps(obs))
            row = report.phase_row(run, "cold")
            self.assertEqual((row["valid"], row["home_a_within_budget"],
                              row["healthy"], row["full_interactive_within_budget"]),
                             ("no", "yes", "yes", "unknown"))

    def test_input_and_observer_delays_remain_separate(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp) / "r1"
            fixture(run, "cold")
            row = report.phase_row(run, "cold")
            self.assertEqual((row["a_to_input_dispatch_s"], row["last_dispatch_to_b_s"],
                              row["b_observer_delay_upper_s"]), (2, 3, 10))
            self.assertEqual(row["input_to_first_changed_frame_s"], "")
            self.assertEqual(row["a_observer_delay_s"], "")

    def test_boolean_exit_status_is_invalid(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp) / "r1"
            fixture(run, "cold")
            path = run / "cold" / "result.json"
            result = json.loads(path.read_text())
            result["collector_exit"] = False
            path.write_text(json.dumps(result))
            row = report.phase_row(run, "cold")
            self.assertEqual(row["valid"], "no")
            self.assertIn("exit status", row["reason"])

    def test_home_a_exact_boundary_and_one_nanosecond_over(self):
        for delta, expected in ((0, "yes"), (1, "no")):
            with self.subTest(delta=delta), tempfile.TemporaryDirectory() as tmp:
                run = Path(tmp) / "r1"
                fixture(run, "cold", upper=T0 + 70_000_000_000)
                op = run / "cold" / "observation.json"
                obs = json.loads(op.read_text())
                obs["a"]["confirmed"]["published_ns"] = T0 + 60_000_000_000 + delta
                obs["b"]["confirmed"]["published_ns"] = T0 + 65_000_000_000
                obs["swipe_attempts"][0].update(dispatch_ns=T0 + 62_000_000_000,
                                               completed_ns=T0 + 63_000_000_000)
                op.write_text(json.dumps(obs))
                rp = run / "cold" / "result.json"
                result = json.loads(rp.read_text())
                result["home_verification"]["b_confirmed_published_ns"] = T0 + 65_000_000_000
                rp.write_text(json.dumps(result))
                self.assertEqual(report.phase_row(run, "cold")["home_a_within_budget"], expected)

    def test_health_does_not_erase_primary_timing(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp) / "r1"
            fixture(run, "cold", logs=False)
            row = report.phase_row(run, "cold")
            self.assertEqual((row["home_a_within_budget"], row["healthy"], row["pass"]),
                             ("yes", "unknown", "no"))

    def test_duplicate_run_names_in_distinct_directories_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            runs = [Path(tmp) / parent / "same" for parent in ("one", "two")]
            for run in runs:
                fixture(run, "cold")
                fixture(run, "warm")
            out = __import__("io").StringIO()
            self.assertFalse(report.report(runs, out))
            rows = list(csv.DictReader(out.getvalue().splitlines()))
            self.assertIn("duplicate", rows[-1]["reason"])

    def test_missing_real_upper_bound_is_invalid(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp) / "r1"
            fixture(run, "cold")
            p = run / "cold" / "observation.json"
            obs = json.loads(p.read_text())
            del obs["b"]["readiness_upper_bound_ns"]
            p.write_text(json.dumps(obs))
            self.assertIn("readiness_upper_bound", report.phase_row(run, "cold")["reason"])

    def test_boolean_primary_timestamps_are_not_accepted(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp) / "r1"
            fixture(run, "cold")
            path = run / "cold" / "observation.json"
            obs = json.loads(path.read_text())
            obs["start_ns"] = True
            path.write_text(json.dumps(obs))
            row = report.phase_row(run, "cold")
            self.assertEqual(row["home_a_within_budget"], "unknown")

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

    def test_contradictory_first_and_confirmed_snapshots_are_rejected(self):
        cases = (
            ("a", {"stream": "other", "generation": 4, "revision": 9}),
            ("a", {"stream": "s1", "generation": 5, "revision": 9}),
            ("a", {"stream": "s1", "generation": 4, "revision": 11}),
            ("a", {"stream": "s1", "generation": 4, "revision": 10}),
            ("b", {"stream": "other", "generation": 4, "revision": 10}),
            ("b", {"stream": "s1", "generation": 5, "revision": 10}),
            ("b", {"stream": "s1", "generation": 4, "revision": 12}),
            ("b", {"stream": "s1", "generation": 4, "revision": 11}),
        )
        for target, patch in cases:
            with self.subTest(target=target, patch=patch), tempfile.TemporaryDirectory() as tmp:
                run = Path(tmp) / "r1"
                fixture(run, "cold")
                p = run / "cold" / "observation.json"
                obs = json.loads(p.read_text())
                if target == "a":
                    obs["a"]["first"].update(patch)
                else:
                    obs["b"]["first"] = {
                        "published_ns": obs["b"]["confirmed"]["published_ns"] - 1_000_000,
                        **patch,
                    }
                p.write_text(json.dumps(obs))
                row = report.phase_row(run, "cold")
                if target == "a":
                    self.assertNotEqual(row["home_a_within_budget"], "yes")
                self.assertEqual((row["valid"], row["pass"]), ("no", "no"))

    def test_home_a_cli_mode_separates_primary_acceptance_from_full_session(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp) / "r1"
            for phase in ("cold", "warm"):
                d = fixture(run, phase, upper=T0 + 65_000_000_000)
                p = d / "result.json"
                res = json.loads(p.read_text())
                res["host_services_enabled"] = True
                res["host_service_evidence"] = {
                    role: {"requested": True, "in_snapshot": True, "alive_before_stop": True}
                    for role in ("host-network", "host-audio")
                }
                p.write_text(json.dumps(res))
            out = __import__("io").StringIO()
            with __import__("contextlib").redirect_stdout(out):
                self.assertEqual(report.main(["--mode", "home-a", str(run)]), 0)
                self.assertEqual(report.main(["--mode", "full", str(run)]), 1)


if __name__ == "__main__":
    unittest.main()
