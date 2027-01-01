# SPDX-License-Identifier: GPL-3.0-or-later
"""Unit tests for scripts/collect_cgroup_process_cpu.py."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

import collect_cgroup_process_cpu as collector


class TestCollectCgroupProcessCpu(unittest.TestCase):
    def test_parse_proc_stat_handles_spaces_and_parens_in_comm(self) -> None:
        # 22 fields: pid (comm) state ppid pgrp session tty_nr tpgid flags
        # minflt cminflt majflt cmajflt utime stime cutime cstime priority nice
        # num_threads itrealvalue starttime
        stat_line = (
            "1234 (my (weird) proc) S 1 1234 1234 0 -1 4194304 "
            "100 0 5 0 250 50 0 0 20 10 4 0 987654\n"
        )
        parsed = collector.parse_proc_stat(stat_line)
        self.assertEqual(parsed["comm"], "my (weird) proc")
        self.assertEqual(parsed["minflt"], 100)
        self.assertEqual(parsed["majflt"], 5)
        self.assertEqual(parsed["utime"], 250)
        self.assertEqual(parsed["stime"], 50)
        self.assertEqual(parsed["nice"], 10)
        self.assertEqual(parsed["starttime"], 987654)

    def test_parse_proc_status(self) -> None:
        status_text = (
            "Name:\ttest\n"
            "VmRSS:\t   4096 kB\n"
            "voluntary_ctxt_switches:\t120\n"
            "nonvoluntary_ctxt_switches:\t15\n"
        )
        parsed = collector.parse_proc_status(status_text)
        self.assertEqual(parsed["vm_rss_kib"], 4096)
        self.assertEqual(parsed["voluntary_ctxt_switches"], 120)
        self.assertEqual(parsed["nonvoluntary_ctxt_switches"], 15)

    def test_extract_guest_name_qemu_aarch64(self) -> None:
        cmdline = b"/usr/bin/qemu-aarch64\x00-L\x00/rootfs\x00-E\x00FOO=1\x00/usr/bin/ikernel\x00--flag\x00"
        self.assertEqual(collector.extract_guest_name("qemu-aarch64", cmdline), "ikernel")

        non_qemu_cmdline = b"/usr/bin/python3\x00script.py\x00"
        self.assertEqual(collector.extract_guest_name("python3", non_qemu_cmdline), "python3")

    def test_summarize_separates_pid_reuse_and_computes_deltas(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            jsonl_path = Path(tmp) / "samples.jsonl"
            samples = [
                {
                    "ts_ns": 1_000_000_000,
                    "cpu_stat": {"usage_usec": 1_000_000, "throttled_usec": 100_000, "nr_throttled": 1},
                    "processes": [
                        {
                            "pid": 42,
                            "starttime": 100,
                            "comm": "qemu-aarch64",
                            "guest_name": "ikernel",
                            "nice": 0,
                            "user_s": 1.0,
                            "system_s": 0.5,
                            "cpu_s": 1.5,
                            "minflt": 10,
                            "majflt": 1,
                            "vm_rss_kib": 2048,
                            "voluntary_ctxt_switches": 20,
                            "nonvoluntary_ctxt_switches": 2,
                        }
                    ],
                },
                {
                    "ts_ns": 2_000_000_000,
                    "cpu_stat": {"usage_usec": 3_500_000, "throttled_usec": 250_000, "nr_throttled": 2},
                    "processes": [
                        {
                            "pid": 42,
                            "starttime": 100,
                            "comm": "qemu-aarch64",
                            "guest_name": "ikernel",
                            "nice": 0,
                            "user_s": 2.0,
                            "system_s": 1.0,
                            "cpu_s": 3.0,
                            "minflt": 25,
                            "majflt": 2,
                            "vm_rss_kib": 4096,
                            "voluntary_ctxt_switches": 50,
                            "nonvoluntary_ctxt_switches": 5,
                        },
                        # Same PID 42, different starttime -> must NOT bridge!
                        {
                            "pid": 42,
                            "starttime": 999,
                            "comm": "qemu-aarch64",
                            "guest_name": "ikernel",
                            "nice": 5,
                            "user_s": 0.2,
                            "system_s": 0.1,
                            "cpu_s": 0.3,
                            "minflt": 5,
                            "majflt": 0,
                            "vm_rss_kib": 1024,
                            "voluntary_ctxt_switches": 10,
                            "nonvoluntary_ctxt_switches": 1,
                        },
                    ],
                },
            ]
            jsonl_path.write_text(
                "\n".join(json.dumps(s) for s in samples) + "\n",
                encoding="utf-8",
            )

            summary = collector.summarize_cgroup_processes(jsonl_path)
            self.assertEqual(summary["sample_count"], 2)
            self.assertEqual(summary["covered_ns"], 1_000_000_000)
            self.assertAlmostEqual(summary["cgroup_usage_s_delta"], 2.5)
            self.assertAlmostEqual(summary["cgroup_throttled_s_delta"], 0.15)
            self.assertAlmostEqual(summary["observed_process_cpu_s_sum"], 1.5)
            self.assertAlmostEqual(summary["unobserved_or_short_lived_s"], 1.0)
            self.assertEqual(len(summary["identities"]), 2)

            ikernel_agg = summary["by_guest_name"]["ikernel"]
            self.assertEqual(ikernel_agg["identity_count"], 2)
            self.assertEqual(ikernel_agg["nice_values"], [0, 5])
            self.assertAlmostEqual(ikernel_agg["cpu_s_delta"], 1.5)
            self.assertAlmostEqual(ikernel_agg["max_rss_mib"], 4.0)
            self.assertEqual(ikernel_agg["minflt_delta"], 15)
            self.assertEqual(ikernel_agg["majflt_delta"], 1)
            self.assertEqual(ikernel_agg["voluntary_ctxt_switches_delta"], 30)
            self.assertEqual(ikernel_agg["nonvoluntary_ctxt_switches_delta"], 3)

    def test_collect_loop_respects_max_bytes_bound(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            cgroup_dir = tmp_path / "cg"
            cgroup_dir.mkdir()
            (cgroup_dir / "cpu.stat").write_text("usage_usec 1000\nthrottled_usec 0\nnr_throttled 0\n")
            (cgroup_dir / "cgroup.stat").write_text("nr_descendants 0\n")
            (cgroup_dir / "memory.current").write_text("1024\n")
            (cgroup_dir / "cgroup.procs").write_text("")

            out_path = tmp_path / "out.jsonl"
            # Bound to 300 bytes: should write 1 sample and stop before exceeding 300 bytes.
            written = collector.collect_loop(
                cgroup_dir=cgroup_dir,
                out_path=out_path,
                interval_s=0.5,
                max_bytes=300,
                duration_s=5.0,
                proc_root=tmp_path,
            )
            self.assertEqual(written, 1)
            self.assertLessEqual(out_path.stat().st_size, 300)

    def test_sample_cgroup_missing_metrics_are_none_not_zero(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            cgroup_dir = tmp_path / "cg"
            cgroup_dir.mkdir()
            (cgroup_dir / "cgroup.procs").write_text("123\n")

            proc_dir = tmp_path / "123"
            proc_dir.mkdir()
            (proc_dir / "stat").write_text(
                "123 (worker) S 1 123 123 0 -1 4194304 "
                "10 0 1 0 50 10 0 0 20 0 1 0 1000\n"
            )
            # status omits VmRSS and nonvoluntary_ctxt_switches; voluntary is genuinely 0.
            (proc_dir / "status").write_text("Name:\tworker\nvoluntary_ctxt_switches:\t0\n")

            sample = collector.sample_cgroup(cgroup_dir=cgroup_dir, proc_root=tmp_path, clk_tck=100)
            self.assertIsNone(sample["cpu_stat"]["usage_usec"])
            self.assertIsNone(sample["cpu_stat"]["throttled_usec"])
            self.assertIsNone(sample["cpu_stat"]["nr_throttled"])
            self.assertIsNone(sample["memory_current"])

            self.assertEqual(len(sample["processes"]), 1)
            proc = sample["processes"][0]
            self.assertIsNone(proc["vm_rss_kib"])
            self.assertEqual(proc["voluntary_ctxt_switches"], 0)
            self.assertIsNone(proc["nonvoluntary_ctxt_switches"])

    def test_summarize_handles_missing_and_reset_cpu_stat(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            jsonl_path = Path(tmp) / "reset.jsonl"
            samples = [
                {
                    "ts_ns": 1_000_000_000,
                    "cpu_stat": {"usage_usec": 5_000_000, "throttled_usec": 100_000, "nr_throttled": 1},
                    "processes": [],
                },
                {
                    "ts_ns": 2_000_000_000,
                    "cpu_stat": {"usage_usec": 1_000_000, "throttled_usec": 50_000, "nr_throttled": 0},
                    "processes": [],
                },
            ]
            jsonl_path.write_text(
                "\n".join(json.dumps(s) for s in samples) + "\n",
                encoding="utf-8",
            )
            summary = collector.summarize_cgroup_processes(jsonl_path)
            self.assertTrue(summary["cgroup_usage_reset"])
            self.assertIsNone(summary["cgroup_usage_s_delta"])
            self.assertIsNone(summary["cgroup_throttled_s_delta"])
            self.assertIsNone(summary["unobserved_or_short_lived_s"])
            self.assertIsNone(summary["skew_s"])

            missing_path = Path(tmp) / "missing.jsonl"
            missing_samples = [
                {
                    "ts_ns": 1_000_000_000,
                    "cpu_stat": {"usage_usec": None, "throttled_usec": None, "nr_throttled": None},
                    "processes": [],
                },
                {
                    "ts_ns": 2_000_000_000,
                    "cpu_stat": {"usage_usec": 2_000_000, "throttled_usec": 0, "nr_throttled": 0},
                    "processes": [],
                },
            ]
            missing_path.write_text(
                "\n".join(json.dumps(s) for s in missing_samples) + "\n",
                encoding="utf-8",
            )
            missing_summary = collector.summarize_cgroup_processes(missing_path)
            self.assertFalse(missing_summary["cgroup_usage_reset"])
            self.assertIsNone(missing_summary["cgroup_usage_s_delta"])
            self.assertIsNone(missing_summary["unobserved_or_short_lived_s"])

    def test_summarize_counts_duplicate_timestamps(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            jsonl_path = Path(tmp) / "dups.jsonl"
            samples = [
                {
                    "ts_ns": 2_000_000_000,
                    "cpu_stat": {"usage_usec": 2_000_000, "throttled_usec": 0, "nr_throttled": 0},
                    "processes": [],
                },
                {
                    "ts_ns": 1_000_000_000,
                    "cpu_stat": {"usage_usec": 1_000_000, "throttled_usec": 0, "nr_throttled": 0},
                    "processes": [],
                },
                {
                    "ts_ns": 2_000_000_000,
                    "cpu_stat": {"usage_usec": 2_500_000, "throttled_usec": 0, "nr_throttled": 0},
                    "processes": [],
                },
            ]
            jsonl_path.write_text(
                "\n".join(json.dumps(s) for s in samples) + "\n",
                encoding="utf-8",
            )
            summary = collector.summarize_cgroup_processes(jsonl_path)
            self.assertEqual(summary["sample_count"], 3)
            self.assertEqual(summary["duplicate_timestamps"], 1)
            self.assertEqual(summary["coverage"]["skipped_intervals"], 1)
            self.assertEqual(summary["coverage"]["covered_ns"], 1_000_000_000)
            self.assertEqual(summary["coverage"]["max_gap_ns"], 1_000_000_000)
            self.assertAlmostEqual(summary["cgroup_usage_s_delta"], 1.0)

    def test_collect_loop_truncates_when_single_sample_exceeds_max_bytes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            cgroup_dir = tmp_path / "cg"
            cgroup_dir.mkdir()
            (cgroup_dir / "cpu.stat").write_text("usage_usec 1000\nthrottled_usec 0\nnr_throttled 0\n")
            (cgroup_dir / "cgroup.procs").write_text("")

            out_path = tmp_path / "tiny.jsonl"
            written = collector.collect_loop(
                cgroup_dir=cgroup_dir,
                out_path=out_path,
                interval_s=0.5,
                max_bytes=10,
                duration_s=5.0,
                proc_root=tmp_path,
            )
            self.assertEqual(written, 0)
            self.assertEqual(out_path.stat().st_size, 0)

    def test_summarize_empty_samples_returns_none_not_zero(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            jsonl_path = Path(tmp) / "empty.jsonl"
            jsonl_path.write_text("", encoding="utf-8")
            summary = collector.summarize_cgroup_processes(jsonl_path)
            self.assertEqual(summary["sample_count"], 0)
            self.assertEqual(summary["covered_ns"], 0)
            self.assertIsNone(summary["cgroup_usage_s_delta"])
            self.assertIsNone(summary["cgroup_throttled_s_delta"])
            self.assertIsNone(summary["unobserved_or_short_lived_s"])
            self.assertIsNone(summary["skew_s"])
            self.assertIn("coverage", summary)
            self.assertEqual(summary["coverage"]["covered_ns"], 0)
            self.assertIsNone(summary["coverage"]["coverage_ratio"])

    def test_summarize_single_sample_returns_none_deltas(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            jsonl_path = Path(tmp) / "single.jsonl"
            samples = [
                {
                    "ts_ns": 1_000_000_000,
                    "cpu_stat": {"usage_usec": 100_000, "throttled_usec": 0, "nr_throttled": 0},
                    "processes": [
                        {
                            "pid": 7,
                            "starttime": 10,
                            "comm": "worker",
                            "guest_name": "worker",
                            "nice": 0,
                            "user_s": 0.5,
                            "system_s": 0.1,
                            "cpu_s": 0.6,
                            "minflt": 5,
                            "majflt": 0,
                            "vm_rss_kib": 1024,
                            "voluntary_ctxt_switches": 3,
                            "nonvoluntary_ctxt_switches": 1,
                        }
                    ],
                }
            ]
            jsonl_path.write_text(json.dumps(samples[0]) + "\n", encoding="utf-8")
            summary = collector.summarize_cgroup_processes(jsonl_path)
            self.assertEqual(summary["sample_count"], 1)
            self.assertEqual(summary["covered_ns"], 0)
            self.assertIsNone(summary["cgroup_usage_s_delta"])
            self.assertIsNone(summary["cgroup_throttled_s_delta"])
            self.assertIsNone(summary["unobserved_or_short_lived_s"])
            self.assertEqual(len(summary["identities"]), 1)
            self.assertIsNone(summary["identities"][0]["cpu_s_delta"])
            self.assertIn("coverage", summary)
            self.assertEqual(summary["coverage"]["covered_ns"], 0)

    def test_summarize_valid_zero_to_zero_counter_is_zero(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            jsonl_path = Path(tmp) / "zero.jsonl"
            samples = [
                {
                    "ts_ns": 1_000_000_000,
                    "cpu_stat": {"usage_usec": 0, "throttled_usec": 0, "nr_throttled": 0},
                    "processes": [],
                },
                {
                    "ts_ns": 2_000_000_000,
                    "cpu_stat": {"usage_usec": 0, "throttled_usec": 0, "nr_throttled": 0},
                    "processes": [],
                },
            ]
            jsonl_path.write_text(
                "\n".join(json.dumps(s) for s in samples) + "\n", encoding="utf-8"
            )
            summary = collector.summarize_cgroup_processes(jsonl_path)
            self.assertEqual(summary["cgroup_usage_s_delta"], 0.0)
            self.assertEqual(summary["cgroup_throttled_s_delta"], 0.0)
            self.assertFalse(summary["cgroup_usage_reset"])

    def test_summarize_detects_mid_window_usage_reset(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            jsonl_path = Path(tmp) / "mid_reset.jsonl"
            samples = [
                {
                    "ts_ns": 1_000_000_000,
                    "cpu_stat": {"usage_usec": 100, "throttled_usec": 0, "nr_throttled": 0},
                    "processes": [],
                },
                {
                    "ts_ns": 2_000_000_000,
                    "cpu_stat": {"usage_usec": 200, "throttled_usec": 0, "nr_throttled": 0},
                    "processes": [],
                },
                {
                    "ts_ns": 3_000_000_000,
                    "cpu_stat": {"usage_usec": 10, "throttled_usec": 0, "nr_throttled": 0},
                    "processes": [],
                },
                {
                    "ts_ns": 4_000_000_000,
                    "cpu_stat": {"usage_usec": 150, "throttled_usec": 0, "nr_throttled": 0},
                    "processes": [],
                },
            ]
            jsonl_path.write_text(
                "\n".join(json.dumps(s) for s in samples) + "\n", encoding="utf-8"
            )
            summary = collector.summarize_cgroup_processes(jsonl_path)
            self.assertTrue(summary["cgroup_usage_reset"])
            self.assertIsNone(summary["cgroup_usage_s_delta"])
            self.assertIsNone(summary["unobserved_or_short_lived_s"])
            self.assertGreater(summary["coverage"]["invalid_intervals"], 0)

    def test_summarize_missing_intermediate_counter_invalidates_delta(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            jsonl_path = Path(tmp) / "mid_missing.jsonl"
            samples = [
                {
                    "ts_ns": 1_000_000_000,
                    "cpu_stat": {"usage_usec": 100_000, "throttled_usec": 10_000, "nr_throttled": 0},
                    "processes": [],
                },
                {
                    "ts_ns": 2_000_000_000,
                    "cpu_stat": {"usage_usec": None, "throttled_usec": None, "nr_throttled": 0},
                    "processes": [],
                },
                {
                    "ts_ns": 3_000_000_000,
                    "cpu_stat": {"usage_usec": 300_000, "throttled_usec": 20_000, "nr_throttled": 0},
                    "processes": [],
                },
            ]
            jsonl_path.write_text(
                "\n".join(json.dumps(s) for s in samples) + "\n", encoding="utf-8"
            )
            summary = collector.summarize_cgroup_processes(jsonl_path)
            self.assertFalse(summary["cgroup_usage_reset"])
            self.assertIsNone(summary["cgroup_usage_s_delta"])
            self.assertIsNone(summary["cgroup_throttled_s_delta"])
            self.assertIsNone(summary["unobserved_or_short_lived_s"])
            self.assertGreater(summary["coverage"]["invalid_intervals"], 0)

    def test_summarize_covered_ns_and_max_gap_ns_exclude_invalid_intervals(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            jsonl_path = Path(tmp) / "gap_reset.jsonl"
            samples = [
                {
                    "ts_ns": 1_000_000_000,
                    "cpu_stat": {"usage_usec": 100, "throttled_usec": 0, "nr_throttled": 0},
                    "processes": [],
                },
                {
                    "ts_ns": 2_000_000_000,
                    "cpu_stat": {"usage_usec": 200, "throttled_usec": 0, "nr_throttled": 0},
                    "processes": [],
                },
                {
                    "ts_ns": 5_000_000_000,
                    "cpu_stat": {"usage_usec": 10, "throttled_usec": 0, "nr_throttled": 0},
                    "processes": [],
                },
                {
                    "ts_ns": 7_000_000_000,
                    "cpu_stat": {"usage_usec": 150, "throttled_usec": 0, "nr_throttled": 0},
                    "processes": [],
                },
            ]
            jsonl_path.write_text(
                "\n".join(json.dumps(s) for s in samples) + "\n", encoding="utf-8"
            )
            summary = collector.summarize_cgroup_processes(jsonl_path)
            # Only [1s->2s] (1s) and [5s->7s] (2s) are valid; [2s->5s] is a reset.
            self.assertEqual(summary["window_ns"], 6_000_000_000)
            self.assertEqual(summary["covered_ns"], 3_000_000_000)
            self.assertAlmostEqual(summary["coverage"]["coverage_ratio"], 0.5)
            self.assertEqual(summary["coverage"]["invalid_intervals"], 1)
            self.assertEqual(summary["coverage"]["max_gap_ns"], 2_000_000_000)

    def test_summarize_missing_rss_is_none_and_zero_rss_is_preserved(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            jsonl_path = Path(tmp) / "rss.jsonl"
            samples = [
                {
                    "ts_ns": 1_000_000_000,
                    "cpu_stat": {"usage_usec": 100, "throttled_usec": 0, "nr_throttled": 0},
                    "processes": [
                        {"pid": 10, "starttime": 1, "guest_name": "no_rss", "vm_rss_kib": None},
                        {"pid": 11, "starttime": 1, "guest_name": "zero_rss", "vm_rss_kib": 0},
                    ],
                },
                {
                    "ts_ns": 2_000_000_000,
                    "cpu_stat": {"usage_usec": 200, "throttled_usec": 0, "nr_throttled": 0},
                    "processes": [
                        {"pid": 10, "starttime": 1, "guest_name": "no_rss", "vm_rss_kib": None},
                        {"pid": 11, "starttime": 1, "guest_name": "zero_rss", "vm_rss_kib": 0},
                    ],
                },
            ]
            jsonl_path.write_text(
                "\n".join(json.dumps(s) for s in samples) + "\n", encoding="utf-8"
            )
            summary = collector.summarize_cgroup_processes(jsonl_path)
            self.assertIsNone(summary["by_guest_name"]["no_rss"]["max_rss_mib"])
            self.assertEqual(summary["by_guest_name"]["zero_rss"]["max_rss_mib"], 0.0)

    def test_summarize_independent_usage_and_throttled_coverage(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            jsonl_path = Path(tmp) / "independent.jsonl"
            samples = [
                {
                    "ts_ns": 0,
                    "cpu_stat": {"usage_usec": 0, "throttled_usec": 0, "nr_throttled": 0},
                    "processes": [],
                },
                {
                    "ts_ns": 1_000_000_000,
                    "cpu_stat": {"usage_usec": 1_000_000, "throttled_usec": None, "nr_throttled": 0},
                    "processes": [],
                },
                {
                    "ts_ns": 2_000_000_000,
                    "cpu_stat": {"usage_usec": 2_000_000, "throttled_usec": 0, "nr_throttled": 0},
                    "processes": [],
                },
                {
                    "ts_ns": 3_000_000_000,
                    "cpu_stat": {"usage_usec": 3_000_000, "throttled_usec": 0, "nr_throttled": 0},
                    "processes": [],
                },
            ]
            jsonl_path.write_text(
                "\n".join(json.dumps(s) for s in samples) + "\n",
                encoding="utf-8",
            )
            summary = collector.summarize_cgroup_processes(jsonl_path)
            self.assertEqual(summary["window_ns"], 3_000_000_000)
            self.assertAlmostEqual(summary["cgroup_usage_s_delta"], 3.0)
            self.assertIsNone(summary["cgroup_throttled_s_delta"])
            self.assertEqual(summary["covered_ns"], 3_000_000_000)
            self.assertAlmostEqual(summary["coverage"]["coverage_ratio"], 1.0)
            self.assertEqual(summary["coverage"]["usage_covered_ns"], 3_000_000_000)
            self.assertAlmostEqual(summary["coverage"]["usage_coverage"], 1.0)
            self.assertEqual(summary["coverage"]["usage_invalid_intervals"], 0)
            self.assertEqual(summary["coverage"]["throttled_covered_ns"], 1_000_000_000)
            self.assertAlmostEqual(summary["coverage"]["throttled_coverage"], 1.0 / 3.0)
            self.assertEqual(summary["coverage"]["throttled_invalid_intervals"], 2)

    def test_summarize_duplicate_timestamps_with_conflicting_counters(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            jsonl_path = Path(tmp) / "dup_conflict.jsonl"
            samples = [
                {
                    "ts_ns": 1_000_000_000,
                    "cpu_stat": {"usage_usec": 1_000_000, "throttled_usec": 0, "nr_throttled": 0},
                    "processes": [],
                },
                {
                    "ts_ns": 2_000_000_000,
                    "cpu_stat": {"usage_usec": 2_000_000, "throttled_usec": 0, "nr_throttled": 0},
                    "processes": [],
                },
                {
                    "ts_ns": 2_000_000_000,
                    "cpu_stat": {"usage_usec": 2_500_000, "throttled_usec": 0, "nr_throttled": 0},
                    "processes": [],
                },
            ]
            jsonl_path.write_text(
                "\n".join(json.dumps(s) for s in samples) + "\n",
                encoding="utf-8",
            )
            summary = collector.summarize_cgroup_processes(jsonl_path)
            self.assertEqual(summary["duplicate_timestamps"], 1)
            self.assertEqual(summary["coverage"]["skipped_intervals"], 1)
            self.assertEqual(summary["coverage"]["conflicting_duplicate_timestamps"], 1)
            self.assertEqual(summary["coverage"]["usage_covered_ns"], 1_000_000_000)
            self.assertAlmostEqual(summary["cgroup_usage_s_delta"], 1.0)


if __name__ == "__main__":
    unittest.main()
