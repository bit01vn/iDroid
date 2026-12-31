# SPDX-License-Identifier: GPL-3.0-or-later
"""Bounded cgroup process-level CPU, memory, fault, and context-switch collector."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import time
from typing import Any


DEFAULT_INTERVAL_S = 1.0
MIN_INTERVAL_S = 0.5
MAX_INTERVAL_S = 10.0
DEFAULT_MAX_BYTES = 16 * 1024 * 1024
MAX_ALLOWED_BYTES = 64 * 1024 * 1024
MAX_DURATION_S = 86400.0

_QEMU_VALUE_FLAGS = frozenset({
    "-B", "-D", "-E", "-L", "-M", "-R", "-U", "-cpu", "-d", "-g",
    "-p", "-r", "-s", "-seed", "-trace",
})


def parse_proc_stat(stat_text: str) -> dict[str, Any]:
    """Parse /proc/<pid>/stat into process identity and accounting fields."""
    l_paren = stat_text.find("(")
    r_paren = stat_text.rfind(")")
    if l_paren == -1 or r_paren == -1 or r_paren <= l_paren:
        raise ValueError("Invalid /proc/<pid>/stat format")

    comm = stat_text[l_paren + 1 : r_paren]
    rest = stat_text[r_paren + 1 :].strip().split()
    if len(rest) < 20:
        raise ValueError("Truncated /proc/<pid>/stat fields")

    return {
        "comm": comm,
        "minflt": int(rest[7]),
        "majflt": int(rest[9]),
        "utime": int(rest[11]),
        "stime": int(rest[12]),
        "nice": int(rest[16]),
        "starttime": int(rest[19]),
    }


def parse_proc_status(status_text: str) -> dict[str, int]:
    """Parse VmRSS (KiB) and context switch counts from /proc/<pid>/status."""
    result = {
        "vm_rss_kib": 0,
        "voluntary_ctxt_switches": 0,
        "nonvoluntary_ctxt_switches": 0,
    }
    for line in status_text.splitlines():
        if ":" not in line:
            continue
        key, raw_val = line.split(":", 1)
        val_parts = raw_val.strip().split()
        if not val_parts:
            continue
        if key == "VmRSS":
            result["vm_rss_kib"] = int(val_parts[0])
        elif key == "voluntary_ctxt_switches":
            result["voluntary_ctxt_switches"] = int(val_parts[0])
        elif key == "nonvoluntary_ctxt_switches":
            result["nonvoluntary_ctxt_switches"] = int(val_parts[0])
    return result


def extract_guest_name(comm: str, cmdline_bytes: bytes) -> str:
    """Extract guest executable basename when running under qemu-aarch64."""
    args = [arg for arg in cmdline_bytes.decode("utf-8", errors="replace").split("\x00") if arg]
    if not args:
        return comm

    exe_base = os.path.basename(args[0])
    if comm != "qemu-aarch64" and not exe_base.startswith("qemu-aarch64"):
        return comm

    i = 1
    while i < len(args):
        arg = args[i]
        if arg == "--":
            if i + 1 < len(args):
                return os.path.basename(args[i + 1])
            break
        if arg.startswith("-"):
            if arg in _QEMU_VALUE_FLAGS:
                i += 2
                continue
            i += 1
            continue
        return os.path.basename(arg)
    return comm


def parse_kv_stat(text: str) -> dict[str, int]:
    """Parse whitespace-delimited key-value cgroup stat files."""
    out: dict[str, int] = {}
    for line in text.splitlines():
        parts = line.strip().split()
        if len(parts) >= 2:
            try:
                out[parts[0]] = int(parts[1])
            except ValueError:
                continue
    return out


def discover_cgroup_dir(base_dir: Path = Path("/sys/fs/cgroup/user.slice")) -> Path:
    """Auto-discover an active run-*.scope cgroup directory."""
    if not base_dir.exists():
        raise FileNotFoundError(f"Cgroup base directory not found: {base_dir}")
    for scope_dir in sorted(base_dir.rglob("run-*.scope")):
        procs_file = scope_dir / "cgroup.procs"
        if procs_file.is_file():
            content = procs_file.read_text(encoding="utf-8", errors="replace").strip()
            if content:
                return scope_dir
    raise FileNotFoundError(f"No active run-*.scope found under {base_dir}")


def _read_text_if_exists(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def sample_cgroup(
    cgroup_dir: Path,
    proc_root: Path = Path("/proc"),
    clk_tck: int | None = None,
) -> dict[str, Any]:
    """Collect a single bounded snapshot of cgroup and per-process metrics."""
    if clk_tck is None:
        clk_tck = os.sysconf("SC_CLK_TCK")

    ts_ns = time.monotonic_ns()
    cpu_stat = parse_kv_stat(_read_text_if_exists(cgroup_dir / "cpu.stat") or "")
    cgroup_stat = parse_kv_stat(_read_text_if_exists(cgroup_dir / "cgroup.stat") or "")
    mem_raw = (_read_text_if_exists(cgroup_dir / "memory.current") or "0").strip()
    memory_current = int(mem_raw) if mem_raw.isdigit() else 0

    procs_text = _read_text_if_exists(cgroup_dir / "cgroup.procs") or ""
    pids = [int(line) for line in procs_text.splitlines() if line.strip().isdigit()]

    processes: list[dict[str, Any]] = []
    for pid in pids:
        pdir = proc_root / str(pid)
        stat_text = _read_text_if_exists(pdir / "stat")
        if stat_text is None:
            continue
        try:
            stat = parse_proc_stat(stat_text)
        except ValueError:
            continue

        status_text = _read_text_if_exists(pdir / "status") or ""
        status = parse_proc_status(status_text)

        try:
            cmdline_bytes = (pdir / "cmdline").read_bytes()
        except OSError:
            cmdline_bytes = b""

        guest_name = extract_guest_name(stat["comm"], cmdline_bytes)
        processes.append({
            "pid": pid,
            "starttime": stat["starttime"],
            "comm": stat["comm"],
            "guest_name": guest_name,
            "nice": stat["nice"],
            "user_s": stat["utime"] / clk_tck,
            "system_s": stat["stime"] / clk_tck,
            "cpu_s": (stat["utime"] + stat["stime"]) / clk_tck,
            "minflt": stat["minflt"],
            "majflt": stat["majflt"],
            "vm_rss_kib": status["vm_rss_kib"],
            "voluntary_ctxt_switches": status["voluntary_ctxt_switches"],
            "nonvoluntary_ctxt_switches": status["nonvoluntary_ctxt_switches"],
        })

    return {
        "ts_ns": ts_ns,
        "cgroup_dir": str(cgroup_dir),
        "cpu_stat": {
            "usage_usec": cpu_stat.get("usage_usec", 0),
            "throttled_usec": cpu_stat.get("throttled_usec", 0),
            "nr_throttled": cpu_stat.get("nr_throttled", 0),
        },
        "cgroup_stat": cgroup_stat,
        "memory_current": memory_current,
        "processes": processes,
    }


def summarize_cgroup_processes(
    jsonl_path: Path | str,
    start_ns: int | None = None,
    end_ns: int | None = None,
) -> dict[str, Any]:
    """Summarize per-identity and aggregated process metrics from a JSONL log."""
    path = Path(jsonl_path)
    samples: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            rec = json.loads(line)
            ts = int(rec["ts_ns"])
            if start_ns is not None and ts < start_ns:
                continue
            if end_ns is not None and ts > end_ns:
                continue
            samples.append(rec)

    if not samples:
        return {
            "window_ns": 0 if start_ns is None or end_ns is None else max(0, end_ns - start_ns),
            "covered_ns": 0,
            "sample_count": 0,
            "cgroup_usage_s_delta": 0.0,
            "cgroup_throttled_s_delta": 0.0,
            "observed_process_cpu_s_sum": 0.0,
            "unobserved_or_short_lived_s": 0.0,
            "identities": [],
            "by_guest_name": {},
        }

    samples.sort(key=lambda s: s["ts_ns"])
    first_ts = int(samples[0]["ts_ns"])
    last_ts = int(samples[-1]["ts_ns"])
    covered_ns = max(0, last_ts - first_ts)
    if start_ns is not None and end_ns is not None:
        window_ns = max(0, end_ns - start_ns)
    else:
        window_ns = covered_ns

    first_cpu = samples[0].get("cpu_stat", {})
    last_cpu = samples[-1].get("cpu_stat", {})
    cgroup_usage_s_delta = max(
        0.0,
        (last_cpu.get("usage_usec", 0) - first_cpu.get("usage_usec", 0)) / 1_000_000.0,
    )
    cgroup_throttled_s_delta = max(
        0.0,
        (last_cpu.get("throttled_usec", 0) - first_cpu.get("throttled_usec", 0)) / 1_000_000.0,
    )

    # Track each (pid, starttime) identity separately so PID reuse is never bridged.
    identities: dict[tuple[int, int], dict[str, Any]] = {}
    for sample in samples:
        for proc in sample.get("processes", []):
            key = (int(proc["pid"]), int(proc["starttime"]))
            entry = identities.get(key)
            if entry is None:
                identities[key] = {
                    "pid": key[0],
                    "starttime": key[1],
                    "guest_name": proc.get("guest_name", proc.get("comm", "")),
                    "nice": int(proc.get("nice", 0)),
                    "first": proc,
                    "last": proc,
                    "max_rss_kib": int(proc.get("vm_rss_kib", 0)),
                }
            else:
                entry["last"] = proc
                entry["nice"] = int(proc.get("nice", entry["nice"]))
                rss_kib = int(proc.get("vm_rss_kib", 0))
                if rss_kib > entry["max_rss_kib"]:
                    entry["max_rss_kib"] = rss_kib

    identity_summaries: list[dict[str, Any]] = []
    by_guest_name: dict[str, dict[str, Any]] = {}
    observed_cpu_sum = 0.0

    for entry in identities.values():
        first = entry["first"]
        last = entry["last"]
        cpu_delta = max(0.0, float(last["cpu_s"]) - float(first["cpu_s"]))
        user_delta = max(0.0, float(last["user_s"]) - float(first["user_s"]))
        system_delta = max(0.0, float(last["system_s"]) - float(first["system_s"]))
        minflt_delta = max(0, int(last["minflt"]) - int(first["minflt"]))
        majflt_delta = max(0, int(last["majflt"]) - int(first["majflt"]))
        vol_ctxt_delta = max(
            0, int(last["voluntary_ctxt_switches"]) - int(first["voluntary_ctxt_switches"])
        )
        nonvol_ctxt_delta = max(
            0, int(last["nonvoluntary_ctxt_switches"]) - int(first["nonvoluntary_ctxt_switches"])
        )
        max_rss_mib = entry["max_rss_kib"] / 1024.0

        observed_cpu_sum += cpu_delta
        id_summary = {
            "pid": entry["pid"],
            "starttime": entry["starttime"],
            "guest_name": entry["guest_name"],
            "nice": entry["nice"],
            "cpu_s_delta": cpu_delta,
            "user_s_delta": user_delta,
            "system_s_delta": system_delta,
            "minflt_delta": minflt_delta,
            "majflt_delta": majflt_delta,
            "voluntary_ctxt_switches_delta": vol_ctxt_delta,
            "nonvoluntary_ctxt_switches_delta": nonvol_ctxt_delta,
            "max_rss_mib": max_rss_mib,
        }
        identity_summaries.append(id_summary)

        gname = entry["guest_name"]
        agg = by_guest_name.setdefault(
            gname,
            {
                "guest_name": gname,
                "nice_values": set(),
                "identity_count": 0,
                "cpu_s_delta": 0.0,
                "user_s_delta": 0.0,
                "system_s_delta": 0.0,
                "minflt_delta": 0,
                "majflt_delta": 0,
                "voluntary_ctxt_switches_delta": 0,
                "nonvoluntary_ctxt_switches_delta": 0,
                "max_rss_mib": 0.0,
            },
        )
        agg["nice_values"].add(entry["nice"])
        agg["identity_count"] += 1
        agg["cpu_s_delta"] += cpu_delta
        agg["user_s_delta"] += user_delta
        agg["system_s_delta"] += system_delta
        agg["minflt_delta"] += minflt_delta
        agg["majflt_delta"] += majflt_delta
        agg["voluntary_ctxt_switches_delta"] += vol_ctxt_delta
        agg["nonvoluntary_ctxt_switches_delta"] += nonvol_ctxt_delta
        if max_rss_mib > agg["max_rss_mib"]:
            agg["max_rss_mib"] = max_rss_mib

    for agg in by_guest_name.values():
        agg["nice_values"] = sorted(agg["nice_values"])

    return {
        "window_ns": window_ns,
        "covered_ns": covered_ns,
        "sample_count": len(samples),
        "cgroup_usage_s_delta": cgroup_usage_s_delta,
        "cgroup_throttled_s_delta": cgroup_throttled_s_delta,
        "observed_process_cpu_s_sum": observed_cpu_sum,
        "unobserved_or_short_lived_s": cgroup_usage_s_delta - observed_cpu_sum,
        "identities": identity_summaries,
        "by_guest_name": by_guest_name,
    }


def collect_loop(
    cgroup_dir: Path,
    out_path: Path,
    interval_s: float = DEFAULT_INTERVAL_S,
    max_bytes: int = DEFAULT_MAX_BYTES,
    duration_s: float | None = None,
    proc_root: Path = Path("/proc"),
) -> int:
    """Run bounded collection loop writing JSONL until duration or max_bytes."""
    if not (MIN_INTERVAL_S <= interval_s <= MAX_INTERVAL_S):
        raise ValueError(f"interval_s must be in [{MIN_INTERVAL_S}, {MAX_INTERVAL_S}]")
    if not (1 <= max_bytes <= MAX_ALLOWED_BYTES):
        raise ValueError(f"max_bytes must be in [1, {MAX_ALLOWED_BYTES}]")
    if duration_s is not None and not (0.0 < duration_s <= MAX_DURATION_S):
        raise ValueError(f"duration_s must be in (0, {MAX_DURATION_S}]")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    start_mono = time.monotonic()
    bytes_written = 0
    samples_written = 0

    with out_path.open("w", encoding="utf-8") as fh:
        while True:
            sample = sample_cgroup(cgroup_dir, proc_root=proc_root)
            line = json.dumps(sample, separators=(",", ":")) + "\n"
            encoded_len = len(line.encode("utf-8"))
            if bytes_written + encoded_len > max_bytes:
                break
            fh.write(line)
            fh.flush()
            bytes_written += encoded_len
            samples_written += 1

            if duration_s is not None and (time.monotonic() - start_mono) >= duration_s:
                break
            time.sleep(interval_s)

    return samples_written


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Bounded cgroup process-level CPU/memory/fault/context-switch collector."
    )
    parser.add_argument("--cgroup-dir", type=Path, default=None, help="Target cgroup directory.")
    parser.add_argument("--out", type=Path, required=True, help="Output JSONL path.")
    parser.add_argument("--summary-out", type=Path, default=None, help="Optional JSON summary path.")
    parser.add_argument(
        "--interval-s",
        type=float,
        default=DEFAULT_INTERVAL_S,
        help=f"Sampling interval in seconds ({MIN_INTERVAL_S}..{MAX_INTERVAL_S}).",
    )
    parser.add_argument(
        "--max-bytes",
        type=int,
        default=DEFAULT_MAX_BYTES,
        help=f"Maximum JSONL output size in bytes (1..{MAX_ALLOWED_BYTES}).",
    )
    parser.add_argument(
        "--duration-s",
        type=float,
        default=None,
        help=f"Optional collection duration in seconds (0..{MAX_DURATION_S}).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    cgroup_dir = args.cgroup_dir if args.cgroup_dir is not None else discover_cgroup_dir()
    collect_loop(
        cgroup_dir=cgroup_dir,
        out_path=args.out,
        interval_s=args.interval_s,
        max_bytes=args.max_bytes,
        duration_s=args.duration_s,
    )
    if args.summary_out is not None:
        summary = summarize_cgroup_processes(args.out)
        args.summary_out.parent.mkdir(parents=True, exist_ok=True)
        args.summary_out.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
