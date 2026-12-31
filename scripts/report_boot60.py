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
          "readiness_s", "health_scope", "health_detail", "reason")
HEALTH_SCOPE = "limited scan: ikernel/gpu fatal markers and cgroup max/oom/oom_kill only"


def phase_row(run: Path, phase: str) -> dict:
    run = run.resolve()
    row = dict.fromkeys(FIELDS, "")
    row.update(run=str(run), phase=phase, valid="no", within_budget="no",
               healthy="unknown", health_scope=HEALTH_SCOPE, **{"pass": "no"})
    base = boot90.phase_row(run, phase)
    if base["valid"] != "yes":
        row["reason"] = base["reason"]
        return row
    try:
        directory = run / phase
        result = boot90.read_json(directory / "result.json")
        observation = boot90.read_json(directory / "observation.json")
        summary = boot90.read_json(directory / "metrics.jsonl.summary.json")
        b = observation["b"]
        upper = boot90._stamp(b.get("readiness_upper_bound_ns"), "B readiness_upper_bound_ns")
        t0 = boot90._stamp(result.get("start_ns"), "result start_ns")
        if result.get("phase", phase) != phase or observation.get("phase", phase) != phase:
            raise ValueError("phase mismatch")
        for artifact in (result, observation, summary):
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

        soak = [boot90._stamp(result.get(k), k) for k in
                ("soak_started_ns", "soak_ends_at_ns", "soak_ended_ns")]
        if soak[0] < upper or soak[1] - soak[0] < 30_000_000_000 or soak[2] < soak[1]:
            raise ValueError("post-B soak shorter than 30 s or incomplete")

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


def report(runs: list[Path], output=sys.stdout) -> bool:
    writer = csv.DictWriter(output, fieldnames=FIELDS, lineterminator="\n")
    writer.writeheader()
    seen = set()
    ok = True
    for run in runs:
        resolved = run.resolve()
        if resolved in seen:
            for phase in boot90.PHASES:
                row = dict.fromkeys(FIELDS, "")
                row.update(run=str(resolved), phase=phase, valid="no", within_budget="no",
                           healthy="unknown", health_scope=HEALTH_SCOPE,
                           **{"pass": "no"}, reason="duplicate run ID/path")
                writer.writerow(row)
            ok = False
            continue
        seen.add(resolved)
        for phase in boot90.PHASES:
            row = phase_row(resolved, phase)
            writer.writerow(row)
            ok &= row["pass"] == "yes"
    return ok


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runs", nargs="+", type=Path)
    args = parser.parse_args(argv)
    return 0 if report(args.runs) else 1


if __name__ == "__main__":
    raise SystemExit(main())
