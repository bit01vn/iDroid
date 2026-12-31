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
        phases[phase] = {
            **scan_ikernel(directory / "ikernel.log"),
            "gpu_quiesced_not_clean": gpu_shutdown(directory / "gpu-host.log"),
            "memory_events_delta": memory_events(directory / "metrics.jsonl.summary.json"),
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
