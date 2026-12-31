# SPDX-License-Identifier: GPL-3.0-or-later
"""Analyze cold-vs-warm boot60 critical path, cgroup deltas, and ikernel health."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys

from analyze_boot60_health import scan_ikernel
from analyze_boot60_profile import (
    integer,
    load_samples,
    nested,
    read_json,
    timeline,
    whole_window,
    windows,
)

CPU_STAT_KEYS = (
    "usage_usec",
    "user_usec",
    "system_usec",
    "throttled_usec",
    "nr_throttled",
)
MEMORY_STAT_KEYS = (
    "pgmajfault",
    "workingset_refault_anon",
    "workingset_refault_file",
)
MEMORY_EVENT_KEYS = ("max", "oom", "oom_kill")
PSI_TOTAL_RE = re.compile(r"^(some|full)\b.*\btotal=(\d+)\b")


def parse_psi_totals(text: object) -> dict[str, int | None]:
    """Parse Linux PSI text into some_total and full_total integer totals."""
    result: dict[str, int | None] = {"some_total": None, "full_total": None}
    if not isinstance(text, str):
        return result
    for line in text.splitlines():
        match = PSI_TOTAL_RE.match(line.strip())
        if match:
            kind, total = match.group(1), int(match.group(2))
            result[f"{kind}_total"] = total
    return result


def _delta(first: object, last: object) -> int | None:
    if isinstance(first, int) and not isinstance(first, bool) and isinstance(last, int) and not isinstance(last, bool):
        return last - first
    return None


def _max_int(values: list[object]) -> int | None:
    ints = [v for v in values if integer(v)]
    return max(ints) if ints else None


def extract_cgroup_window(samples: list[dict], start_ns: int, end_ns: int) -> dict | None:
    """Compute first-to-last cgroup deltas and maxes for samples in [start_ns, end_ns]."""
    in_window = [
        s for s in samples
        if integer(s.get("monotonic_ns")) and start_ns <= s["monotonic_ns"] <= end_ns
    ]
    if not in_window:
        return None
    first, last = in_window[0], in_window[-1]

    cpu_stat = {
        key: _delta(nested(first, "cgroup", "cpu_stat", key), nested(last, "cgroup", "cpu_stat", key))
        for key in CPU_STAT_KEYS
    }
    first_psi = parse_psi_totals(nested(first, "cgroup", "cpu_pressure"))
    last_psi = parse_psi_totals(nested(last, "cgroup", "cpu_pressure"))
    cpu_pressure = {
        key: _delta(first_psi.get(key), last_psi.get(key))
        for key in ("some_total", "full_total")
    }
    memory_stat_bytes = {
        key: _delta(
            nested(first, "cgroup", "memory_stat_bytes", key),
            nested(last, "cgroup", "memory_stat_bytes", key),
        )
        for key in MEMORY_STAT_KEYS
    }
    memory_events = {
        key: _delta(
            nested(first, "cgroup", "memory_events", key),
            nested(last, "cgroup", "memory_events", key),
        )
        for key in MEMORY_EVENT_KEYS
    }
    return {
        "sample_count": len(in_window),
        "first_monotonic_ns": first["monotonic_ns"],
        "last_monotonic_ns": last["monotonic_ns"],
        "cpu_stat": cpu_stat,
        "cpu_pressure": cpu_pressure,
        "memory_stat_bytes": memory_stat_bytes,
        "memory_current_bytes_max": _max_int(
            [nested(s, "cgroup", "memory_current_bytes") for s in in_window]
        ),
        "memory_swap_current_bytes_max": _max_int(
            [nested(s, "cgroup", "memory_swap_current_bytes") for s in in_window]
        ),
        "memory_events": memory_events,
    }


def analyze_phase(run_dir: Path, phase: str) -> dict:
    """Analyze a single boot60 phase (cold or warm)."""
    phase_dir = run_dir / phase
    ikernel = scan_ikernel(phase_dir / "ikernel.log")
    shed_lines = ikernel.get("shed_line_count")
    asd_abort_lines = ikernel.get("asd_abort_line_count")

    try:
        markers = timeline(phase_dir)
    except ValueError as exc:
        return {
            "status": "incomplete",
            "reason": str(exc),
            "shed_lines": shed_lines,
            "asd_abort_lines": asd_abort_lines,
        }

    t0 = markers["start_ns"]
    frame_1 = markers["frame_1_encode_ns"]
    home_a = markers["home_a_published_ns"]
    home_b = markers.get("home_b_published_ns")

    whole = whole_window(run_dir, phase)
    _, win_rows = windows(run_dir, phase)
    samples = load_samples(phase_dir / "metrics.boot90-profile.jsonl")

    return {
        "status": "observed",
        "t0_to_f_ns": frame_1 - t0,
        "f_to_a_ns": home_a - frame_1,
        "a_to_b_ns": (home_b - home_a) if integer(home_b) and home_b >= home_a else None,
        "whole_window": whole,
        "windows_5s": win_rows,
        "cgroup_t0_to_f": extract_cgroup_window(samples, t0, frame_1),
        "cgroup_f_to_a": extract_cgroup_window(samples, frame_1, home_a),
        "shed_lines": shed_lines,
        "asd_abort_lines": asd_abort_lines,
    }


def compute_cold_minus_warm(cold: dict, warm: dict) -> dict[str, int | None]:
    """Compute cold - warm deltas for key critical-path and cgroup metrics."""
    pairs = {
        "t0_to_f_ns": (cold.get("t0_to_f_ns"), warm.get("t0_to_f_ns")),
        "f_to_a_ns": (cold.get("f_to_a_ns"), warm.get("f_to_a_ns")),
        "runtime_ns": (
            nested(cold, "whole_window", "runtime_ns"),
            nested(warm, "whole_window", "runtime_ns"),
        ),
        "runqueue_ns": (
            nested(cold, "whole_window", "runqueue_ns"),
            nested(warm, "whole_window", "runqueue_ns"),
        ),
        "residual_ns": (
            nested(cold, "whole_window", "residual_ns"),
            nested(warm, "whole_window", "residual_ns"),
        ),
        "throttled_usec": (
            nested(cold, "cgroup_f_to_a", "cpu_stat", "throttled_usec"),
            nested(warm, "cgroup_f_to_a", "cpu_stat", "throttled_usec"),
        ),
        "pgmajfault": (
            nested(cold, "cgroup_f_to_a", "memory_stat_bytes", "pgmajfault"),
            nested(warm, "cgroup_f_to_a", "memory_stat_bytes", "pgmajfault"),
        ),
        "shed_lines": (cold.get("shed_lines"), warm.get("shed_lines")),
        "asd_abort_lines": (cold.get("asd_abort_lines"), warm.get("asd_abort_lines")),
    }
    return {key: _delta(w, c) for key, (c, w) in pairs.items()}


def analyze_run(run_dir: Path) -> dict:
    """Analyze cold and warm phases of a boot60 run directory."""
    cold = analyze_phase(run_dir, "cold")
    warm = analyze_phase(run_dir, "warm")
    return {
        "run_id": str(run_dir.resolve()),
        "cold": cold,
        "warm": warm,
        "cold_minus_warm": compute_cold_minus_warm(cold, warm),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path, help="run directory containing cold and warm")
    parser.add_argument("--output", type=Path, help="write JSON output to this file")
    args = parser.parse_args(argv)

    report = analyze_run(args.run)
    payload = json.dumps(report, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(payload, encoding="utf-8")
    else:
        sys.stdout.write(payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
