# SPDX-License-Identifier: GPL-3.0-or-later
"""Evaluate cold and warm boot60 runs from their recorded artifacts."""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
import sys

import report_boot90 as boot90

LIMIT_NS = 60_000_000_000
FIELDS = ("run", "phase", "valid", "within_budget", "healthy", "pass",
          "readiness_s", "health_scope", "health_detail", "reason",
          "home_a_s", "home_a_within_budget", "a_to_b_s", "a_to_b_within_3s",
          "home_b_s", "home_b_within_budget", "observer_u_s",
          "full_interactive_within_budget", "services_alive",
          "a_to_input_dispatch_s", "last_dispatch_to_b_s", "a_observer_delay_s",
          "b_observer_delay_upper_s", "input_to_first_changed_frame_s")
HEALTH_SCOPE = "limited scan: ikernel/gpu fatal markers and cgroup max/oom/oom_kill only"


def service_status(result: dict) -> str:
    """Bridge process liveness is separate from actual audio/network functionality."""
    evidence = result.get("host_service_evidence")
    if result.get("host_services_enabled") is False:
        return "no"
    if result.get("host_services_enabled") is not True or not isinstance(evidence, dict):
        return "unknown"
    return "yes" if all(isinstance(evidence.get(role), dict) and all(
        evidence[role].get(k) is True for k in ("requested", "in_snapshot", "alive_before_stop"))
        for role in ("host-network", "host-audio")) else "no"


def health_status(directory: Path, summary: dict) -> dict:
    # Health is unknown unless both required logs and numeric memory counters exist.
    log_paths = [directory / name for name in ("ikernel.log", "gpu-host.log")]
    health = "unknown"
    detail = "health artifacts unavailable"
    cgroup = summary.get("whole_run_cgroup_window")
    events = cgroup.get("memory_events_delta") if isinstance(cgroup, dict) else None
    keys = ("max", "oom", "oom_kill")
    if (all(path.is_file() for path in log_paths) and isinstance(events, dict) and
            all(isinstance(events.get(k), int) and not isinstance(events.get(k), bool) and events[k] >= 0
                for k in keys)):
        text = "\n".join(path.read_text(errors="replace").lower() for path in log_paths)
        fatal = any(mark in text for mark in ("fatal", "panic", "segfault", "device-lost"))
        pressure = any(events[k] > 0 for k in keys)
        watchdog = "watchdog" in text
        if fatal or pressure:
            health = "no"
            detail = "scanned fatal marker or selected cgroup memory event"
            if watchdog:
                detail += "; watchdog also observed"
        elif watchdog:
            detail = "watchdog observed; baseline comparison unavailable"
        else:
            health = "yes"
            detail = "scanned fatal markers absent; selected cgroup counters zero"
    return dict(healthy=health, health_scope=HEALTH_SCOPE, health_detail=detail)


def primary_timing(run: Path, phase: str) -> dict:
    """Report verified A timing even if the later B or soak evidence is absent."""
    try:
        directory = run / phase
        result, obs, summary = (boot90.read_json(directory / name) for name in
            ("result.json", "observation.json", "metrics.jsonl.summary.json"))
        for artifact in (result, obs, summary):
            if artifact.get("run_id", run.name) != run.name or artifact.get("phase", phase) != phase:
                return {}
        start = boot90._stamp(result.get("start_ns"), "start")
        end = boot90._stamp(result.get("end_ns"), "end")
        summary_window = summary.get("window_monotonic_ns")
        if (start < 0 or end < start or boot90._stamp(obs.get("start_ns"), "observation start") != start or
                not isinstance(summary_window, dict) or
                boot90._stamp(summary_window.get("start"), "collector start") != start):
            return {}
        a = obs["a"]["confirmed"]
        first, stamp = boot90.validate_snapshot_pair(obs["a"]["first"], a, "A")
        frames = summary.get("frames")
        frame_raw = frames.get("first_fresh_frame_monotonic_ns") if isinstance(frames, dict) else None
        frame = boot90._stamp(frame_raw, "frame")
        if not start <= frame <= first <= stamp <= end:
            return {}
        return dict(home_a_s=(stamp-start)/1e9,
                    home_a_within_budget="yes" if stamp-start <= LIMIT_NS else "no",
                    services_alive=service_status(result))
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return {}


def phase_row(run: Path, phase: str) -> dict:
    run = run.resolve()
    row = dict.fromkeys(FIELDS, "")
    row.update(run=str(run), phase=phase, valid="no", within_budget="no",
               healthy="unknown", health_scope=HEALTH_SCOPE, home_a_within_budget="unknown",
               a_to_b_within_3s="unknown", home_b_within_budget="unknown",
               full_interactive_within_budget="unknown", services_alive="unknown", **{"pass": "no"})
    row.update(primary_timing(run, phase))
    try:
        summary = boot90.read_json(run / phase / "metrics.jsonl.summary.json")
        result = boot90.read_json(run / phase / "result.json")
        window = summary.get("window_monotonic_ns")
        if (all(x.get("run_id", run.name) == run.name and x.get("phase", phase) == phase
                for x in (result, summary)) and isinstance(window, dict) and
                type(window.get("start")) is int and type(result.get("start_ns")) is int and
                window["start"] == result["start_ns"]):
            row.update(health_status(run / phase, summary))
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        pass
    base = boot90.phase_row(run, phase)
    if base["valid"] != "yes":
        row["reason"] = base["reason"]
        return row
    try:
        directory = run / phase
        result = boot90.read_json(directory / "result.json")
        observation = boot90.read_json(directory / "observation.json")
        summary = boot90.read_json(directory / "metrics.jsonl.summary.json")
        row["services_alive"] = service_status(result)
        b = observation["b"]
        upper = boot90._stamp(b.get("readiness_upper_bound_ns"), "B readiness_upper_bound_ns")
        t0 = boot90._stamp(result.get("start_ns"), "result start_ns")
        if (t0 < 0 or boot90._stamp(observation.get("start_ns"), "observation start_ns") != t0 or
                boot90._stamp(summary.get("window_monotonic_ns", {}).get("start"), "collector start") != t0):
            raise ValueError("t0 mismatch or invalid across artifacts")
        if any(type(result.get(k)) is not int or result[k] != 0
               for k in ("start_exit", "stop_exit", "collector_exit")):
            raise ValueError("nonzero or invalid exit status")
        if result.get("phase", phase) != phase or observation.get("phase", phase) != phase:
            raise ValueError("phase mismatch")
        for artifact in (result, observation, summary):
            if artifact.get("phase", phase) != phase:
                raise ValueError("phase mismatch")
            if artifact.get("run_id", run.name) != run.name:
                raise ValueError("run ID mismatch")
        if result.get("home_response_ns") != upper:
            raise ValueError("home_response_ns does not match B readiness bound")
        a = observation["a"]["confirmed"]
        dispatches = observation.get("swipe_attempts")
        if not isinstance(dispatches, list) or not dispatches:
            raise ValueError("swipe attempt evidence missing")
        if any(not isinstance(x, dict) or x.get("success") is not True for x in dispatches):
            raise ValueError("swipe delivery failed or attempt is malformed")
        frame = summary.get("frames", {}).get("first_fresh_frame_monotonic_ns")
        frame = boot90._stamp(frame, "collector first frame timestamp")
        a_ns = boot90._stamp(a.get("published_ns"), "A confirmed timestamp")
        b_ns = boot90._stamp(b["confirmed"].get("published_ns"), "B confirmed timestamp")
        end = boot90._stamp(result.get("end_ns"), "result end_ns")
        previous_completed = None
        for index, attempt in enumerate(dispatches, 1):
            dispatch = boot90._stamp(attempt.get("dispatch_ns"), f"swipe {index} dispatch_ns")
            completed = boot90._stamp(attempt.get("completed_ns"), f"swipe {index} completed_ns")
            if dispatch < a_ns or completed < dispatch or completed > b_ns:
                raise ValueError(f"swipe {index} timing is out of order or after B")
            if previous_completed is not None and dispatch < previous_completed:
                raise ValueError("swipe attempts are not chronological")
            previous_completed = completed
        dispatch = boot90._stamp(dispatches[-1].get("dispatch_ns"), "swipe dispatch_ns")
        if not (t0 <= frame <= a_ns <= dispatch < b_ns <= upper <= end):
            raise ValueError("frame/A/dispatch/B/readiness timestamps are out of order")

        first_dispatch = boot90._stamp(dispatches[0].get("dispatch_ns"), "first swipe dispatch_ns")
        observed_a = observation["a"].get("confirmation_observed_ns")
        if observed_a is not None:
            observed_a = boot90._stamp(observed_a, "A observer confirmation")
            if not a_ns <= observed_a <= first_dispatch:
                raise ValueError("A observer confirmation out of order")
            row["a_observer_delay_s"] = (observed_a-a_ns)/1e9
        row.update(a_to_input_dispatch_s=(first_dispatch-a_ns)/1e9,
                   last_dispatch_to_b_s=(b_ns-dispatch)/1e9,
                   b_observer_delay_upper_s=(upper-b_ns)/1e9)
        # The observer has no first-changed-frame evidence; leave that metric unknown.
        row.update(home_a_s=(a_ns - t0) / 1e9,
                   home_a_within_budget="yes" if a_ns - t0 <= LIMIT_NS else "no",
                   a_to_b_s=(b_ns - a_ns) / 1e9,
                   a_to_b_within_3s="yes" if b_ns - a_ns <= 3_000_000_000 else "no",
                   home_b_s=(b_ns - t0) / 1e9,
                   home_b_within_budget="yes" if b_ns - t0 <= LIMIT_NS else "no",
                   observer_u_s=(upper - t0) / 1e9,
                   full_interactive_within_budget="yes" if upper - t0 <= LIMIT_NS else "no")

        soak = [boot90._stamp(result.get(k), k) for k in
                ("soak_started_ns", "soak_ends_at_ns", "soak_ended_ns")]
        if soak[0] < upper or soak[1] - soak[0] < 30_000_000_000 or soak[2] < soak[1]:
            raise ValueError("post-B soak shorter than 30 s or incomplete")

        health_report = health_status(directory, summary)
        health = health_report["healthy"]
        detail = health_report["health_detail"]
        row.update(valid="yes", within_budget="yes" if upper - t0 <= LIMIT_NS else "no",
                   healthy=health, readiness_s=(upper - t0) / 1e9,
                   health_scope=HEALTH_SCOPE, health_detail=detail)
        if row["within_budget"] != "yes":
            row["reason"] = "B readiness upper bound exceeds 60 s"
        elif health != "yes":
            row["reason"] = "health is " + health
        else:
            row["pass"] = "yes"
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as error:
        row["reason"] = str(error)
    return row


def report(runs: list[Path], output=sys.stdout, *, mode: str = "full") -> bool:
    writer = csv.DictWriter(output, fieldnames=FIELDS, lineterminator="\n")
    writer.writeheader()
    seen = set()
    seen_ids = set()
    ok = True
    for run in runs:
        resolved = run.resolve()
        if resolved in seen or resolved.name in seen_ids:
            for phase in boot90.PHASES:
                row = dict.fromkeys(FIELDS, "")
                row.update(run=str(resolved), phase=phase, valid="no", within_budget="no",
                           healthy="unknown", health_scope=HEALTH_SCOPE,
                           **{"pass": "no"}, reason="duplicate run ID/path")
                writer.writerow(row)
            ok = False
            continue
        seen.add(resolved)
        seen_ids.add(resolved.name)
        for phase in boot90.PHASES:
            row = phase_row(resolved, phase)
            writer.writerow(row)
            if mode == "home-a":
                ok &= (row["home_a_within_budget"] == "yes" and
                       row["healthy"] == "yes" and
                       row["services_alive"] == "yes")
            else:
                ok &= row["pass"] == "yes"
    return ok


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runs", nargs="+", type=Path)
    parser.add_argument("--mode", choices=("full", "home-a"), default="full",
                        help="acceptance mode: legacy full-session U<=60s or primary Home A<=60s")
    args = parser.parse_args(argv)
    return 0 if report(args.runs, mode=args.mode) else 1


if __name__ == "__main__":
    raise SystemExit(main())
