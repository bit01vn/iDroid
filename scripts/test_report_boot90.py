# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for the read-only Linux x86 boot timing report."""
import csv
import json
from pathlib import Path
import tempfile
import unittest

import report_boot90 as report

T0 = 10_000_000_000


def fixture(root: Path, phase="cold", *, a_ns=T0 + 80_000_000_000,
            b_ns=T0 + 90_000_000_000, b=True, stream="s1", generation=4,
            exits=(0, 0, 0), soak=True, soak_fields=True):
    d = root / phase
    d.mkdir(parents=True)
    a = {"first": {"published_ns": T0 + 70_000_000_000},
         "confirmed": {"published_ns": a_ns, "stream": stream,
                       "generation": generation, "revision": 10}}
    bb = {"confirmed": {"published_ns": b_ns, "stream": stream,
                        "generation": generation, "revision": 11},
          "readiness_upper_bound_ns": b_ns + 1_000_000_000}
    observation = {"start_ns": T0, "outcome": "b_confirmed" if b else "timeout",
                   "a": a, "b": bb if b else None}
    result = {"start_ns": T0, "end_ns": T0 + 140_000_000_000,
              "first_frame_s": 45.0, "home_observation_outcome": "b_confirmed" if b else "timeout",
              "home_verification": {"outcome": "b_confirmed", "stream_id": stream,
                                    "connection_generation": generation,
                                    "b_confirmed_published_ns": b_ns},
              "start_exit": exits[0], "collector_exit": exits[1], "stop_exit": exits[2],
              "soak_completed": soak}
    if soak_fields:
        result.update(soak_started_ns=b_ns + 1_000_000_000,
                      soak_ends_at_ns=b_ns + 31_000_000_000,
                      soak_ended_ns=b_ns + 31_000_000_000)
    summary = {"window_monotonic_ns": {"start": T0},
               "first_connected_observation_after_launch_s_bounds": [2.0, 3.0],
               "frames": {"first_fresh_frame_monotonic_ns": T0 + 44_000_000_000}}
    for name, value in (("result.json", result), ("observation.json", observation),
                        ("metrics.jsonl.summary.json", summary)):
        (d / name).write_text(json.dumps(value))
    return d


class Boot90ReportTests(unittest.TestCase):
    def test_exactly_90_seconds_is_valid_and_keeps_frame_sources_distinct(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp) / "r1"
            fixture(run)
            row = report.phase_row(run, "cold")
            self.assertEqual(row["valid"], "yes")
            self.assertEqual(row["A_to_B"], 10.0)
            self.assertEqual(row["frame_encode"], 44.0)
            self.assertEqual(row["frame_poll"], 45.0)
            self.assertEqual(row["connected"], 2.0)

    def test_one_nanosecond_over_90_is_a_valid_measurement_that_misses_target(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp) / "r1"
            fixture(run, b_ns=T0 + 90_000_000_001)
            row = report.phase_row(run, "cold")
            self.assertEqual(row["valid"], "yes")
            self.assertEqual(row["reason"], "B_confirmed exceeds 90 s")
            self.assertEqual(row["B_confirmed"], 90.000000001)

    def test_reversed_timestamps_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp) / "r1"
            fixture(run, a_ns=T0 + 80_000_000_000, b_ns=T0 + 79_000_000_000)
            self.assertIn("not increasing", report.phase_row(run, "cold")["reason"])

    def test_stream_or_generation_change_is_rejected(self):
        for stream, generation in (("s2", 4), ("s1", 5)):
            with self.subTest(stream=stream, generation=generation), tempfile.TemporaryDirectory() as tmp:
                run = Path(tmp) / "r1"
                fixture(run)
                path = run / "cold" / "observation.json"
                data = json.loads(path.read_text())
                data["b"]["confirmed"]["stream"] = stream
                data["b"]["confirmed"]["generation"] = generation
                path.write_text(json.dumps(data))
                self.assertIn("stream or generation", report.phase_row(run, "cold")["reason"])

    def test_home_verification_must_confirm_matching_b_timestamp(self):
        cases = (("outcome", "a_confirmed"),
                 ("b_confirmed_published_ns", T0 + 89_000_000_000))
        for key, value in cases:
            with self.subTest(key=key), tempfile.TemporaryDirectory() as tmp:
                run = Path(tmp) / "r1"
                fixture(run)
                path = run / "cold" / "result.json"
                data = json.loads(path.read_text())
                data["home_verification"][key] = value
                path.write_text(json.dumps(data))
                row = report.phase_row(run, "cold")
                self.assertEqual(row["valid"], "no")
                self.assertIn("verification", row["reason"])

    def test_boolean_connection_generation_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp) / "r1"
            fixture(run, generation=True)
            row = report.phase_row(run, "cold")
            self.assertEqual(row["valid"], "no")
            self.assertIn("generation", row["reason"])

    def test_new_run_requires_completed_post_b_soak(self):
        changes = (
            {"soak_started_ns": T0 + 90_000_000_000},
            {"soak_ends_at_ns": T0 + 130_000_000_000},
            {"soak_ended_ns": T0 + 120_000_000_000},
        )
        for change in changes:
            with self.subTest(change=change), tempfile.TemporaryDirectory() as tmp:
                run = Path(tmp) / "r1"
                fixture(run)
                path = run / "cold" / "result.json"
                data = json.loads(path.read_text())
                data.update(change)
                path.write_text(json.dumps(data))
                row = report.phase_row(run, "cold")
                self.assertEqual(row["valid"], "no")
                self.assertIn("post-B soak", row["reason"])

    def test_legacy_run_is_valid_with_explicit_soak_limitation(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp) / "r1"
            fixture(run, soak_fields=False)
            row = report.phase_row(run, "cold")
            self.assertEqual(row["valid"], "yes")
            self.assertIn("legacy run: post-B soak timing unavailable", row["reason"])

    def test_missing_b_timeout_and_collector_failure_are_invalid(self):
        cases = (({"b": False}, "B was not confirmed"),
                 ({"exits": (0, -9, 0)}, "exit status"))
        for kwargs, expected in cases:
            with self.subTest(kwargs=kwargs), tempfile.TemporaryDirectory() as tmp:
                run = Path(tmp) / "r1"
                fixture(run, **kwargs)
                self.assertIn(expected, report.phase_row(run, "cold")["reason"])

    def test_missing_warm_phase_still_gets_a_csv_row(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp) / "r1"
            fixture(run)
            import io
            output = io.StringIO()
            report.report([run], output)
            rows = list(csv.DictReader(output.getvalue().splitlines()))
            self.assertEqual([r["phase"] for r in rows], ["cold", "warm"])
            self.assertEqual(rows[1]["valid"], "no")
            self.assertIn("result.json", rows[1]["reason"])


if __name__ == "__main__":
    unittest.main()
