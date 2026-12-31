# SPDX-License-Identifier: GPL-3.0-or-later
"""Analyze tcg-breakdown snapshots for SpringBoard's main thread across boot60 phases.

Reuses timeline and profile parsing from analyze_boot60_profile.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from analyze_boot60_profile import integer, load_samples, main_thread, read_json, timeline

MIN_TSC_SPAN_NS = 1_000_000_000

TSC_BUCKETS = (
    ("exec", "exec_tsc"),
    ("translate", "translate_tsc"),
    ("lookup", "lookup_tsc"),
    ("flush", "flush_tsc"),
    ("inv", "inv_tsc"),
    ("syscall", "syscall_tsc"),
)

COUNT_KEYS = (
    "exec_entries",
    "lookup_calls",
    "lookup_misses",
    "translate_count",
    "cap_flush_serial",
    "cap_flush_queued",
    "inv_calls",
    "syscall_count",
)

ALL_KEYS = (
    "pid",
    "tid",
    "monotonic_ns",
    "tsc",
    *(key for _, key in TSC_BUCKETS),
    *COUNT_KEYS,
)


def parse_breakdown_line(line: str) -> dict[str, int] | None:
    """Parse a single key=value tcg-breakdown line into integers."""
    stripped = line.strip()
    if not stripped:
        return None
    record: dict[str, int] = {}
    for token in stripped.split():
        if "=" not in token:
            continue
        key, raw_value = token.split("=", 1)
        if key not in ALL_KEYS:
            continue
        try:
            value = int(raw_value)
        except ValueError:
            return None
        if not integer(value):
            return None
        record[key] = value
    if not all(key in record for key in ALL_KEYS):
        return None
    return record


def load_breakdown_snapshots(path: Path, tid: int, pid: int | None = None) -> list[dict[str, int]]:
    """Load and sort bd.<pid> snapshots matching tid (and optional pid) by monotonic_ns."""
    try:
        with path.open(encoding="utf-8") as source:
            records = []
            for line in source:
                parsed = parse_breakdown_line(line)
                if parsed is not None and parsed["tid"] == tid and (pid is None or parsed["pid"] == pid):
                    records.append(parsed)
    except (OSError, UnicodeError):
        return []
    records.sort(key=lambda item: item["monotonic_ns"])
    return records


def find_springboard_pid(samples: list[dict]) -> int | None:
    """Find SpringBoard main-thread PID from boot90 profile samples."""
    for sample in samples:
        thread = main_thread(sample)
        if thread is not None:
            proc, _ = thread
            return proc["pid"]
    return None


def derive_tsc_hz(snapshots: list[dict[str, int]]) -> float | None:
    """Derive TSC frequency from the first and last snapshot if span >= 1s."""
    if len(snapshots) < 2:
        return None
    first, last = snapshots[0], snapshots[-1]
    span_ns = last["monotonic_ns"] - first["monotonic_ns"]
    delta_tsc = last["tsc"] - first["tsc"]
    if span_ns < MIN_TSC_SPAN_NS or delta_tsc <= 0:
        return None
    return delta_tsc / (span_ns / 1_000_000_000.0)


def select_through_a(snapshots: list[dict[str, int]], home_a_ns: int) -> dict[str, int] | None:
    """Return the latest snapshot with monotonic_ns <= home_a_ns."""
    candidates = [s for s in snapshots if s["monotonic_ns"] <= home_a_ns]
    return candidates[-1] if candidates else None


def select_f_to_a_snapshots(
    snapshots: list[dict[str, int]],
    frame_1_ns: int,
    home_a_ns: int,
) -> list[dict[str, int]]:
    """Return all snapshots strictly inside [frame_1_ns, home_a_ns]."""
    return [
        s for s in snapshots
        if frame_1_ns <= s["monotonic_ns"] <= home_a_ns
    ]


def select_f_to_a_window(
    snapshots: list[dict[str, int]],
    frame_1_ns: int,
    home_a_ns: int,
) -> tuple[dict[str, int], dict[str, int]] | None:
    """Return (start_snap, end_snap) strictly inside [frame_1_ns, home_a_ns] with start < end."""
    inside = select_f_to_a_snapshots(snapshots, frame_1_ns, home_a_ns)
    if len(inside) < 2:
        return None
    start_snap, end_snap = inside[0], inside[-1]
    if start_snap["monotonic_ns"] >= end_snap["monotonic_ns"]:
        return None
    return start_snap, end_snap


def window_coverage(
    start_ns: int,
    end_ns: int,
    frame_1_ns: int,
    home_a_ns: int,
) -> dict[str, int | float | None]:
    """Compute explicit window coverage without extrapolating missing edges."""
    window_ns = home_a_ns - frame_1_ns
    covered_ns = end_ns - start_ns
    coverage_ratio = (covered_ns / window_ns) if window_ns > 0 else None
    return {
        "window_ns": window_ns,
        "covered_ns": covered_ns,
        "coverage_ratio": coverage_ratio,
        "uncovered_head_ns": start_ns - frame_1_ns,
        "uncovered_tail_ns": home_a_ns - end_ns,
    }


def validate_monotonic_delta(
    end_snap: dict[str, int],
    start_snap: dict[str, int],
) -> str | None:
    """Return an error reason if PID/TID mismatch or any counter decreased."""
    if end_snap["pid"] != start_snap["pid"] or end_snap["tid"] != start_snap["tid"]:
        return "pid_tid_mismatch"
    if end_snap["monotonic_ns"] <= start_snap["monotonic_ns"]:
        return "non_increasing_monotonic_ns"
    if end_snap["tsc"] < start_snap["tsc"]:
        return "tsc_reset_or_negative_delta"
    keys = [*(key for _, key in TSC_BUCKETS), *COUNT_KEYS]
    for key in keys:
        if end_snap[key] < start_snap[key]:
            return f"negative_delta:{key}"
    return None


def snapshot_delta(end_snap: dict[str, int], start_snap: dict[str, int] | None) -> dict[str, int]:
    """Compute counter deltas from start_snap to end_snap (or cumulative if start_snap is None)."""
    keys = [*(key for _, key in TSC_BUCKETS), *COUNT_KEYS]
    if start_snap is None:
        return {key: end_snap[key] for key in keys}
    return {key: end_snap[key] - start_snap[key] for key in keys}


def summarize_window(delta: dict[str, int], tsc_hz: float | None) -> dict[str, object]:
    """Convert TSC deltas to seconds, compute total_accounted_s, percentages, and raw counts."""
    counts = {key: delta[key] for key in COUNT_KEYS}
    if tsc_hz is None or tsc_hz <= 0:
        return {
            "seconds": {f"{name}_s": None for name, _ in TSC_BUCKETS},
            "percentages": {f"{name}_pct": None for name, _ in TSC_BUCKETS},
            "total_accounted_s": None,
            "counts": counts,
        }
    seconds = {f"{name}_s": delta[tsc_key] / tsc_hz for name, tsc_key in TSC_BUCKETS}
    total_accounted_s = sum(seconds.values())
    if total_accounted_s > 0:
        percentages = {
            f"{name}_pct": (seconds[f"{name}_s"] / total_accounted_s) * 100.0
            for name, _ in TSC_BUCKETS
        }
    else:
        percentages = {f"{name}_pct": None for name, _ in TSC_BUCKETS}
    return {
        "seconds": seconds,
        "percentages": percentages,
        "total_accounted_s": total_accounted_s,
        "counts": counts,
    }


def analyze_phase(phase_dir: Path, breakdown_dir: Path) -> dict[str, object]:
    """Analyze a single run phase directory (cold/ or warm/) with its breakdown directory."""
    markers = timeline(phase_dir)
    samples = load_samples(phase_dir / "metrics.boot90-profile.jsonl")
    pid = find_springboard_pid(samples)
    if pid is None:
        return {
            "status": "missing_springboard_pid",
            "phase_dir": str(phase_dir),
            "timeline": markers,
        }

    bd_path = breakdown_dir / f"bd.{pid}"
    if not bd_path.is_file():
        return {
            "status": "missing_breakdown_file",
            "phase_dir": str(phase_dir),
            "springboard_pid": pid,
            "breakdown_path": str(bd_path),
            "timeline": markers,
        }

    snapshots = load_breakdown_snapshots(bd_path, tid=pid, pid=pid)
    if not snapshots:
        return {
            "status": "no_snapshots",
            "phase_dir": str(phase_dir),
            "springboard_pid": pid,
            "breakdown_path": str(bd_path),
            "timeline": markers,
        }

    tsc_hz = derive_tsc_hz(snapshots)
    through_a_snap = select_through_a(snapshots, markers["home_a_published_ns"])
    f_to_a_snaps = select_f_to_a_snapshots(
        snapshots,
        markers["frame_1_encode_ns"],
        markers["home_a_published_ns"],
    )

    through_a = None
    if through_a_snap is not None:
        through_a = {
            "end_monotonic_ns": through_a_snap["monotonic_ns"],
            **summarize_window(snapshot_delta(through_a_snap, None), tsc_hz),
        }

    f_to_a: dict[str, object] | None = None
    if len(f_to_a_snaps) >= 2:
        start_snap, end_snap = f_to_a_snaps[0], f_to_a_snaps[-1]
        coverage = window_coverage(
            start_snap["monotonic_ns"],
            end_snap["monotonic_ns"],
            markers["frame_1_encode_ns"],
            markers["home_a_published_ns"],
        )
        error: str | None = None
        for prev_snap, curr_snap in zip(f_to_a_snaps, f_to_a_snaps[1:]):
            error = validate_monotonic_delta(curr_snap, prev_snap)
            if error is not None:
                break
        if error is not None:
            f_to_a = {
                "status": "invalid",
                "error": error,
                "start_monotonic_ns": start_snap["monotonic_ns"],
                "end_monotonic_ns": end_snap["monotonic_ns"],
                **coverage,
            }
        else:
            f_to_a = {
                "status": "observed",
                "start_monotonic_ns": start_snap["monotonic_ns"],
                "end_monotonic_ns": end_snap["monotonic_ns"],
                **coverage,
                **summarize_window(snapshot_delta(end_snap, start_snap), tsc_hz),
            }

    return {
        "status": "observed",
        "phase_dir": str(phase_dir),
        "springboard_pid": pid,
        "breakdown_path": str(bd_path),
        "snapshot_count": len(snapshots),
        "tsc_hz": tsc_hz,
        "tsc_wall_note": (
            "TSC deltas measure wall-clock elapsed cycles between instrumentation points, "
            "which includes CPU runtime, blocked/sleeping time, and runqueue wait time; "
            "they are not pure CPU-on-core time."
        ),
        "through_a": through_a,
        "f_to_a": f_to_a,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path, help="run directory containing cold and warm")
    parser.add_argument("--phase", choices=("cold", "warm"), required=True)
    parser.add_argument("--breakdown-dir", type=Path, required=True, help="directory containing bd.<pid> files")
    args = parser.parse_args(argv)
    try:
        report = analyze_phase(args.run / args.phase, args.breakdown_dir)
    except ValueError as error:
        parser.error(str(error))
    json.dump(report, sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
