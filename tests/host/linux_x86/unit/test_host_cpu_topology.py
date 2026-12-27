# SPDX-License-Identifier: GPL-3.0-or-later
"""Unit tests for Linux host hybrid CPU topology detection."""
from pathlib import Path
import tempfile
import unittest

from tools.linux_x86.host_cpu_topology import (
    CpuFreqPolicy,
    detect_host_p_core_cpus,
    format_cpu_list,
    parse_cpu_list,
    select_p_core_cpus,
)


class HostCpuTopologyTest(unittest.TestCase):
    def test_parse_and_format_cpu_list(self):
        cpus = parse_cpu_list("0-5,8,10-11\n")
        self.assertEqual(cpus, frozenset({0, 1, 2, 3, 4, 5, 8, 10, 11}))
        self.assertEqual(format_cpu_list(cpus), "0-5,8,10-11")
        self.assertEqual(parse_cpu_list("bad-range"), frozenset())
        self.assertEqual(format_cpu_list(()), "")

    def test_selects_p_cores_on_hybrid_intel_topology(self):
        policies = [
            CpuFreqPolicy(cpuinfo_khz=4800000, scaling_khz=4800000, cpus=frozenset(range(0, 12))),
            CpuFreqPolicy(cpuinfo_khz=3500000, scaling_khz=3500000, cpus=frozenset(range(12, 20))),
        ]
        selected = select_p_core_cpus(policies, frozenset(range(0, 20)))
        self.assertEqual(selected, frozenset(range(0, 12)))

    def test_returns_none_on_homogeneous_topology(self):
        policies = [
            CpuFreqPolicy(cpuinfo_khz=3600000, scaling_khz=3600000, cpus=frozenset(range(0, 8))),
            CpuFreqPolicy(cpuinfo_khz=3600000, scaling_khz=3600000, cpus=frozenset(range(8, 16))),
        ]
        self.assertIsNone(select_p_core_cpus(policies, frozenset(range(0, 16))))

    def test_prefers_uniform_cpuinfo_over_thermally_capped_scaling(self):
        policies = [
            CpuFreqPolicy(cpuinfo_khz=4800000, scaling_khz=3000000, cpus=frozenset({0, 1, 2, 3})),
            CpuFreqPolicy(cpuinfo_khz=3500000, scaling_khz=3500000, cpus=frozenset({4, 5, 6, 7})),
        ]
        self.assertEqual(
            select_p_core_cpus(policies, frozenset(range(0, 8))),
            frozenset({0, 1, 2, 3}),
        )

    def test_rejects_fewer_than_two_allowed_p_cores_or_already_p_only(self):
        policies = [
            CpuFreqPolicy(cpuinfo_khz=4800000, scaling_khz=4800000, cpus=frozenset({0, 1})),
            CpuFreqPolicy(cpuinfo_khz=3500000, scaling_khz=3500000, cpus=frozenset({2, 3})),
        ]
        self.assertIsNone(select_p_core_cpus(policies, frozenset({0, 2, 3})))
        self.assertIsNone(select_p_core_cpus(policies, frozenset({0, 1})))

    def test_reads_synthetic_sysfs_cpufreq_tree(self):
        with tempfile.TemporaryDirectory(prefix="idroid-cpufreq-") as temporary:
            root = Path(temporary)
            for idx in range(0, 4):
                pdir = root / f"policy{idx}"
                pdir.mkdir()
                (pdir / "cpuinfo_max_freq").write_text("4800000\n")
                (pdir / "related_cpus").write_text(f"{idx}\n")
            for idx in range(4, 8):
                pdir = root / f"policy{idx}"
                pdir.mkdir()
                (pdir / "cpuinfo_max_freq").write_text("3500000\n")
                (pdir / "related_cpus").write_text(f"{idx}\n")
            detected = detect_host_p_core_cpus(
                cpufreq_root=root, allowed_cpus=frozenset(range(0, 8))
            )
            self.assertEqual(detected, frozenset({0, 1, 2, 3}))


if __name__ == "__main__":
    unittest.main()
