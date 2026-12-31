# SPDX-License-Identifier: GPL-3.0-or-later
"""Summarize whole-session boot health evidence from cold and warm artifacts.

Counts are matching log lines, not independent incidents. Missing artifacts are null.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys

WATCHDOG = re.compile(r'\bwatchdog\b', re.IGNORECASE)
CRASH = re.compile(r'\bcrash(?:ed|es|ing)?\b', re.IGNORECASE)
ERROR_INTERVALS = ("prestart", "active", "stopping", "poststop", "overlap_unknown")


def integer(value):
    return isinstance(value, int) and not isinstance(value, bool)


def classify_sample(start, end, host_start, host_stop, host_stop_complete):
    """Classify a collector sample only when its full interval fits one phase."""
    if not all(integer(value) for value in (start, end, host_start, host_stop, host_stop_complete)):
        return "overlap_unknown"
    if not (start <= end and host_start <= host_stop <= host_stop_complete):
        return "overlap_unknown"
    if end <= host_start:
        return "prestart"
    if start >= host_stop_complete:
        return "poststop"
    if start >= host_stop:
        return "stopping" if end <= host_stop_complete else "overlap_unknown"
    if start >= host_start and end <= host_stop:
        return "active"
    return "overlap_unknown"


def collector_error_attribution(directory: Path, result: dict) -> dict:
    """Attribute error-bearing samples; summary request errors remain whole-window totals."""
    summary = None
    try:
        value = json.loads((directory / "metrics.jsonl.summary.json").read_text(encoding="utf-8"))
        summary = value.get("panel_request_errors") if isinstance(value, dict) else None
        if not integer(summary) or summary < 0:
            summary = None
    except (OSError, UnicodeError, ValueError, AttributeError):
        pass
    marks = tuple(result.get(key) for key in
                  ("host_start_ns", "host_stop_ns", "host_stop_complete_ns"))
    if not all(integer(mark) for mark in marks) or not marks[0] <= marks[1] <= marks[2]:
        return {"summary_panel_request_errors": summary, "error_sample_count": None,
                "by_interval": dict.fromkeys(ERROR_INTERVALS),
                "reason": "missing or invalid host start/stop timestamps; legacy interval attribution unknown"}

    counts = dict.fromkeys(ERROR_INTERVALS, 0)
    sample_errors = 0
    malformed = False
    try:
        with (directory / "metrics.jsonl").open(encoding="utf-8") as source:
            for line in source:
                if not line.strip():
                    continue
                try:
                    sample = json.loads(line)
                except (ValueError, TypeError):
                    malformed = True
                    continue
                if not isinstance(sample, dict):
                    malformed = True
                    continue
                panel = sample.get("panel")
                is_error = isinstance(panel, dict) and bool(panel.get("unknown"))
                if not is_error:
                    continue
                sample_errors += 1
                interval = classify_sample(sample.get("sample_start_monotonic_ns"),
                                           sample.get("sample_end_monotonic_ns"), *marks)
                counts[interval] += 1
    except (OSError, UnicodeError):
        return {"summary_panel_request_errors": summary, "error_sample_count": None,
                "by_interval": dict.fromkeys(ERROR_INTERVALS),
                "reason": "collector samples unavailable; interval attribution unknown"}
    if malformed:
        return {"summary_panel_request_errors": summary, "error_sample_count": None,
                "by_interval": dict.fromkeys(ERROR_INTERVALS),
                "reason": "malformed collector sample; interval attribution unknown"}
    return {"summary_panel_request_errors": summary, "error_sample_count": sample_errors,
            "by_interval": counts,
            "reason": "sample counts are error-bearing collector intervals, not request-event counts"}


def scan_ikernel(path: Path) -> dict:
    counts = {"shed_line_count": 0, "asd_abort_line_count": 0,
              "watchdog_regex_line_count": 0, "crash_regex_line_count": 0}
    try:
        with path.open(encoding="utf-8", errors="replace") as source:
            for line in source:
                counts["shed_line_count"] += ' shed at memory level ' in line
                counts["asd_abort_line_count"] += ('abort_with_payload' in line and '/usr/libexec/asd)' in line)
                counts["watchdog_regex_line_count"] += bool(WATCHDOG.search(line))
                counts["crash_regex_line_count"] += bool(CRASH.search(line))
    except OSError:
        return dict.fromkeys(counts)
    return counts


def gpu_shutdown(path: Path) -> bool | None:
    try:
        with path.open(encoding="utf-8", errors="replace") as source:
            return any('quiesced (not clean)' in line for line in source)
    except OSError:
        return None


def memory_events(path: Path):
    try:
        summary = json.loads(path.read_text(encoding="utf-8"))
        window = summary.get("whole_run_cgroup_window")
        return window.get("memory_events_delta") if isinstance(window, dict) else None
    except (OSError, UnicodeError, ValueError, AttributeError):
        return None


def analyze(run: Path) -> dict:
    run = run.resolve()
    phases = {}
    for phase in ("cold", "warm"):
        directory = run / phase
        try:
            result = json.loads((directory / "result.json").read_text(encoding="utf-8"))
            if not isinstance(result, dict):
                result = {}
        except (OSError, UnicodeError, ValueError):
            result = {}
        phases[phase] = {
            **scan_ikernel(directory / "ikernel.log"),
            "gpu_quiesced_not_clean": gpu_shutdown(directory / "gpu-host.log"),
            "memory_events_delta": memory_events(directory / "metrics.jsonl.summary.json"),
            "collector_error_attribution": collector_error_attribution(directory, result),
        }
    return {"run_id": str(run), "phases": phases}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runs", nargs="+", type=Path, help="run directories containing cold and warm")
    args = parser.parse_args(argv)
    paths = [path.resolve() for path in args.runs]
    if len(set(paths)) != len(paths):
        parser.error("duplicate run path")
    json.dump({"schema": "boot60_health.v1", "scope": "whole session including soak; regex counts are matching lines, not incidents", "runs": [analyze(path) for path in paths]}, sys.stdout, indent=2)
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
