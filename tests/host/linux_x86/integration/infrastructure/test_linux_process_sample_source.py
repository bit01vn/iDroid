# SPDX-License-Identifier: GPL-3.0-or-later
"""Integration tests for LinuxProcessSampleSource against synthetic procfs."""

from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from tools.linux_x86.infrastructure.adapters.linux_process_sample_source import (
    LinuxProcessSampleSource,
)


class LinuxProcessSampleSourceTest(unittest.TestCase):
    def test_reads_pss_rss_swap_and_psi_and_skips_zombies(self) -> None:
        with tempfile.TemporaryDirectory(prefix="idroid-procfs-") as temporary:
            proc = Path(temporary)
            live = proc / "101"
            live.mkdir()
            (live / "cmdline").write_bytes(b"/usr/bin/qemu-aarch64\x00ikernel\x00")
            (live / "stat").write_text("101 (ikernel) S " + " ".join(["0"] * 19) + " 12345 0")
            (live / "smaps_rollup").write_text("Rss: 20480 kB\nPss: 10240 kB\nSwap: 1024 kB\n")

            zombie = proc / "102"
            zombie.mkdir()
            (zombie / "cmdline").write_bytes(b"/usr/bin/qemu-aarch64\x00")
            (zombie / "stat").write_text("102 (ikernel) Z " + " ".join(["0"] * 19) + " 12345 0")

            pressure = proc / "pressure"
            pressure.mkdir()
            (pressure / "memory").write_text("some avg10=1.25 avg60=0.50 avg300=0.10 total=100\n")

            samples = LinuxProcessSampleSource(proc_root=proc).collect_samples("p0a", "idle")
            by_metric = {s.metric: s for s in samples}
            self.assertEqual(by_metric["process_count"].value, 1.0)
            self.assertAlmostEqual(by_metric["total_pss_mib"].value or 0.0, 10.0)
            self.assertAlmostEqual(by_metric["total_rss_mib"].value or 0.0, 20.0)
            self.assertAlmostEqual(by_metric["total_swap_mib"].value or 0.0, 1.0)
            self.assertAlmostEqual(by_metric["memory_psi_some_avg10"].value or 0.0, 1.25)

    def test_partial_process_memory_is_not_reported_as_total(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            proc = Path(temporary)
            for pid in ("301", "302"):
                process = proc / pid
                process.mkdir()
                (process / "cmdline").write_bytes(b"gpu-host\x00")
                (process / "stat").write_text(
                    pid + " (gpu-host) S " + " ".join(["0"] * 20))
            (proc / "301/smaps_rollup").write_text(
                "Rss: 20480 kB\nPss: 10240 kB\nSwap: 1024 kB\n")
            samples = LinuxProcessSampleSource(proc_root=proc).collect_samples("test", "idle")
            metrics = {sample.metric: sample for sample in samples}
            self.assertEqual(metrics["process_count"].value, 2)
            for metric in ("total_pss_mib", "total_rss_mib", "total_swap_mib"):
                with self.subTest(metric=metric):
                    self.assertIsNone(metrics[metric].value)
                    self.assertEqual(metrics[metric].missing_reason,
                                     "smaps_rollup_incomplete")

    def test_records_missing_reason_when_smaps_unreadable(self) -> None:
        with tempfile.TemporaryDirectory(prefix="idroid-procfs-err-") as temporary:
            proc = Path(temporary)
            live = proc / "201"
            live.mkdir()
            (live / "cmdline").write_bytes(b"/usr/bin/gpu-host\x00")
            (live / "stat").write_text("201 (gpu-host) S " + " ".join(["0"] * 19) + " 12345 0")

            samples = LinuxProcessSampleSource(proc_root=proc).collect_samples("p0a", "idle")
            by_metric = {s.metric: s for s in samples}
            self.assertEqual(by_metric["process_count"].value, 1.0)
            self.assertIsNone(by_metric["total_pss_mib"].value)
            self.assertEqual(by_metric["total_pss_mib"].missing_reason, "smaps_rollup_unreadable")


if __name__ == "__main__":
    unittest.main()
