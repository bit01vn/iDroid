# SPDX-License-Identifier: GPL-3.0-or-later
"""Unit tests for analyze_boot60_tcg_breakdown."""
from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

import analyze_boot60_tcg_breakdown as mod


def _format_bd_line(**kwargs: int) -> str:
    return " ".join(f"{key}={value}" for key, value in kwargs.items())


def _write_phase_fixtures(phase_dir: Path, start_ns: int, frame_1_ns: int, home_a_ns: int, pid: int) -> None:
    phase_dir.mkdir(parents=True, exist_ok=True)
    (phase_dir / "result.json").write_text(json.dumps({"start_ns": start_ns, "end_ns": home_a_ns + 1_000_000_000}))
    (phase_dir / "observation.json").write_text(
        json.dumps({"start_ns": start_ns, "a": {"confirmed": {"published_ns": home_a_ns}}})
    )
    (phase_dir / "metrics.jsonl.summary.json").write_text(
        json.dumps(
            {
                "window_monotonic_ns": {"start": start_ns},
                "frames": {"first_fresh_frame_monotonic_ns": frame_1_ns},
            }
        )
    )
    sample = {
        "monotonic_ns": frame_1_ns,
        "processes": {
            "SpringBoard": {
                "status": "observed",
                "pid": pid,
                "starttime": 100,
                "threads": [{"tid": pid, "thread_starttime": 100}],
            }
        },
    }
    (phase_dir / "metrics.boot90-profile.jsonl").write_text(json.dumps(sample) + "\n")


class TestAnalyzeBoot60TcgBreakdown(unittest.TestCase):
    def test_parse_breakdown_line_valid_and_invalid(self) -> None:
        line = _format_bd_line(
            pid=42,
            tid=42,
            monotonic_ns=1_000_000_000,
            tsc=2_000_000_000,
            exec_entries=10,
            exec_tsc=500,
            lookup_calls=20,
            lookup_misses=5,
            lookup_tsc=200,
            translate_count=5,
            translate_tsc=100,
            cap_flush_serial=1,
            cap_flush_queued=2,
            flush_tsc=50,
            inv_calls=3,
            inv_tsc=50,
            syscall_count=4,
            syscall_tsc=100,
        )
        parsed = mod.parse_breakdown_line(line)
        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertEqual(parsed["pid"], 42)
        self.assertEqual(parsed["syscall_tsc"], 100)
        self.assertIsNone(mod.parse_breakdown_line(""))
        self.assertIsNone(mod.parse_breakdown_line("pid=42 tid=42"))
        self.assertIsNone(mod.parse_breakdown_line(line.replace("tsc=2000000000", "tsc=abc")))

    def test_derive_tsc_hz(self) -> None:
        short_snaps = [
            {"monotonic_ns": 1_000_000_000, "tsc": 2_000_000_000},
            {"monotonic_ns": 1_500_000_000, "tsc": 3_000_000_000},
        ]
        self.assertIsNone(mod.derive_tsc_hz(short_snaps))

        long_snaps = [
            {"monotonic_ns": 1_000_000_000, "tsc": 2_000_000_000},
            {"monotonic_ns": 3_000_000_000, "tsc": 6_000_000_000},
        ]
        self.assertAlmostEqual(mod.derive_tsc_hz(long_snaps), 2_000_000_000.0)

    def test_analyze_phase_through_a_and_f_to_a(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            phase_dir = root / "cold"
            bd_dir = root / "bd"
            bd_dir.mkdir()
            pid = 123
            _write_phase_fixtures(
                phase_dir,
                start_ns=1_000_000_000,
                frame_1_ns=2_000_000_000,
                home_a_ns=4_500_000_000,
                pid=pid,
            )

            # TSC rate: 1 GHz (1 tsc tick per ns)
            lines = [
                # Ignored other thread
                _format_bd_line(
                    pid=pid, tid=999, monotonic_ns=2_000_000_000, tsc=2_000_000_000,
                    exec_entries=999, exec_tsc=999, lookup_calls=0, lookup_misses=0, lookup_tsc=0,
                    translate_count=0, translate_tsc=0, cap_flush_serial=0, cap_flush_queued=0, flush_tsc=0,
                    inv_calls=0, inv_tsc=0, syscall_count=0, syscall_tsc=0,
                ),
                # Snapshot at 2.0s (closest <= frame_1 at 2.5s)
                _format_bd_line(
                    pid=pid, tid=pid, monotonic_ns=2_000_000_000, tsc=2_000_000_000,
                    exec_entries=100, exec_tsc=1_000_000_000,
                    lookup_calls=20, lookup_misses=4, lookup_tsc=200_000_000,
                    translate_count=4, translate_tsc=300_000_000,
                    cap_flush_serial=1, cap_flush_queued=2, flush_tsc=100_000_000,
                    inv_calls=2, inv_tsc=100_000_000,
                    syscall_count=10, syscall_tsc=300_000_000,
                ),
                # Snapshot at 4.0s (latest <= home_a at 4.5s)
                _format_bd_line(
                    pid=pid, tid=pid, monotonic_ns=4_000_000_000, tsc=4_000_000_000,
                    exec_entries=250, exec_tsc=2_000_000_000,
                    lookup_calls=50, lookup_misses=10, lookup_tsc=450_000_000,
                    translate_count=10, translate_tsc=550_000_000,
                    cap_flush_serial=3, cap_flush_queued=5, flush_tsc=200_000_000,
                    inv_calls=5, inv_tsc=200_000_000,
                    syscall_count=25, syscall_tsc=600_000_000,
                ),
            ]
            (bd_dir / f"bd.{pid}").write_text("\n".join(lines) + "\n")

            report = mod.analyze_phase(phase_dir, bd_dir)
            self.assertEqual(report["status"], "observed")
            self.assertEqual(report["springboard_pid"], pid)
            self.assertAlmostEqual(report["tsc_hz"], 1_000_000_000.0)

            through_a = report["through_a"]
            self.assertAlmostEqual(through_a["total_accounted_s"], 4.0)
            self.assertAlmostEqual(through_a["percentages"]["exec_pct"], 50.0)
            self.assertEqual(through_a["counts"]["exec_entries"], 250)

            self.assertIn("tsc_wall_note", report)
            f_to_a = report["f_to_a"]
            self.assertEqual(f_to_a["status"], "observed")
            self.assertEqual(f_to_a["start_monotonic_ns"], 2_000_000_000)
            self.assertEqual(f_to_a["end_monotonic_ns"], 4_000_000_000)
            self.assertEqual(f_to_a["window_ns"], 2_500_000_000)
            self.assertEqual(f_to_a["covered_ns"], 2_000_000_000)
            self.assertAlmostEqual(f_to_a["coverage_ratio"], 0.8)
            self.assertEqual(f_to_a["uncovered_head_ns"], 0)
            self.assertEqual(f_to_a["uncovered_tail_ns"], 500_000_000)
            self.assertAlmostEqual(f_to_a["total_accounted_s"], 2.0)
            self.assertAlmostEqual(f_to_a["seconds"]["exec_s"], 1.0)
            self.assertAlmostEqual(f_to_a["percentages"]["exec_pct"], 50.0)
            self.assertAlmostEqual(f_to_a["percentages"]["syscall_pct"], 15.0)
            self.assertEqual(f_to_a["counts"]["exec_entries"], 150)

    def test_f_to_a_excludes_snapshot_before_frame_1_and_reports_coverage(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            phase_dir = root / "cold"
            bd_dir = root / "bd"
            bd_dir.mkdir()
            pid = 321
            _write_phase_fixtures(
                phase_dir,
                start_ns=1_000_000_000,
                frame_1_ns=2_500_000_000,
                home_a_ns=4_500_000_000,
                pid=pid,
            )
            lines = [
                # Before frame_1 (2.0s < 2.5s): must be excluded from f_to_a
                _format_bd_line(
                    pid=pid, tid=pid, monotonic_ns=2_000_000_000, tsc=2_000_000_000,
                    exec_entries=50, exec_tsc=500_000_000, lookup_calls=10, lookup_misses=1, lookup_tsc=100_000_000,
                    translate_count=1, translate_tsc=100_000_000, cap_flush_serial=1, cap_flush_queued=1, flush_tsc=50_000_000,
                    inv_calls=1, inv_tsc=50_000_000, syscall_count=2, syscall_tsc=100_000_000,
                ),
                # Inside window: 3.0s
                _format_bd_line(
                    pid=pid, tid=pid, monotonic_ns=3_000_000_000, tsc=3_000_000_000,
                    exec_entries=100, exec_tsc=1_000_000_000, lookup_calls=20, lookup_misses=2, lookup_tsc=200_000_000,
                    translate_count=2, translate_tsc=200_000_000, cap_flush_serial=2, cap_flush_queued=2, flush_tsc=100_000_000,
                    inv_calls=2, inv_tsc=100_000_000, syscall_count=4, syscall_tsc=200_000_000,
                ),
                # Inside window: 4.0s
                _format_bd_line(
                    pid=pid, tid=pid, monotonic_ns=4_000_000_000, tsc=4_000_000_000,
                    exec_entries=200, exec_tsc=1_500_000_000, lookup_calls=30, lookup_misses=3, lookup_tsc=300_000_000,
                    translate_count=3, translate_tsc=300_000_000, cap_flush_serial=3, cap_flush_queued=3, flush_tsc=150_000_000,
                    inv_calls=3, inv_tsc=150_000_000, syscall_count=6, syscall_tsc=300_000_000,
                ),
            ]
            (bd_dir / f"bd.{pid}").write_text("\n".join(lines) + "\n")
            report = mod.analyze_phase(phase_dir, bd_dir)
            f_to_a = report["f_to_a"]
            self.assertEqual(f_to_a["status"], "observed")
            self.assertEqual(f_to_a["start_monotonic_ns"], 3_000_000_000)
            self.assertEqual(f_to_a["end_monotonic_ns"], 4_000_000_000)
            self.assertEqual(f_to_a["window_ns"], 2_000_000_000)
            self.assertEqual(f_to_a["covered_ns"], 1_000_000_000)
            self.assertAlmostEqual(f_to_a["coverage_ratio"], 0.5)
            self.assertEqual(f_to_a["uncovered_head_ns"], 500_000_000)
            self.assertEqual(f_to_a["uncovered_tail_ns"], 500_000_000)
            self.assertEqual(f_to_a["counts"]["exec_entries"], 100)

    def test_f_to_a_rejects_negative_delta_or_counter_reset(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            phase_dir = root / "cold"
            bd_dir = root / "bd"
            bd_dir.mkdir()
            pid = 654
            _write_phase_fixtures(
                phase_dir,
                start_ns=1_000_000_000,
                frame_1_ns=2_000_000_000,
                home_a_ns=4_500_000_000,
                pid=pid,
            )
            lines = [
                _format_bd_line(
                    pid=pid, tid=pid, monotonic_ns=2_500_000_000, tsc=2_500_000_000,
                    exec_entries=200, exec_tsc=1_000_000_000, lookup_calls=20, lookup_misses=2, lookup_tsc=200_000_000,
                    translate_count=2, translate_tsc=200_000_000, cap_flush_serial=2, cap_flush_queued=2, flush_tsc=100_000_000,
                    inv_calls=2, inv_tsc=100_000_000, syscall_count=4, syscall_tsc=200_000_000,
                ),
                # Counter reset: exec_entries drops from 200 to 50
                _format_bd_line(
                    pid=pid, tid=pid, monotonic_ns=4_000_000_000, tsc=4_000_000_000,
                    exec_entries=50, exec_tsc=1_500_000_000, lookup_calls=30, lookup_misses=3, lookup_tsc=300_000_000,
                    translate_count=3, translate_tsc=300_000_000, cap_flush_serial=3, cap_flush_queued=3, flush_tsc=150_000_000,
                    inv_calls=3, inv_tsc=150_000_000, syscall_count=6, syscall_tsc=300_000_000,
                ),
            ]
            (bd_dir / f"bd.{pid}").write_text("\n".join(lines) + "\n")
            report = mod.analyze_phase(phase_dir, bd_dir)
            f_to_a = report["f_to_a"]
            self.assertEqual(f_to_a["status"], "invalid")
            self.assertEqual(f_to_a["error"], "negative_delta:exec_entries")

    def test_missing_breakdown_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            phase_dir = root / "warm"
            bd_dir = root / "bd"
            bd_dir.mkdir()
            _write_phase_fixtures(
                phase_dir,
                start_ns=1_000_000_000,
                frame_1_ns=2_000_000_000,
                home_a_ns=3_000_000_000,
                pid=555,
            )
            report = mod.analyze_phase(phase_dir, bd_dir)
            self.assertEqual(report["status"], "missing_breakdown_file")
            self.assertEqual(report["springboard_pid"], 555)

    def test_f_to_a_rejects_mid_window_reset(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            phase_dir = root / "cold"
            bd_dir = root / "bd"
            bd_dir.mkdir()
            pid = 777
            _write_phase_fixtures(
                phase_dir,
                start_ns=1_000_000_000,
                frame_1_ns=2_000_000_000,
                home_a_ns=6_000_000_000,
                pid=pid,
            )
            # 100 -> 200 -> 10 -> 150 (end > start, so only consecutive check catches it!)
            lines = [
                _format_bd_line(
                    pid=pid, tid=pid, monotonic_ns=2_500_000_000, tsc=2_500_000_000,
                    exec_entries=100, exec_tsc=100, lookup_calls=0, lookup_misses=0, lookup_tsc=0,
                    translate_count=0, translate_tsc=0, cap_flush_serial=0, cap_flush_queued=0, flush_tsc=0,
                    inv_calls=0, inv_tsc=0, syscall_count=0, syscall_tsc=0,
                ),
                _format_bd_line(
                    pid=pid, tid=pid, monotonic_ns=3_500_000_000, tsc=3_500_000_000,
                    exec_entries=200, exec_tsc=200, lookup_calls=0, lookup_misses=0, lookup_tsc=0,
                    translate_count=0, translate_tsc=0, cap_flush_serial=0, cap_flush_queued=0, flush_tsc=0,
                    inv_calls=0, inv_tsc=0, syscall_count=0, syscall_tsc=0,
                ),
                _format_bd_line(
                    pid=pid, tid=pid, monotonic_ns=4_500_000_000, tsc=4_500_000_000,
                    exec_entries=10, exec_tsc=300, lookup_calls=0, lookup_misses=0, lookup_tsc=0,
                    translate_count=0, translate_tsc=0, cap_flush_serial=0, cap_flush_queued=0, flush_tsc=0,
                    inv_calls=0, inv_tsc=0, syscall_count=0, syscall_tsc=0,
                ),
                _format_bd_line(
                    pid=pid, tid=pid, monotonic_ns=5_500_000_000, tsc=5_500_000_000,
                    exec_entries=150, exec_tsc=400, lookup_calls=0, lookup_misses=0, lookup_tsc=0,
                    translate_count=0, translate_tsc=0, cap_flush_serial=0, cap_flush_queued=0, flush_tsc=0,
                    inv_calls=0, inv_tsc=0, syscall_count=0, syscall_tsc=0,
                ),
            ]
            (bd_dir / f"bd.{pid}").write_text("\n".join(lines) + "\n")
            report = mod.analyze_phase(phase_dir, bd_dir)
            self.assertEqual(report["f_to_a"]["status"], "invalid")
            self.assertEqual(report["f_to_a"]["error"], "negative_delta:exec_entries")

    def test_f_to_a_rejects_duplicate_timestamp(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            phase_dir = root / "cold"
            bd_dir = root / "bd"
            bd_dir.mkdir()
            pid = 778
            _write_phase_fixtures(
                phase_dir,
                start_ns=1_000_000_000,
                frame_1_ns=2_000_000_000,
                home_a_ns=6_000_000_000,
                pid=pid,
            )
            lines = [
                _format_bd_line(
                    pid=pid, tid=pid, monotonic_ns=2_500_000_000, tsc=2_500_000_000,
                    exec_entries=100, exec_tsc=100, lookup_calls=0, lookup_misses=0, lookup_tsc=0,
                    translate_count=0, translate_tsc=0, cap_flush_serial=0, cap_flush_queued=0, flush_tsc=0,
                    inv_calls=0, inv_tsc=0, syscall_count=0, syscall_tsc=0,
                ),
                _format_bd_line(
                    pid=pid, tid=pid, monotonic_ns=3_500_000_000, tsc=3_500_000_000,
                    exec_entries=150, exec_tsc=200, lookup_calls=0, lookup_misses=0, lookup_tsc=0,
                    translate_count=0, translate_tsc=0, cap_flush_serial=0, cap_flush_queued=0, flush_tsc=0,
                    inv_calls=0, inv_tsc=0, syscall_count=0, syscall_tsc=0,
                ),
                _format_bd_line(
                    pid=pid, tid=pid, monotonic_ns=3_500_000_000, tsc=3_500_000_000,
                    exec_entries=160, exec_tsc=250, lookup_calls=0, lookup_misses=0, lookup_tsc=0,
                    translate_count=0, translate_tsc=0, cap_flush_serial=0, cap_flush_queued=0, flush_tsc=0,
                    inv_calls=0, inv_tsc=0, syscall_count=0, syscall_tsc=0,
                ),
                _format_bd_line(
                    pid=pid, tid=pid, monotonic_ns=5_500_000_000, tsc=5_500_000_000,
                    exec_entries=200, exec_tsc=400, lookup_calls=0, lookup_misses=0, lookup_tsc=0,
                    translate_count=0, translate_tsc=0, cap_flush_serial=0, cap_flush_queued=0, flush_tsc=0,
                    inv_calls=0, inv_tsc=0, syscall_count=0, syscall_tsc=0,
                ),
            ]
            (bd_dir / f"bd.{pid}").write_text("\n".join(lines) + "\n")
            report = mod.analyze_phase(phase_dir, bd_dir)
            self.assertEqual(report["f_to_a"]["status"], "invalid")
            self.assertEqual(report["f_to_a"]["error"], "non_increasing_monotonic_ns")


if __name__ == "__main__":
    unittest.main()
