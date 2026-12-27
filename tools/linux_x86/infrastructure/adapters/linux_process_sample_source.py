# SPDX-License-Identifier: GPL-3.0-or-later
"""Infrastructure adapter collecting Linux procfs process, memory, and PSI samples."""

from __future__ import annotations

from pathlib import Path
import time

from tools.linux_x86.domain.ports.performance_sample_source import (
    PerformanceSampleSource,
)
from tools.linux_x86.domain.value_objects.performance_sample import PerformanceSample

DEFAULT_PROCESS_TOKENS: tuple[str, ...] = (
    "qemu-aarch64",
    "ikernel",
    "gpu-host",
    "web-panel.py",
    "exec-validation-helper",
)


class LinuxProcessSampleSource(PerformanceSampleSource):
    """Reads procfs metrics (PSS, RSS, Swap, process count, PSI) for iDroid processes."""

    def __init__(
        self,
        proc_root: Path = Path("/proc"),
        process_tokens: tuple[str, ...] = DEFAULT_PROCESS_TOKENS,
    ) -> None:
        self._proc_root = proc_root
        self._process_tokens = process_tokens

    def collect_samples(self, run: str, scenario: str) -> tuple[PerformanceSample, ...]:
        now_ns = time.monotonic_ns()
        samples: list[PerformanceSample] = []

        if not self._proc_root.is_dir():
            return (
                PerformanceSample(
                    run=run,
                    scenario=scenario,
                    source="procfs",
                    monotonic_ns=now_ns,
                    metric="total_pss_mib",
                    value=None,
                    unit="MiB",
                    missing_reason="proc_root_unavailable",
                ),
            )

        matched_count = 0
        total_pss_kib = 0
        total_rss_kib = 0
        total_swap_kib = 0
        smaps_errors = 0

        for entry in self._proc_root.iterdir():
            if not entry.name.isdigit():
                continue
            try:
                cmdline = (entry / "cmdline").read_bytes().decode("utf-8", "replace")
            except OSError:
                continue
            if not any(token in cmdline for token in self._process_tokens):
                continue

            # Verify start time field from /proc/<pid>/stat to ensure process identity is live.
            try:
                stat_text = (entry / "stat").read_text()
                fields = stat_text.rsplit(")", 1)[1].split()
                if fields[0] in ("Z", "X"):
                    continue
                _ = fields[19]
            except (OSError, IndexError):
                continue

            matched_count += 1
            try:
                smaps = (entry / "smaps_rollup").read_text()
                for line in smaps.splitlines():
                    if line.startswith("Pss:"):
                        total_pss_kib += int(line.split()[1])
                    elif line.startswith("Rss:"):
                        total_rss_kib += int(line.split()[1])
                    elif line.startswith("Swap:"):
                        total_swap_kib += int(line.split()[1])
            except (OSError, ValueError):
                smaps_errors += 1

        samples.append(
            PerformanceSample(
                run=run,
                scenario=scenario,
                source="procfs",
                monotonic_ns=now_ns,
                metric="process_count",
                value=float(matched_count),
                unit="count",
            )
        )
        if smaps_errors:
            reason = ("smaps_rollup_unreadable" if smaps_errors == matched_count
                      else "smaps_rollup_incomplete")
            for metric in ("total_pss_mib", "total_rss_mib", "total_swap_mib"):
                samples.append(
                    PerformanceSample(
                        run=run,
                        scenario=scenario,
                        source="procfs",
                        monotonic_ns=now_ns,
                        metric=metric,
                        value=None,
                        unit="MiB",
                        missing_reason=reason,
                    )
                )
        else:
            samples.extend(
                (
                    PerformanceSample(
                        run=run,
                        scenario=scenario,
                        source="procfs",
                        monotonic_ns=now_ns,
                        metric="total_pss_mib",
                        value=total_pss_kib / 1024.0,
                        unit="MiB",
                    ),
                    PerformanceSample(
                        run=run,
                        scenario=scenario,
                        source="procfs",
                        monotonic_ns=now_ns,
                        metric="total_rss_mib",
                        value=total_rss_kib / 1024.0,
                        unit="MiB",
                    ),
                    PerformanceSample(
                        run=run,
                        scenario=scenario,
                        source="procfs",
                        monotonic_ns=now_ns,
                        metric="total_swap_mib",
                        value=total_swap_kib / 1024.0,
                        unit="MiB",
                    ),
                )
            )

        psi_path = self._proc_root / "pressure" / "memory"
        try:
            psi_text = psi_path.read_text()
            some_avg10 = _parse_psi_avg10(psi_text, "some")
            if some_avg10 is not None:
                samples.append(
                    PerformanceSample(
                        run=run,
                        scenario=scenario,
                        source="procfs_psi",
                        monotonic_ns=now_ns,
                        metric="memory_psi_some_avg10",
                        value=some_avg10,
                        unit="percent",
                    )
                )
        except OSError:
            samples.append(
                PerformanceSample(
                    run=run,
                    scenario=scenario,
                    source="procfs_psi",
                    monotonic_ns=now_ns,
                    metric="memory_psi_some_avg10",
                    value=None,
                    unit="percent",
                    missing_reason="psi_unavailable",
                )
            )

        return tuple(samples)


def _parse_psi_avg10(psi_text: str, kind: str) -> float | None:
    for line in psi_text.splitlines():
        if not line.startswith(kind + " "):
            continue
        for token in line.split()[1:]:
            if token.startswith("avg10="):
                try:
                    return float(token.split("=", 1)[1])
                except ValueError:
                    return None
    return None
