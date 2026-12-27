# SPDX-License-Identifier: GPL-3.0-or-later
"""Host hybrid CPU topology detection for Linux x86_64 helper processes."""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
from typing import Iterable, Optional, Sequence


DEFAULT_CPUFREQ_ROOT = Path("/sys/devices/system/cpu/cpufreq")


@dataclass(frozen=True)
class CpuFreqPolicy:
    """Single cpufreq policy entry parsed from Linux sysfs."""

    cpuinfo_khz: int
    scaling_khz: int
    cpus: frozenset[int]


def parse_cpu_list(text: str) -> frozenset[int]:
    """Parse a Linux sysfs CPU list such as '0-11,14' into a set of CPU indices."""
    cpus: set[int] = set()
    for token in text.strip().split(","):
        item = token.strip()
        if not item:
            continue
        if "-" in item:
            parts = item.split("-", 1)
            try:
                start = int(parts[0].strip())
                end = int(parts[1].strip())
            except ValueError:
                return frozenset()
            if start < 0 or end < start:
                return frozenset()
            cpus.update(range(start, end + 1))
        else:
            try:
                value = int(item)
            except ValueError:
                return frozenset()
            if value < 0:
                return frozenset()
            cpus.add(value)
    return frozenset(cpus)


def format_cpu_list(cpus: Iterable[int]) -> str:
    """Format a collection of CPU indices as compact Linux ranges (e.g. '0-11')."""
    ordered = sorted(set(cpus))
    if not ordered:
        return ""
    ranges: list[str] = []
    start = prev = ordered[0]
    for cpu in ordered[1:]:
        if cpu == prev + 1:
            prev = cpu
            continue
        ranges.append(f"{start}-{prev}" if start != prev else str(start))
        start = prev = cpu
    ranges.append(f"{start}-{prev}" if start != prev else str(start))
    return ",".join(ranges)


def select_p_core_cpus(
    policies: Sequence[CpuFreqPolicy],
    allowed_cpus: frozenset[int],
) -> Optional[frozenset[int]]:
    """Select performance-core CPUs matching kernel/cpu_topo.h's cluster rules.

    Returns None when the host is homogeneous, sysfs policies are incomplete or
    overlapping, fewer than 2 P-cores are allowed, or P-cores equal allowed_cpus.
    """
    if not policies or len(allowed_cpus) < 3:
        return None

    in_range: list[tuple[CpuFreqPolicy, frozenset[int]]] = []
    n_cpuinfo = 0
    n_scaling = 0
    for policy in policies:
        clamped = policy.cpus & allowed_cpus
        if not clamped:
            continue
        in_range.append((policy, clamped))
        if policy.cpuinfo_khz > 0:
            n_cpuinfo += 1
        if policy.scaling_khz > 0:
            n_scaling += 1

    if not in_range:
        return None

    use_cpuinfo = n_cpuinfo > 0 and n_cpuinfo >= n_scaling
    resolved: list[tuple[int, frozenset[int]]] = []
    for policy, clamped in in_range:
        khz = policy.cpuinfo_khz if use_cpuinfo else policy.scaling_khz
        if khz <= 0:
            continue
        resolved.append((khz, clamped))

    if len(resolved) < 2:
        return None

    min_khz = min(khz for khz, _ in resolved)
    max_khz = max(khz for khz, _ in resolved)
    if (max_khz - min_khz) * 10 < min_khz:
        return None

    seen: set[int] = set()
    p_cpus: set[int] = set()
    e_cpus: set[int] = set()
    for khz, clamped in resolved:
        if seen & clamped:
            return None
        seen.update(clamped)
        if (khz - min_khz) * 20 <= min_khz:
            e_cpus.update(clamped)
        else:
            p_cpus.update(clamped)

    if seen != set(allowed_cpus) or not e_cpus or len(p_cpus) < 2:
        return None
    result = frozenset(p_cpus)
    if result == allowed_cpus:
        return None
    return result


def _read_int(path: Path) -> int:
    try:
        value = int(path.read_text().strip())
        return value if value > 0 else 0
    except (OSError, ValueError):
        return 0


def read_sysfs_policies(cpufreq_root: Path = DEFAULT_CPUFREQ_ROOT) -> list[CpuFreqPolicy]:
    """Read cpufreq policy directories from Linux sysfs."""
    if not cpufreq_root.is_dir():
        return []
    policies: list[CpuFreqPolicy] = []
    try:
        entries = sorted(cpufreq_root.iterdir(), key=lambda p: p.name)
    except OSError:
        return []
    for entry in entries:
        if not entry.name.startswith("policy") or not entry.is_dir():
            continue
        cpus: frozenset[int] = frozenset()
        for name in ("related_cpus", "affected_cpus"):
            try:
                parsed = parse_cpu_list((entry / name).read_text())
            except OSError:
                continue
            if parsed:
                cpus = parsed
                break
        if not cpus:
            continue
        policies.append(
            CpuFreqPolicy(
                cpuinfo_khz=_read_int(entry / "cpuinfo_max_freq"),
                scaling_khz=_read_int(entry / "scaling_max_freq"),
                cpus=cpus,
            )
        )
    return policies


def detect_host_p_core_cpus(
    cpufreq_root: Path = DEFAULT_CPUFREQ_ROOT,
    allowed_cpus: Optional[frozenset[int]] = None,
) -> Optional[frozenset[int]]:
    """Detect P-core CPUs available to the current Linux process."""
    if allowed_cpus is None:
        try:
            allowed_cpus = frozenset(os.sched_getaffinity(0))
        except (AttributeError, OSError):
            return None
    return select_p_core_cpus(read_sysfs_policies(cpufreq_root), allowed_cpus)
