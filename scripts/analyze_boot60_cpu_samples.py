# SPDX-License-Identifier: GPL-3.0-or-later
"""Analyze smp.<pid> CPU sampling snapshots for SpringBoard's main thread.

Reuses timeline and profile parsing from analyze_boot60_profile and
find_springboard_pid from analyze_boot60_tcg_breakdown.
"""
from __future__ import annotations

import argparse
from bisect import bisect_right
import json
from pathlib import Path
import subprocess
import sys

from analyze_boot60_profile import integer, load_samples, timeline
from analyze_boot60_tcg_breakdown import find_springboard_pid, window_coverage

SUMMARY_INT_KEYS = (
    "pid",
    "tid",
    "monotonic_ns",
    "total",
    "jit",
    "qemu",
    "other",
    "overflow",
)
SUMMARY_HEX_KEYS = ("elf_bias",)
SUMMARY_OPTIONAL_INT_KEYS = ("jmp_hits", "jmp_misses")
SUMMARY_ALL_KEYS = (*SUMMARY_INT_KEYS, *SUMMARY_HEX_KEYS)
SUMMARY_ALLOWED_KEYS = (*SUMMARY_ALL_KEYS, *SUMMARY_OPTIONAL_INT_KEYS)

PC_INT_KEYS = ("pid", "tid", "monotonic_ns", "count")
PC_HEX_KEYS = ("off",)
PC_ALL_KEYS = (*PC_INT_KEYS, *PC_HEX_KEYS)

DELTA_KEYS = ("total", "jit", "qemu", "other", "overflow")
PCT_KEYS = ("jit", "qemu", "other")

TCG_CODEGEN_PREFIXES = ("tcg_", "tb_gen_code", "setjmp_gen_code", "disas_", "gen_")
SYSCALL_PREFIXES = ("do_syscall", "sys_", "lock_user", "unlock_user")
EXEC_LOOKUP_PREFIXES = ("cpu_tb_exec", "cpu_exec", "tb_lookup", "tb_")


def _parse_int_token(raw_value: str, is_hex: bool) -> int | None:
    try:
        value = int(raw_value, 16 if is_hex else 10)
    except ValueError:
        return None
    return value if integer(value) else None


def parse_summary_line(line: str) -> dict[str, int] | None:
    """Parse an smp_summary line into a dictionary of non-negative integers."""
    tokens = line.strip().split()
    if not tokens or tokens[0] != "smp_summary":
        return None
    record: dict[str, int] = {}
    for token in tokens[1:]:
        if "=" not in token:
            continue
        key, raw_value = token.split("=", 1)
        if key not in SUMMARY_ALLOWED_KEYS:
            continue
        value = _parse_int_token(raw_value, is_hex=key in SUMMARY_HEX_KEYS)
        if value is None:
            return None
        record[key] = value
    if not all(key in record for key in SUMMARY_ALL_KEYS):
        return None
    return record


def parse_pc_line(line: str) -> dict[str, int] | None:
    """Parse an smp_pc line into a dictionary of non-negative integers."""
    tokens = line.strip().split()
    if not tokens or tokens[0] != "smp_pc":
        return None
    record: dict[str, int] = {}
    for token in tokens[1:]:
        if "=" not in token:
            continue
        key, raw_value = token.split("=", 1)
        if key not in PC_ALL_KEYS:
            continue
        value = _parse_int_token(raw_value, is_hex=key in PC_HEX_KEYS)
        if value is None:
            return None
        record[key] = value
    if not all(key in record for key in PC_ALL_KEYS):
        return None
    return record


def load_smp_data(path: Path, tid: int) -> tuple[list[dict[str, int]], dict[int, list[dict[str, int]]]]:
    """Load smp_summary records and smp_pc entries grouped by monotonic_ns for tid."""
    summaries: list[dict[str, int]] = []
    pcs_by_ns: dict[int, list[dict[str, int]]] = {}
    try:
        with path.open(encoding="utf-8") as source:
            for line in source:
                stripped = line.strip()
                if stripped.startswith("smp_summary "):
                    parsed = parse_summary_line(stripped)
                    if parsed is not None and parsed["tid"] == tid:
                        summaries.append(parsed)
                elif stripped.startswith("smp_pc "):
                    parsed = parse_pc_line(stripped)
                    if parsed is not None and parsed["tid"] == tid:
                        pcs_by_ns.setdefault(parsed["monotonic_ns"], []).append(parsed)
    except (OSError, UnicodeError):
        return [], {}
    summaries.sort(key=lambda item: item["monotonic_ns"])
    return summaries, pcs_by_ns


def select_through_a(summaries: list[dict[str, int]], home_a_ns: int) -> dict[str, int] | None:
    """Return the latest summary with monotonic_ns <= home_a_ns."""
    candidates = [s for s in summaries if s["monotonic_ns"] <= home_a_ns]
    return candidates[-1] if candidates else None


def select_f_to_a_snapshots(
    summaries: list[dict[str, int]],
    frame_1_ns: int,
    home_a_ns: int,
) -> list[dict[str, int]]:
    """Return all summaries strictly inside [frame_1_ns, home_a_ns]."""
    return [
        s for s in summaries
        if frame_1_ns <= s["monotonic_ns"] <= home_a_ns
    ]


def select_f_to_a_window(
    summaries: list[dict[str, int]],
    frame_1_ns: int,
    home_a_ns: int,
) -> tuple[dict[str, int], dict[str, int]] | None:
    """Return (start_snap, end_snap) strictly inside [frame_1_ns, home_a_ns] with start < end."""
    inside = select_f_to_a_snapshots(summaries, frame_1_ns, home_a_ns)
    if len(inside) < 2:
        return None
    start_snap, end_snap = inside[0], inside[-1]
    if start_snap["monotonic_ns"] >= end_snap["monotonic_ns"]:
        return None
    return start_snap, end_snap


def validate_smp_delta(
    end_snap: dict[str, int],
    start_snap: dict[str, int],
) -> str | None:
    """Return an error reason if PID/TID mismatch or any monotonic counter decreased."""
    if end_snap["pid"] != start_snap["pid"] or end_snap["tid"] != start_snap["tid"]:
        return "pid_tid_mismatch"
    if end_snap["monotonic_ns"] <= start_snap["monotonic_ns"]:
        return "non_increasing_monotonic_ns"
    for key in DELTA_KEYS:
        if end_snap[key] < start_snap[key]:
            return f"negative_delta:{key}"
    for key in SUMMARY_OPTIONAL_INT_KEYS:
        if key in end_snap and key in start_snap and end_snap[key] < start_snap[key]:
            return f"negative_delta:{key}"
    return None


def summary_delta(end_snap: dict[str, int], start_snap: dict[str, int] | None) -> dict[str, int]:
    """Compute counter deltas from start_snap to end_snap (or cumulative if start_snap is None)."""
    if start_snap is None:
        result = {key: end_snap[key] for key in DELTA_KEYS}
        for key in SUMMARY_OPTIONAL_INT_KEYS:
            if key in end_snap:
                result[key] = end_snap[key]
        return result
    result = {key: end_snap[key] - start_snap[key] for key in DELTA_KEYS}
    for key in SUMMARY_OPTIONAL_INT_KEYS:
        if key in end_snap and key in start_snap:
            result[key] = end_snap[key] - start_snap[key]
    return result


def summarize_counts(delta: dict[str, int]) -> dict[str, object]:
    """Compute count fields and jit_pct / qemu_pct / other_pct percentages."""
    total = delta["total"]
    if total > 0:
        percentages = {f"{key}_pct": (delta[key] / total) * 100.0 for key in PCT_KEYS}
    else:
        percentages = {f"{key}_pct": None for key in PCT_KEYS}
    result: dict[str, object] = {
        **{key: delta[key] for key in DELTA_KEYS},
        **percentages,
    }
    if "jmp_hits" in delta and "jmp_misses" in delta:
        jmp_hits = delta["jmp_hits"]
        jmp_misses = delta["jmp_misses"]
        jmp_total = jmp_hits + jmp_misses
        result["jmp_hits"] = jmp_hits
        result["jmp_misses"] = jmp_misses
        result["jmp_hit_rate"] = (jmp_hits / jmp_total) * 100.0 if jmp_total > 0 else None
    return result


def load_nm_symbols(qemu_binary: Path) -> list[tuple[int, str]]:
    """Run `nm -n --defined-only <qemu_binary>` and return sorted (addr, name) pairs."""
    try:
        proc = subprocess.run(
            ["nm", "-n", "--defined-only", str(qemu_binary)],
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
    except OSError:
        return []
    if proc.returncode != 0:
        return []
    symbols: list[tuple[int, str]] = []
    for line in proc.stdout.splitlines():
        parts = line.split()
        if len(parts) < 3:
            continue
        try:
            addr = int(parts[0], 16)
        except ValueError:
            continue
        symbols.append((addr, parts[2]))
    symbols.sort(key=lambda item: item[0])
    return symbols


def resolve_symbol(symbols: list[tuple[int, str]], offset: int) -> str:
    """Resolve an offset to the nearest preceding symbol via binary search."""
    if not symbols:
        return f"0x{offset:x}"
    addrs = [item[0] for item in symbols]
    idx = bisect_right(addrs, offset) - 1
    if idx < 0:
        return f"0x{offset:x}"
    return symbols[idx][1]


def categorize_symbol(name: str) -> str:
    """Classify a QEMU C symbol into one of the reporting categories."""
    if name.startswith("helper_"):
        return "helpers"
    if name.startswith(TCG_CODEGEN_PREFIXES):
        return "tcg_codegen"
    if name.startswith(SYSCALL_PREFIXES):
        return "syscall"
    if name.startswith(EXEC_LOOKUP_PREFIXES):
        return "exec_lookup"
    return "other_qemu"


def symbolize_pcs(
    pc_entries: list[dict[str, int]],
    total_samples: int,
    symbols: list[tuple[int, str]],
) -> tuple[dict[str, dict[str, object]], list[dict[str, object]]]:
    """Symbolize smp_pc entries, returning (categories_summary, top_functions)."""
    func_counts: dict[str, int] = {}
    for entry in pc_entries:
        name = resolve_symbol(symbols, entry["off"])
        func_counts[name] = func_counts.get(name, 0) + entry["count"]

    categories: dict[str, int] = {
        "helpers": 0,
        "tcg_codegen": 0,
        "syscall": 0,
        "exec_lookup": 0,
        "other_qemu": 0,
    }
    top_functions: list[dict[str, object]] = []
    for name, count in sorted(func_counts.items(), key=lambda item: (-item[1], item[0])):
        category = categorize_symbol(name)
        categories[category] += count
        pct = (count / total_samples) * 100.0 if total_samples > 0 else None
        top_functions.append({
            "symbol": name,
            "category": category,
            "count": count,
            "pct_of_total": pct,
        })

    category_summary = {
        cat: {
            "count": count,
            "pct_of_total": (count / total_samples) * 100.0 if total_samples > 0 else None,
        }
        for cat, count in categories.items()
    }
    return category_summary, top_functions


def analyze_phase(
    phase_dir: Path,
    breakdown_dir: Path,
    qemu_binary: Path | None = None,
) -> dict[str, object]:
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

    smp_path = breakdown_dir / f"smp.{pid}"
    if not smp_path.is_file():
        return {
            "status": "missing_smp_file",
            "phase_dir": str(phase_dir),
            "springboard_pid": pid,
            "smp_path": str(smp_path),
            "timeline": markers,
        }

    summaries, pcs_by_ns = load_smp_data(smp_path, tid=pid)
    if not summaries:
        return {
            "status": "no_snapshots",
            "phase_dir": str(phase_dir),
            "springboard_pid": pid,
            "smp_path": str(smp_path),
            "timeline": markers,
        }

    through_a_snap = select_through_a(summaries, markers["home_a_published_ns"])
    f_to_a_snaps = select_f_to_a_snapshots(
        summaries,
        markers["frame_1_encode_ns"],
        markers["home_a_published_ns"],
    )

    cumulative_through_a: dict[str, object] | None = None
    categories = None
    top_functions = None
    if through_a_snap is not None:
        pc_entries = pcs_by_ns.get(through_a_snap["monotonic_ns"], [])
        pc_table_accounted_samples = sum(entry["count"] for entry in pc_entries)
        pc_table_truncated_samples = through_a_snap["qemu"] - pc_table_accounted_samples
        cumulative_through_a = {
            "end_monotonic_ns": through_a_snap["monotonic_ns"],
            **summarize_counts(summary_delta(through_a_snap, None)),
            "pc_table_accounted_samples": pc_table_accounted_samples,
            "pc_table_truncated_samples": pc_table_truncated_samples,
        }
        if pc_entries:
            symbols = load_nm_symbols(qemu_binary) if qemu_binary is not None else []
            categories, top_functions = symbolize_pcs(pc_entries, through_a_snap["total"], symbols)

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
            error = validate_smp_delta(curr_snap, prev_snap)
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
                **summarize_counts(summary_delta(end_snap, start_snap)),
            }

    return {
        "status": "observed",
        "phase_dir": str(phase_dir),
        "springboard_pid": pid,
        "smp_path": str(smp_path),
        "snapshot_count": len(summaries),
        "cumulative_through_a": cumulative_through_a,
        "f_to_a": f_to_a,
        "pc_table_scope": "cumulative_through_a",
        "categories": categories,
        "top_functions": top_functions,
        "caveats": [
            "smp_pc entries are 64-byte bucketized and truncated to the top-32 buckets per snapshot; "
            "pc_table_truncated_samples = qemu - pc_table_accounted_samples.",
            "categories and top_functions belong to cumulative_through_a only; top-32 smp_pc counts "
            "are not subtracted across snapshots.",
            "Timer-based sampling is subject to timer overrun/sampling bias.",
            "Shared QEMU functions such as interval_tree_iter_first and qht_lookup_custom are not "
            "exclusively attributable to indirect branches without call-stack evidence.",
        ],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path, help="run directory containing cold and warm")
    parser.add_argument("--phase", choices=("cold", "warm"), required=True)
    parser.add_argument("--breakdown-dir", type=Path, required=True, help="directory containing smp.<pid> files")
    parser.add_argument("--qemu-binary", type=Path, default=None, help="optional QEMU binary for nm symbolization")
    args = parser.parse_args(argv)
    try:
        report = analyze_phase(args.run / args.phase, args.breakdown_dir, qemu_binary=args.qemu_binary)
    except ValueError as error:
        parser.error(str(error))
    json.dump(report, sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
