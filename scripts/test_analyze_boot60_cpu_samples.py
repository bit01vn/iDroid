# SPDX-License-Identifier: GPL-3.0-or-later
"""Unit tests for analyze_boot60_cpu_samples."""
from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from analyze_boot60_cpu_samples import (
    analyze_phase,
    categorize_symbol,
    load_smp_data,
    parse_pc_line,
    parse_summary_line,
    resolve_symbol,
    summarize_counts,
    summary_delta,
    symbolize_pcs,
)


def _write_phase_metadata(
    phase_dir: Path,
    *,
    start_ns: int = 1000,
    frame_1_ns: int = 2000,
    home_a_ns: int = 5000,
    springboard_pid: int = 42,
) -> None:
    phase_dir.mkdir(parents=True, exist_ok=True)
    (phase_dir / "result.json").write_text(json.dumps({"start_ns": start_ns}))
    (phase_dir / "observation.json").write_text(
        json.dumps({"start_ns": start_ns, "a": {"confirmed": {"published_ns": home_a_ns}}})
    )
    (phase_dir / "metrics.jsonl.summary.json").write_text(
        json.dumps({
            "window_monotonic_ns": {"start": start_ns},
            "frames": {"first_fresh_frame_monotonic_ns": frame_1_ns},
        })
    )
    sample = {
        "monotonic_ns": start_ns + 100,
        "processes": {
            "SpringBoard": {
                "status": "observed",
                "pid": springboard_pid,
                "starttime": 1,
                "threads": [{"tid": springboard_pid, "thread_starttime": 1}],
            }
        },
    }
    (phase_dir / "metrics.boot90-profile.jsonl").write_text(json.dumps(sample) + "\n")


class TestAnalyzeBoot60CpuSamples(unittest.TestCase):
    def test_parse_summary_and_pc_lines(self) -> None:
        summary_line = (
            "smp_summary pid=42 tid=42 monotonic_ns=2000 "
            "total=100 jit=60 qemu=35 other=5 overflow=2 elf_bias=0x400000"
        )
        parsed_summary = parse_summary_line(summary_line)
        self.assertEqual(
            parsed_summary,
            {
                "pid": 42,
                "tid": 42,
                "monotonic_ns": 2000,
                "total": 100,
                "jit": 60,
                "qemu": 35,
                "other": 5,
                "overflow": 2,
                "elf_bias": 0x400000,
            },
        )

        pc_line = "smp_pc pid=42 tid=42 monotonic_ns=2000 off=0x1234 count=17"
        parsed_pc = parse_pc_line(pc_line)
        self.assertEqual(
            parsed_pc,
            {
                "pid": 42,
                "tid": 42,
                "monotonic_ns": 2000,
                "off": 0x1234,
                "count": 17,
            },
        )

        self.assertIsNone(parse_summary_line("smp_summary pid=42 tid=bad"))
        self.assertIsNone(parse_pc_line("smp_pc pid=42 off=0x1"))
        self.assertIsNone(parse_summary_line("other_prefix pid=42"))

        summary_with_jmp = (
            "smp_summary pid=42 tid=42 monotonic_ns=2000 "
            "total=100 jit=60 qemu=35 other=5 overflow=2 elf_bias=0x400000 "
            "jmp_hits=900 jmp_misses=100"
        )
        parsed_with_jmp = parse_summary_line(summary_with_jmp)
        self.assertIsNotNone(parsed_with_jmp)
        assert parsed_with_jmp is not None
        self.assertEqual(parsed_with_jmp["jmp_hits"], 900)
        self.assertEqual(parsed_with_jmp["jmp_misses"], 100)
        jmp_summary = summarize_counts(summary_delta(parsed_with_jmp, None))
        self.assertAlmostEqual(jmp_summary["jmp_hit_rate"], 90.0)

    def test_f_to_a_summary_delta_and_percentages(self) -> None:
        start = {"total": 100, "jit": 60, "qemu": 30, "other": 10, "overflow": 1}
        end = {"total": 300, "jit": 160, "qemu": 110, "other": 30, "overflow": 4}
        delta = summary_delta(end, start)
        self.assertEqual(delta, {"total": 200, "jit": 100, "qemu": 80, "other": 20, "overflow": 3})
        summarized = summarize_counts(delta)
        self.assertAlmostEqual(summarized["jit_pct"], 50.0)
        self.assertAlmostEqual(summarized["qemu_pct"], 40.0)
        self.assertAlmostEqual(summarized["other_pct"], 10.0)

        zero_summarized = summarize_counts({"total": 0, "jit": 0, "qemu": 0, "other": 0, "overflow": 0})
        self.assertIsNone(zero_summarized["jit_pct"])

    def test_symbol_resolution_and_categorization(self) -> None:
        symbols = [
            (0x1000, "helper_neon_add"),
            (0x2000, "tcg_gen_code"),
            (0x3000, "do_syscall"),
            (0x4000, "cpu_tb_exec"),
            (0x5000, "some_misc_func"),
        ]
        self.assertEqual(resolve_symbol(symbols, 0x1050), "helper_neon_add")
        self.assertEqual(resolve_symbol(symbols, 0x2000), "tcg_gen_code")
        self.assertEqual(resolve_symbol(symbols, 0x0500), "0x500")

        self.assertEqual(categorize_symbol("helper_neon_add"), "helpers")
        self.assertEqual(categorize_symbol("tcg_gen_code"), "tcg_codegen")
        self.assertEqual(categorize_symbol("tb_gen_code"), "tcg_codegen")
        self.assertEqual(categorize_symbol("do_syscall"), "syscall")
        self.assertEqual(categorize_symbol("cpu_tb_exec"), "exec_lookup")
        self.assertEqual(categorize_symbol("tb_lookup"), "exec_lookup")
        self.assertEqual(categorize_symbol("some_misc_func"), "other_qemu")

        pc_entries = [
            {"off": 0x1010, "count": 20},
            {"off": 0x2010, "count": 10},
            {"off": 0x3010, "count": 5},
            {"off": 0x4010, "count": 12},
            {"off": 0x5010, "count": 3},
        ]
        categories, top_functions = symbolize_pcs(pc_entries, total_samples=100, symbols=symbols)
        self.assertEqual(categories["helpers"]["count"], 20)
        self.assertAlmostEqual(categories["helpers"]["pct_of_total"], 20.0)
        self.assertEqual(categories["tcg_codegen"]["count"], 10)
        self.assertEqual(categories["syscall"]["count"], 5)
        self.assertEqual(categories["exec_lookup"]["count"], 12)
        self.assertEqual(categories["other_qemu"]["count"], 3)
        self.assertEqual(top_functions[0]["symbol"], "helper_neon_add")
        self.assertEqual(top_functions[0]["count"], 20)

    def test_analyze_phase_missing_smp_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            phase_dir = root / "cold"
            bd_dir = root / "bd"
            bd_dir.mkdir()
            _write_phase_metadata(phase_dir, springboard_pid=42)

            report = analyze_phase(phase_dir, bd_dir)
            self.assertEqual(report["status"], "missing_smp_file")
            self.assertEqual(report["springboard_pid"], 42)

    def test_analyze_phase_observed_with_symbols(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            phase_dir = root / "cold"
            bd_dir = root / "bd"
            bd_dir.mkdir()
            _write_phase_metadata(phase_dir, start_ns=1000, frame_1_ns=2000, home_a_ns=5000, springboard_pid=42)

            smp_content = "\n".join([
                "smp_summary pid=42 tid=42 monotonic_ns=2100 total=100 jit=60 qemu=30 other=10 overflow=0 elf_bias=0x0",
                "smp_pc pid=42 tid=42 monotonic_ns=2100 off=0x1000 count=30",
                "smp_summary pid=42 tid=99 monotonic_ns=4500 total=999 jit=999 qemu=0 other=0 overflow=0 elf_bias=0x0",
                "smp_summary pid=42 tid=42 monotonic_ns=4800 total=300 jit=160 qemu=110 other=30 overflow=2 elf_bias=0x0",
                "smp_pc pid=42 tid=42 monotonic_ns=4800 off=0x1020 count=80",
                "smp_pc pid=42 tid=42 monotonic_ns=4800 off=0x2010 count=20",
            ]) + "\n"
            (bd_dir / "smp.42").write_text(smp_content)

            fake_symbols = [(0x1000, "helper_foo"), (0x2000, "tcg_opt")]
            with patch("analyze_boot60_cpu_samples.load_nm_symbols", return_value=fake_symbols):
                report = analyze_phase(phase_dir, bd_dir, qemu_binary=root / "qemu")

            self.assertEqual(report["status"], "observed")
            self.assertEqual(report["snapshot_count"], 2)
            self.assertEqual(report["pc_table_scope"], "cumulative_through_a")
            self.assertEqual(len(report["caveats"]), 4)
            self.assertEqual(report["cumulative_through_a"]["total"], 300)
            self.assertEqual(report["cumulative_through_a"]["pc_table_accounted_samples"], 100)
            self.assertEqual(report["cumulative_through_a"]["pc_table_truncated_samples"], 10)
            self.assertEqual(report["f_to_a"]["status"], "observed")
            self.assertEqual(report["f_to_a"]["start_monotonic_ns"], 2100)
            self.assertEqual(report["f_to_a"]["end_monotonic_ns"], 4800)
            self.assertEqual(report["f_to_a"]["uncovered_head_ns"], 100)
            self.assertEqual(report["f_to_a"]["uncovered_tail_ns"], 200)
            self.assertEqual(report["f_to_a"]["total"], 200)
            self.assertAlmostEqual(report["f_to_a"]["jit_pct"], 50.0)
            self.assertAlmostEqual(report["f_to_a"]["qemu_pct"], 40.0)
            self.assertEqual(report["categories"]["helpers"]["count"], 80)
            self.assertEqual(report["categories"]["tcg_codegen"]["count"], 20)
            self.assertEqual(report["top_functions"][0]["symbol"], "helper_foo")

            summaries, pcs_by_ns = load_smp_data(bd_dir / "smp.42", tid=42)
            self.assertEqual(len(summaries), 2)
            self.assertEqual(len(pcs_by_ns[4800]), 2)

    def test_f_to_a_excludes_snapshot_before_frame_1_and_rejects_negative_delta(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            phase_dir = root / "cold"
            bd_dir = root / "bd"
            bd_dir.mkdir()
            _write_phase_metadata(phase_dir, start_ns=1000, frame_1_ns=2000, home_a_ns=5000, springboard_pid=42)

            smp_content = "\n".join([
                # Before frame_1 (1900 < 2000): must be excluded from f_to_a
                "smp_summary pid=42 tid=42 monotonic_ns=1900 total=50 jit=30 qemu=15 other=5 overflow=0 elf_bias=0x0",
                "smp_summary pid=42 tid=42 monotonic_ns=2500 total=200 jit=120 qemu=60 other=20 overflow=0 elf_bias=0x0",
                # Negative delta: total drops from 200 to 150
                "smp_summary pid=42 tid=42 monotonic_ns=4500 total=150 jit=90 qemu=45 other=15 overflow=0 elf_bias=0x0",
            ]) + "\n"
            (bd_dir / "smp.42").write_text(smp_content)

            report = analyze_phase(phase_dir, bd_dir)
            self.assertEqual(report["f_to_a"]["status"], "invalid")
            self.assertEqual(report["f_to_a"]["error"], "negative_delta:total")
            self.assertEqual(report["f_to_a"]["start_monotonic_ns"], 2500)
            self.assertEqual(report["f_to_a"]["end_monotonic_ns"], 4500)
            self.assertEqual(report["f_to_a"]["uncovered_head_ns"], 500)
            self.assertEqual(report["f_to_a"]["uncovered_tail_ns"], 500)

    def test_f_to_a_rejects_mid_window_reset(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            phase_dir = root / "cold"
            bd_dir = root / "bd"
            bd_dir.mkdir()
            _write_phase_metadata(phase_dir, start_ns=1000, frame_1_ns=2000, home_a_ns=6000, springboard_pid=42)

            # 100 -> 200 -> 10 -> 150 (end > start, so only consecutive check catches it!)
            smp_content = "\n".join([
                "smp_summary pid=42 tid=42 monotonic_ns=2500 total=100 jit=60 qemu=30 other=10 overflow=0 elf_bias=0x0",
                "smp_summary pid=42 tid=42 monotonic_ns=3500 total=200 jit=120 qemu=60 other=20 overflow=0 elf_bias=0x0",
                "smp_summary pid=42 tid=42 monotonic_ns=4500 total=10 jit=6 qemu=3 other=1 overflow=0 elf_bias=0x0",
                "smp_summary pid=42 tid=42 monotonic_ns=5500 total=150 jit=90 qemu=45 other=15 overflow=0 elf_bias=0x0",
            ]) + "\n"
            (bd_dir / "smp.42").write_text(smp_content)

            report = analyze_phase(phase_dir, bd_dir)
            self.assertEqual(report["f_to_a"]["status"], "invalid")
            self.assertEqual(report["f_to_a"]["error"], "negative_delta:total")

    def test_f_to_a_rejects_duplicate_timestamp(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            phase_dir = root / "cold"
            bd_dir = root / "bd"
            bd_dir.mkdir()
            _write_phase_metadata(phase_dir, start_ns=1000, frame_1_ns=2000, home_a_ns=6000, springboard_pid=42)

            smp_content = "\n".join([
                "smp_summary pid=42 tid=42 monotonic_ns=2500 total=100 jit=60 qemu=30 other=10 overflow=0 elf_bias=0x0",
                "smp_summary pid=42 tid=42 monotonic_ns=3500 total=150 jit=90 qemu=45 other=15 overflow=0 elf_bias=0x0",
                "smp_summary pid=42 tid=42 monotonic_ns=3500 total=160 jit=96 qemu=48 other=16 overflow=0 elf_bias=0x0",
                "smp_summary pid=42 tid=42 monotonic_ns=5500 total=200 jit=120 qemu=60 other=20 overflow=0 elf_bias=0x0",
            ]) + "\n"
            (bd_dir / "smp.42").write_text(smp_content)

            report = analyze_phase(phase_dir, bd_dir)
            self.assertEqual(report["f_to_a"]["status"], "invalid")
            self.assertEqual(report["f_to_a"]["error"], "non_increasing_monotonic_ns")


if __name__ == "__main__":
    unittest.main()
