# SPDX-License-Identifier: GPL-3.0-or-later
"""Unit tests for analyze_boot60_critical_path.py."""
from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from analyze_boot60_critical_path import (
    analyze_run,
    compute_cpu_attribution,
    extract_cgroup_window,
    parse_psi_totals,
)


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def _make_sample(
    ts: int,
    *,
    usage_usec: int,
    throttled_usec: int,
    pgmajfault: int,
    mem_bytes: int,
    swap_bytes: int,
    some_total: int,
    full_total: int,
    runtime_delta: int | None = None,
    wait_delta: int | None = None,
) -> dict:
    thread = {
        "tid": 100,
        "thread_starttime": 10,
        "baseline": runtime_delta is None,
    }
    if runtime_delta is not None:
        thread["sched_runtime_ns_delta"] = runtime_delta
    if wait_delta is not None:
        thread["runqueue_wait_ns_delta"] = wait_delta
    return {
        "monotonic_ns": ts,
        "cgroup": {
            "cpu_stat": {
                "usage_usec": usage_usec,
                "user_usec": usage_usec // 2,
                "system_usec": usage_usec - (usage_usec // 2),
                "throttled_usec": throttled_usec,
                "nr_throttled": 1 if throttled_usec else 0,
            },
            "cpu_pressure": (
                f"some avg10=0.00 avg60=0.00 avg300=0.00 total={some_total}\n"
                f"full avg10=0.00 avg60=0.00 avg300=0.00 total={full_total}"
            ),
            "memory_stat_bytes": {
                "pgmajfault": pgmajfault,
                "workingset_refault_anon": pgmajfault * 2,
                "workingset_refault_file": pgmajfault * 3,
            },
            "memory_current_bytes": mem_bytes,
            "memory_swap_current_bytes": swap_bytes,
            "memory_events": {"max": 1, "oom": 0, "oom_kill": 0},
        },
        "processes": {
            "SpringBoard": {
                "status": "observed",
                "pid": 100,
                "starttime": 5,
                "threads": [thread],
            }
        },
    }


def _populate_phase(
    phase_dir: Path,
    *,
    t0: int,
    frame_1: int,
    home_a: int,
    home_b: int,
    runtime_ns: int,
    wait_ns: int,
    throttled_delta: int,
    pgmajfault_delta: int,
    shed_count: int,
    asd_count: int,
) -> None:
    _write_json(phase_dir / "result.json", {"start_ns": t0, "end_ns": home_b + 100})
    _write_json(
        phase_dir / "observation.json",
        {
            "start_ns": t0,
            "a": {"confirmed": {"published_ns": home_a}},
            "b": {"confirmed": {"published_ns": home_b}},
        },
    )
    _write_json(
        phase_dir / "metrics.jsonl.summary.json",
        {
            "window_monotonic_ns": {"start": t0},
            "frames": {"first_fresh_frame_monotonic_ns": frame_1},
        },
    )
    samples = [
        _make_sample(
            t0,
            usage_usec=100,
            throttled_usec=0,
            pgmajfault=1,
            mem_bytes=1000,
            swap_bytes=10,
            some_total=10,
            full_total=5,
        ),
        _make_sample(
            frame_1,
            usage_usec=300,
            throttled_usec=50,
            pgmajfault=3,
            mem_bytes=2000,
            swap_bytes=20,
            some_total=20,
            full_total=10,
        ),
        _make_sample(
            home_a,
            usage_usec=900,
            throttled_usec=50 + throttled_delta,
            pgmajfault=3 + pgmajfault_delta,
            mem_bytes=5000,
            swap_bytes=40,
            some_total=70,
            full_total=30,
            runtime_delta=runtime_ns,
            wait_delta=wait_ns,
        ),
    ]
    (phase_dir / "metrics.boot90-profile.jsonl").write_text(
        "\n".join(json.dumps(s) for s in samples) + "\n",
        encoding="utf-8",
    )
    log_lines = ["foo shed at memory level bar\n"] * shed_count
    log_lines += ["abort_with_payload (/usr/libexec/asd)\n"] * asd_count
    (phase_dir / "ikernel.log").write_text("".join(log_lines), encoding="utf-8")


class CriticalPathTests(unittest.TestCase):
    def test_parse_psi_totals(self) -> None:
        parsed = parse_psi_totals(
            "some avg10=0.00 avg60=0.00 avg300=0.00 total=91\n"
            "full avg10=0.00 avg60=0.00 avg300=0.00 total=42"
        )
        self.assertEqual(parsed, {"some_total": 91, "full_total": 42})
        self.assertEqual(parse_psi_totals(None), {"some_total": None, "full_total": None})

    def test_extract_cgroup_window(self) -> None:
        samples = [
            _make_sample(
                100,
                usage_usec=10,
                throttled_usec=5,
                pgmajfault=2,
                mem_bytes=100,
                swap_bytes=10,
                some_total=1,
                full_total=0,
            ),
            _make_sample(
                200,
                usage_usec=60,
                throttled_usec=25,
                pgmajfault=7,
                mem_bytes=500,
                swap_bytes=30,
                some_total=11,
                full_total=4,
            ),
        ]
        cg = extract_cgroup_window(samples, 100, 200)
        self.assertIsNotNone(cg)
        assert cg is not None
        self.assertEqual(cg["cpu_stat"]["usage_usec"], 50)
        self.assertEqual(cg["cpu_stat"]["throttled_usec"], 20)
        self.assertEqual(cg["cpu_pressure"], {"some_total": 10, "full_total": 4})
        self.assertEqual(cg["memory_stat_bytes"]["pgmajfault"], 5)
        self.assertEqual(cg["memory_current_bytes_max"], 500)
        self.assertEqual(cg["memory_swap_current_bytes_max"], 30)
        self.assertIsNone(extract_cgroup_window(samples, 300, 400))

    def test_cold_vs_warm_comparison(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = Path(tmp) / "P03"
            _populate_phase(
                run_dir / "cold",
                t0=1_000_000_000,
                frame_1=2_000_000_000,
                home_a=5_000_000_000,
                home_b=6_000_000_000,
                runtime_ns=1_200_000_000,
                wait_ns=300_000_000,
                throttled_delta=400,
                pgmajfault_delta=12,
                shed_count=3,
                asd_count=2,
            )
            _populate_phase(
                run_dir / "warm",
                t0=1_000_000_000,
                frame_1=1_500_000_000,
                home_a=3_500_000_000,
                home_b=4_000_000_000,
                runtime_ns=800_000_000,
                wait_ns=100_000_000,
                throttled_delta=100,
                pgmajfault_delta=2,
                shed_count=1,
                asd_count=0,
            )
            report = analyze_run(run_dir)
            diff = report["cold_minus_warm"]
            self.assertEqual(diff["t0_to_f_ns"], 500_000_000)
            self.assertEqual(diff["f_to_a_ns"], 1_000_000_000)
            self.assertEqual(diff["runtime_ns"], 400_000_000)
            self.assertEqual(diff["runqueue_ns"], 200_000_000)
            self.assertEqual(diff["residual_ns"], 400_000_000)
            self.assertEqual(diff["throttled_usec"], 300)
            self.assertEqual(diff["pgmajfault"], 10)
            self.assertEqual(diff["shed_lines"], 2)
            self.assertEqual(diff["asd_abort_lines"], 2)

    def test_missing_or_incomplete_phase(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = Path(tmp) / "P00"
            _populate_phase(
                run_dir / "cold",
                t0=1_000_000_000,
                frame_1=2_000_000_000,
                home_a=4_000_000_000,
                home_b=5_000_000_000,
                runtime_ns=500_000_000,
                wait_ns=100_000_000,
                throttled_delta=50,
                pgmajfault_delta=0,
                shed_count=0,
                asd_count=0,
            )
            # warm directory intentionally missing
            report = analyze_run(run_dir)
            self.assertEqual(report["cold"]["status"], "observed")
            self.assertEqual(report["warm"]["status"], "incomplete")
            self.assertIsNone(report["cold_minus_warm"]["f_to_a_ns"])
            self.assertIsNone(report["cold_minus_warm"]["shed_lines"])

    def test_cpu_attribution_per_process_threads_and_unattributed(self) -> None:
        s1 = _make_sample(
            1_100,
            usage_usec=1_000_000,
            throttled_usec=0,
            pgmajfault=0,
            mem_bytes=1000,
            swap_bytes=0,
            some_total=0,
            full_total=0,
        )
        s1["processes"]["SpringBoard"]["threads"].append(
            {"tid": 101, "thread_starttime": 11, "baseline": True}
        )
        s1["processes"]["backboardd"] = {
            "status": "observed",
            "pid": 200,
            "starttime": 8,
            "threads": [{"tid": 200, "thread_starttime": 12, "baseline": True}],
        }

        s2 = _make_sample(
            1_900,
            usage_usec=3_500_000,
            throttled_usec=0,
            pgmajfault=0,
            mem_bytes=1000,
            swap_bytes=0,
            some_total=0,
            full_total=0,
            runtime_delta=500_000_000,
            wait_delta=0,
        )
        s2["processes"]["SpringBoard"]["threads"].append(
            {
                "tid": 101,
                "thread_starttime": 11,
                "baseline": False,
                "sched_runtime_ns_delta": 250_000_000,
            }
        )
        s2["processes"]["backboardd"] = {
            "status": "observed",
            "pid": 200,
            "starttime": 8,
            "threads": [
                {
                    "tid": 200,
                    "thread_starttime": 12,
                    "baseline": False,
                    "sched_runtime_ns_delta": 750_000_000,
                }
            ],
        }

        attr = compute_cpu_attribution([s1, s2], 1_000, 2_000)
        self.assertIsNotNone(attr)
        self.assertEqual(attr["window_ns"], 1_000)
        self.assertEqual(attr["covered_ns"], 800)
        self.assertEqual(attr["uncovered_head_ns"], 100)
        self.assertEqual(attr["uncovered_tail_ns"], 100)
        self.assertEqual(attr["cgroup_usage_s"], 2.5)
        self.assertEqual(attr["tracked_processes"]["SpringBoard"]["main_thread_cpu_s"], 0.5)
        self.assertEqual(attr["tracked_processes"]["SpringBoard"]["worker_threads_cpu_s"], 0.25)
        self.assertEqual(attr["tracked_processes"]["backboardd"]["cpu_s"], 0.75)
        self.assertEqual(attr["tracked_process_cpu_s_sum"], 1.5)
        self.assertEqual(attr["unattributed_cgroup_cpu_s"], 1.0)

    def test_cpu_attribution_exited_and_restarted_process(self) -> None:
        s1 = _make_sample(
            1_000,
            usage_usec=100_000,
            throttled_usec=0,
            pgmajfault=0,
            mem_bytes=1000,
            swap_bytes=0,
            some_total=0,
            full_total=0,
        )
        s1["processes"]["asd"] = {
            "status": "observed",
            "pid": 300,
            "starttime": 20,
            "threads": [{"tid": 300, "thread_starttime": 21, "baseline": True}],
        }
        s2 = _make_sample(
            2_000,
            usage_usec=600_000,
            throttled_usec=0,
            pgmajfault=0,
            mem_bytes=1000,
            swap_bytes=0,
            some_total=0,
            full_total=0,
            runtime_delta=100_000_000,
            wait_delta=0,
        )
        s2["processes"]["SpringBoard"]["pid"] = 101
        s2["processes"]["SpringBoard"]["starttime"] = 99
        s2["processes"]["asd"] = {"status": "missing"}

        attr = compute_cpu_attribution([s1, s2], 1_000, 2_000)
        self.assertIsNotNone(attr)
        self.assertTrue(attr["tracked_processes"]["SpringBoard"]["restarted_mid_window"])
        self.assertEqual(attr["tracked_processes"]["SpringBoard"]["cpu_s"], 0.0)
        self.assertTrue(attr["tracked_processes"]["asd"]["exited_mid_window"])
        self.assertEqual(attr["unattributed_cgroup_cpu_s"], 0.5)

    def test_host_services_cpu_delta_pid_change_and_no_double_count(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            metrics_path = Path(tmp) / "metrics.jsonl"
            rows = [
                # Outside window (starts before 1000) - must be excluded
                {
                    "sample_start_monotonic_ns": 900,
                    "sample_end_monotonic_ns": 1_100,
                    "processes": {
                        "web-panel": {"pid": 10, "expected_identity": "b:1", "cpu_seconds": 1.0},
                    },
                },
                # Inside window [1000, 5000]
                {
                    "sample_start_monotonic_ns": 1_200,
                    "sample_end_monotonic_ns": 1_300,
                    "processes": {
                        "web-panel": {"pid": 10, "expected_identity": "b:1", "cpu_seconds": 2.0},
                        "gpu-host": {"pid": 20, "expected_identity": "b:2", "cpu_seconds": 5.0},
                        "host-audio": {"pid": 30, "expected_identity": "b:3", "cpu_seconds": 10.0},
                    },
                },
                {
                    "sample_start_monotonic_ns": 2_200,
                    "sample_end_monotonic_ns": 2_300,
                    "processes": {
                        "web-panel": {"pid": 10, "expected_identity": "b:1", "cpu_seconds": 2.5},
                        "gpu-host": {"pid": 20, "expected_identity": "b:2", "cpu_seconds": 6.5},
                        # PID changed (restart): must NOT bridge across 10.0 -> 0.5
                        "host-audio": {"pid": 31, "expected_identity": "b:4", "cpu_seconds": 0.5},
                    },
                },
                {
                    "sample_start_monotonic_ns": 4_200,
                    "sample_end_monotonic_ns": 4_300,
                    "processes": {
                        "web-panel": {"pid": 10, "expected_identity": "b:1", "cpu_seconds": 3.25},
                        "gpu-host": {"pid": 20, "expected_identity": "b:2", "cpu_seconds": 8.0},
                        "host-audio": {"pid": 31, "expected_identity": "b:4", "cpu_seconds": 1.0},
                    },
                },
            ]
            metrics_path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")

            s1 = _make_sample(
                1_000, usage_usec=100_000, throttled_usec=0, pgmajfault=0,
                mem_bytes=1000, swap_bytes=0, some_total=0, full_total=0,
            )
            s1["processes"]["gpu-host"] = {
                "status": "observed", "pid": 20, "starttime": 2,
                "threads": [{"tid": 20, "thread_starttime": 2, "baseline": True}],
            }
            s2 = _make_sample(
                5_000, usage_usec=600_000, throttled_usec=0, pgmajfault=0,
                mem_bytes=1000, swap_bytes=0, some_total=0, full_total=0,
                runtime_delta=100_000_000, wait_delta=0,
            )
            s2["processes"]["gpu-host"] = {
                "status": "observed", "pid": 20, "starttime": 2,
                "threads": [{"tid": 20, "thread_starttime": 2, "baseline": False, "sched_runtime_ns_delta": 50_000_000}],
            }

            attr = compute_cpu_attribution([s1, s2], 1_000, 5_000, metrics_path=metrics_path)
            host = attr["host_services_cpu"]
            self.assertEqual(host["status"], "observed")
            self.assertEqual(host["sample_count"], 3)
            self.assertEqual(host["coverage"]["covered_ns"], 3_100)
            self.assertEqual(host["coverage"]["uncovered_head_ns"], 200)
            self.assertEqual(host["coverage"]["uncovered_tail_ns"], 700)
            # Delta, not sum: web-panel (2.5-2.0)+(3.25-2.5) = 1.25
            self.assertEqual(host["services"]["web-panel"]["cpu_seconds_delta"], 1.25)
            # host-audio: only (1.0 - 0.5) = 0.5, identity_changes = 1
            self.assertEqual(host["services"]["host-audio"]["cpu_seconds_delta"], 0.5)
            self.assertEqual(host["services"]["host-audio"]["identity_changes"], 1)
            # gpu-host excluded from sum because it is in tracked_processes
            self.assertEqual(host["gpu_host_cpu_seconds_delta"], 3.0)
            self.assertTrue(host["services"]["gpu-host"]["excluded_from_sum"])
            self.assertEqual(host["host_services_cpu_sum"], 1.75)

    def test_host_services_cpu_unknown_when_fewer_than_two_samples(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            metrics_path = Path(tmp) / "metrics.jsonl"
            metrics_path.write_text(
                json.dumps({
                    "sample_start_monotonic_ns": 2_000,
                    "sample_end_monotonic_ns": 2_100,
                    "processes": {"web-panel": {"pid": 10, "expected_identity": "b:1", "cpu_seconds": 1.0}},
                }) + "\n",
                encoding="utf-8",
            )
            s1 = _make_sample(
                1_000, usage_usec=100_000, throttled_usec=0, pgmajfault=0,
                mem_bytes=1000, swap_bytes=0, some_total=0, full_total=0,
            )
            attr = compute_cpu_attribution([s1], 1_000, 5_000, metrics_path=metrics_path)
            self.assertEqual(attr["host_services_cpu"]["status"], "unknown")
            self.assertEqual(attr["host_services_cpu"]["sample_count"], 1)
            self.assertIsNone(attr["host_services_cpu"]["host_services_cpu_sum"])


if __name__ == "__main__":
    unittest.main()
