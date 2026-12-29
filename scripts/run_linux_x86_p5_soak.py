# SPDX-License-Identifier: GPL-3.0-or-later
"""CLI runner for the P5 30-minute soak test."""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from dataclasses import asdict
from pathlib import Path
from typing import Callable

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tools.linux_x86.application.use_cases.evaluate_p5_soak import (  # noqa: E402
    SoakConfig,
    SoakSample,
    evaluate_soak,
)


def _fetch_panel_connected(panel_url: str, timeout_s: float = 2.0) -> bool:
    """Query the panel /status endpoint and return whether it is connected."""
    url = f"{panel_url.rstrip('/')}/status"
    try:
        with urllib.request.urlopen(url, timeout=timeout_s) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        return bool(payload.get("connected", False))
    except (urllib.error.URLError, TimeoutError, ValueError):
        return False


def _default_sample_collector(
    elapsed_s: float,
    panel_url: str,
    state_dir: Path,
) -> SoakSample:
    """Collect a single soak sample from /proc resources and panel /status."""
    from scripts.benchmark_linux_x86_ipad import collect_process_resources

    resources = collect_process_resources(state_dir)
    return SoakSample(
        elapsed_s=elapsed_s,
        total_pss_mib=float(resources.get("total_pss_mib", 0.0)),
        total_threads=int(resources.get("total_threads", 0)),
        total_fds=int(resources.get("total_fds", 0)),
        panel_connected=_fetch_panel_connected(panel_url),
    )


def run_soak(
    duration_s: float,
    interval_s: float,
    panel_url: str,
    out_dir: Path,
    state_dir: Path | None = None,
    sample_collector: Callable[[float, str, Path], SoakSample] = _default_sample_collector,
    clock: Callable[[], float] = time.monotonic,
    sleeper: Callable[[float], None] = time.sleep,
) -> int:
    """Run the soak sampling loop, write artifacts, and return exit code."""
    out_dir.mkdir(parents=True, exist_ok=True)
    effective_state_dir = state_dir or out_dir
    start = clock()
    samples: list[SoakSample] = []

    while True:
        elapsed_s = clock() - start
        samples.append(sample_collector(elapsed_s, panel_url, effective_state_dir))
        if elapsed_s >= duration_s:
            break
        remaining = duration_s - elapsed_s
        sleeper(min(interval_s, max(0.0, remaining)))

    samples_path = out_dir / "soak_samples.jsonl"
    with samples_path.open("w", encoding="utf-8") as handle:
        for sample in samples:
            handle.write(json.dumps(asdict(sample)) + "\n")

    report = evaluate_soak(samples, SoakConfig(min_duration_s=duration_s))
    report_path = out_dir / "soak_report.json"
    report_path.write_text(json.dumps(asdict(report), indent=2) + "\n", encoding="utf-8")
    return 0 if report.passed else 1


def main(argv: list[str] | None = None) -> int:
    """Parse CLI arguments and execute the P5 soak runner."""
    parser = argparse.ArgumentParser(description="Run P5 soak test.")
    parser.add_argument("--duration-s", type=float, default=1800.0)
    parser.add_argument("--interval-s", type=float, default=10.0)
    parser.add_argument("--panel-url", default="http://127.0.0.1:8080")
    parser.add_argument("--out-dir", type=Path, default=Path("build/p5_soak"))
    parser.add_argument("--state-dir", type=Path, default=None)
    args = parser.parse_args(argv)
    return run_soak(
        duration_s=args.duration_s,
        interval_s=args.interval_s,
        panel_url=args.panel_url,
        out_dir=args.out_dir,
        state_dir=args.state_dir,
    )


if __name__ == "__main__":
    raise SystemExit(main())
