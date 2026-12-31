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


def _number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _process_identity(info: dict) -> tuple[int, object] | None:
    """Return a stable process identity tuple (pid, starttime_or_expected_id) if present."""
    pid = info.get("pid")
    if not integer(pid):
        return None
    if "starttime" in info and integer(info.get("starttime")):
        return (pid, info["starttime"])
    expected_id = info.get("expected_identity")
    if isinstance(expected_id, str) and expected_id:
        return (pid, expected_id)
    return (pid, None)


def _load_metrics_jsonl(path: Path) -> list[dict]:
    """Load JSONL samples from metrics.jsonl using sample_start/end_monotonic_ns."""
    try:
        with path.open(encoding="utf-8") as source:
            return [
                record
                for line in source
                if line.strip() and isinstance((record := json.loads(line)), dict)
            ]
    except (OSError, UnicodeError, ValueError):
        return []


def _extract_host_services_cpu(
    metrics_path: Path,
    start_ns: int,
    end_ns: int,
    *,
    tracked_names: set[str] | None = None,
) -> dict | None:
    """Compute host-service cpu_seconds deltas from metrics.jsonl strictly inside [start_ns, end_ns]."""
    if not metrics_path.is_file():
        return None
    samples = _load_metrics_jsonl(metrics_path)
    in_window = [
        s for s in samples
        if integer(s.get("sample_start_monotonic_ns"))
        and integer(s.get("sample_end_monotonic_ns"))
        and s["sample_start_monotonic_ns"] >= start_ns
        and s["sample_end_monotonic_ns"] <= end_ns
    ]
    in_window.sort(key=lambda s: (s["sample_start_monotonic_ns"], s["sample_end_monotonic_ns"]))
    window_ns = end_ns - start_ns
    if len(in_window) < 2:
        first_start = in_window[0]["sample_start_monotonic_ns"] if in_window else None
        last_end = in_window[-1]["sample_end_monotonic_ns"] if in_window else None
        return {
            "status": "unknown",
            "reason": "fewer than 2 metrics.jsonl samples strictly inside window",
            "sample_count": len(in_window),
            "coverage": {
                "window_ns": window_ns,
                "covered_ns": (last_end - first_start) if (first_start is not None and last_end is not None) else 0,
                "uncovered_head_ns": (first_start - start_ns) if first_start is not None else window_ns,
                "uncovered_tail_ns": (end_ns - last_end) if last_end is not None else 0,
            },
            "services": {},
            "host_services_cpu_sum": None,
        }

    first_start = in_window[0]["sample_start_monotonic_ns"]
    last_end = in_window[-1]["sample_end_monotonic_ns"]
    excluded_names = set(tracked_names or ())
    services: dict[str, dict] = {}
    for prev_s, curr_s in zip(in_window, in_window[1:]):
        prev_procs = prev_s.get("processes") if isinstance(prev_s.get("processes"), dict) else {}
        curr_procs = curr_s.get("processes") if isinstance(curr_s.get("processes"), dict) else {}
        for name in sorted(set(prev_procs) | set(curr_procs)):
            prev_info = prev_procs.get(name) if isinstance(prev_procs.get(name), dict) else {}
            curr_info = curr_procs.get(name) if isinstance(curr_procs.get(name), dict) else {}
            entry = services.setdefault(
                name,
                {
                    "cpu_seconds_delta": 0.0,
                    "interval_count": 0,
                    "identity_changes": 0,
                    "negative_deltas": 0,
                    "unknown_intervals": 0,
                    "excluded_from_sum": name in excluded_names,
                },
            )
            prev_id = _process_identity(prev_info)
            curr_id = _process_identity(curr_info)
            prev_cpu = prev_info.get("cpu_seconds")
            curr_cpu = curr_info.get("cpu_seconds")
            if prev_id is None or curr_id is None or not _number(prev_cpu) or not _number(curr_cpu):
                entry["unknown_intervals"] += 1
                continue
            if prev_id != curr_id:
                entry["identity_changes"] += 1
                continue
            delta = float(curr_cpu) - float(prev_cpu)
            if delta < 0:
                entry["negative_deltas"] += 1
                continue
            entry["cpu_seconds_delta"] += delta
            entry["interval_count"] += 1

    host_services_cpu_sum = 0.0
    gpu_host_cpu_s = None
    for name, entry in services.items():
        entry["cpu_seconds_delta"] = round(entry["cpu_seconds_delta"], 6)
        if name == "gpu-host":
            gpu_host_cpu_s = entry["cpu_seconds_delta"]
        if not entry["excluded_from_sum"] and entry["interval_count"] > 0:
            host_services_cpu_sum += entry["cpu_seconds_delta"]

    return {
        "status": "observed",
        "sample_count": len(in_window),
        "first_sample_start_ns": first_start,
        "last_sample_end_ns": last_end,
        "boundaries_differ_from_window": (first_start != start_ns or last_end != end_ns),
        "coverage": {
            "window_ns": window_ns,
            "covered_ns": last_end - first_start,
            "uncovered_head_ns": first_start - start_ns,
            "uncovered_tail_ns": end_ns - last_end,
        },
        "services": services,
        "gpu_host_cpu_seconds_delta": gpu_host_cpu_s,
        "host_services_cpu_sum": round(host_services_cpu_sum, 6),
        "excluded_tracked_services": sorted(name for name in services if name in excluded_names),
    }


def compute_cpu_attribution(
    samples: list[dict],
    start_ns: int,
    end_ns: int,
    *,
    metrics_path: Path | None = None,
) -> dict | None:
    """Compute cgroup CPU delta and per-process/thread runtime attribution in [start_ns, end_ns]."""
    in_window = [
        s for s in samples
        if integer(s.get("monotonic_ns")) and start_ns <= s["monotonic_ns"] <= end_ns
    ]
    if not in_window:
        return None
    first_ns = in_window[0]["monotonic_ns"]
    last_ns = in_window[-1]["monotonic_ns"]
    cgroup = extract_cgroup_window(in_window, first_ns, last_ns)
    usage_usec = nested(cgroup, "cpu_stat", "usage_usec")
    cgroup_usage_s = (usage_usec / 1e6) if integer(usage_usec) else None

    proc_acc: dict[str, dict] = {}
    for prev_s, curr_s in zip(in_window, in_window[1:]):
        prev_procs = prev_s.get("processes") if isinstance(prev_s.get("processes"), dict) else {}
        curr_procs = curr_s.get("processes") if isinstance(curr_s.get("processes"), dict) else {}
        for name in set(prev_procs) | set(curr_procs):
            prev_p = prev_procs.get(name) if isinstance(prev_procs.get(name), dict) else {}
            curr_p = curr_procs.get(name) if isinstance(curr_procs.get(name), dict) else {}
            acc = proc_acc.setdefault(
                name,
                {
                    "main_thread_runtime_ns": 0,
                    "worker_threads_runtime_ns": 0,
                    "interval_count": 0,
                    "identities": set(),
                    "exited_mid_window": False,
                    "restarted_mid_window": False,
                    "thread_exited_or_restarted": False,
                },
            )
            prev_obs = prev_p.get("status") == "observed" and integer(prev_p.get("pid")) and integer(prev_p.get("starttime"))
            curr_obs = curr_p.get("status") == "observed" and integer(curr_p.get("pid")) and integer(curr_p.get("starttime"))
            if curr_obs:
                acc["identities"].add((curr_p["pid"], curr_p["starttime"]))
            if prev_obs and not curr_obs:
                acc["exited_mid_window"] = True
            if prev_obs and curr_obs and (prev_p["pid"], prev_p["starttime"]) != (curr_p["pid"], curr_p["starttime"]):
                acc["restarted_mid_window"] = True
                continue
            if not (prev_obs and curr_obs):
                continue

            prev_threads = {
                (t.get("tid"), t.get("thread_starttime")): t
                for t in (prev_p.get("threads") or [])
                if isinstance(t, dict) and integer(t.get("tid")) and integer(t.get("thread_starttime"))
            }
            curr_threads = {
                (t.get("tid"), t.get("thread_starttime")): t
                for t in (curr_p.get("threads") or [])
                if isinstance(t, dict) and integer(t.get("tid")) and integer(t.get("thread_starttime"))
            }
            if set(prev_threads) - set(curr_threads):
                acc["thread_exited_or_restarted"] = True

            pid = curr_p["pid"]
            matched_any = False
            for key, curr_t in curr_threads.items():
                if key not in prev_threads:
                    continue
                runtime = curr_t.get("sched_runtime_ns_delta")
                if curr_t.get("baseline") is False and integer(runtime):
                    matched_any = True
                    if key[0] == pid:
                        acc["main_thread_runtime_ns"] += runtime
                    else:
                        acc["worker_threads_runtime_ns"] += runtime
            if matched_any:
                acc["interval_count"] += 1

    tracked_processes: dict[str, dict] = {}
    tracked_sum_s = 0.0
    for name, acc in sorted(proc_acc.items()):
        total_ns = acc["main_thread_runtime_ns"] + acc["worker_threads_runtime_ns"]
        total_s = total_ns / 1e9
        tracked_sum_s += total_s
        tracked_processes[name] = {
            "main_thread_runtime_ns": acc["main_thread_runtime_ns"],
            "worker_threads_runtime_ns": acc["worker_threads_runtime_ns"],
            "total_runtime_ns": total_ns,
            "main_thread_cpu_s": round(acc["main_thread_runtime_ns"] / 1e9, 6),
            "worker_threads_cpu_s": round(acc["worker_threads_runtime_ns"] / 1e9, 6),
            "cpu_s": round(total_s, 6),
            "interval_count": acc["interval_count"],
            "pid_starttime_count": len(acc["identities"]),
            "exited_mid_window": acc["exited_mid_window"],
            "restarted_mid_window": acc["restarted_mid_window"],
            "thread_exited_or_restarted": acc["thread_exited_or_restarted"],
        }

    unattributed_s = (
        round(cgroup_usage_s - tracked_sum_s, 6)
        if cgroup_usage_s is not None
        else None
    )
    return {
        "window_ns": end_ns - start_ns,
        "covered_ns": last_ns - first_ns,
        "uncovered_head_ns": first_ns - start_ns,
        "uncovered_tail_ns": end_ns - last_ns,
        "first_monotonic_ns": first_ns,
        "last_monotonic_ns": last_ns,
        "sample_count": len(in_window),
        "cgroup_cpu_stat": cgroup["cpu_stat"] if cgroup else None,
        "cgroup_usage_s": round(cgroup_usage_s, 6) if cgroup_usage_s is not None else None,
        "tracked_processes": tracked_processes,
        "tracked_process_cpu_s_sum": round(tracked_sum_s, 6),
        "unattributed_cgroup_cpu_s": unattributed_s,
        "unattributed_note": (
            "unattributed guest/host processes + exited processes; "
            "not assumed to be all background daemons or directly blocking SpringBoard"
        ),
        "host_services_cpu": _extract_host_services_cpu(
            metrics_path,
            start_ns,
            end_ns,
            tracked_names=set(tracked_processes.keys()),
        )
        if metrics_path is not None
        else None,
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

    metrics_path = phase_dir / "metrics.jsonl"
    return {
        "status": "observed",
        "t0_to_f_ns": frame_1 - t0,
        "f_to_a_ns": home_a - frame_1,
        "a_to_b_ns": (home_b - home_a) if integer(home_b) and home_b >= home_a else None,
        "whole_window": whole,
        "windows_5s": win_rows,
        "cgroup_t0_to_f": extract_cgroup_window(samples, t0, frame_1),
        "cgroup_f_to_a": extract_cgroup_window(samples, frame_1, home_a),
        "cpu_attribution_t0_to_f": compute_cpu_attribution(
            samples, t0, frame_1, metrics_path=metrics_path
        ),
        "cpu_attribution_f_to_a": compute_cpu_attribution(
            samples, frame_1, home_a, metrics_path=metrics_path
        ),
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
