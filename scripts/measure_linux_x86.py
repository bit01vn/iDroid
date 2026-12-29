#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Read-only performance measurement CLI for iDroid Linux x86_64 sessions."""

from __future__ import annotations

import argparse
from dataclasses import asdict
import json
from pathlib import Path
import sys
import time
import urllib.error
import urllib.request

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from tools.linux_x86.application.use_cases.summarize_performance_run import (
    SummarizePerformanceRun,
)
from tools.linux_x86.domain.ports.performance_sample_source import (
    PerformanceSampleSource,
)
from tools.linux_x86.domain.value_objects.performance_sample import PerformanceSample
from tools.linux_x86.infrastructure.adapters.linux_process_sample_source import (
    LinuxProcessSampleSource,
)


class WebPanelMetricsSampleSource(PerformanceSampleSource):
    """Reads bounded frame metrics from the running web-panel HTTP /api/metrics endpoint."""

    def __init__(self, panel_url: str, timeout_seconds: float = 1.5,
                 start_ns: int = 0, end_ns: int | None = None) -> None:
        self._metrics_url = panel_url.rstrip("/") + "/api/metrics"
        self._timeout_seconds = timeout_seconds
        self._start_ns = start_ns
        self._end_ns = end_ns

    def collect_samples(self, run: str, scenario: str) -> tuple[PerformanceSample, ...]:
        now_ns = time.monotonic_ns()
        # Failed polls have no observation timestamp. Use the nearest window
        # edge as a reporting sentinel; missing_reason keeps it non-measurement.
        if self._end_ns is not None:
            now_ns = min(now_ns, self._end_ns)
        now_ns = max(now_ns, self._start_ns)
        try:
            with urllib.request.urlopen(
                self._metrics_url, timeout=self._timeout_seconds
            ) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except (OSError, urllib.error.URLError, ValueError):
            return (
                PerformanceSample(
                    run=run,
                    scenario=scenario,
                    source="web_panel",
                    monotonic_ns=now_ns,
                    metric="panel_encode_ms",
                    value=None,
                    unit="ms",
                    missing_reason="web_panel_metrics_unavailable",
                ),
            )

        samples: list[PerformanceSample] = []
        recent = payload.get("recent_frames") or ()
        for item in recent:
            stamp = int(item.get("monotonic_ns", now_ns))
            if stamp < self._start_ns or (self._end_ns is not None and stamp > self._end_ns):
                continue
            if "recv_ms" in item:
                samples.append(
                    PerformanceSample(
                        run=run,
                        scenario=scenario,
                        source="web_panel",
                        monotonic_ns=stamp,
                        metric="panel_recv_ms",
                        value=float(item["recv_ms"]),
                        unit="ms",
                    )
                )
            if "encode_ms" in item:
                samples.append(
                    PerformanceSample(
                        run=run,
                        scenario=scenario,
                        source="web_panel",
                        monotonic_ns=stamp,
                        metric="panel_encode_ms",
                        value=float(item["encode_ms"]),
                        unit="ms",
                    )
                )
            if ("frame_interval_ms" in item and
                    stamp - int(float(item["frame_interval_ms"]) * 1_000_000) >= self._start_ns):
                samples.append(
                    PerformanceSample(
                        run=run,
                        scenario=scenario,
                        source="web_panel",
                        monotonic_ns=stamp,
                        metric="frame_interval_ms",
                        value=float(item["frame_interval_ms"]),
                        unit="ms",
                    )
                )
        return tuple(samples)


class CompositePerformanceSampleSource(PerformanceSampleSource):
    """Combines multiple PerformanceSampleSource adapters into one stream."""

    def __init__(self, sources: tuple[PerformanceSampleSource, ...]) -> None:
        self._sources = sources

    def collect_samples(self, run: str, scenario: str) -> tuple[PerformanceSample, ...]:
        collected: list[PerformanceSample] = []
        for source in self._sources:
            collected.extend(source.collect_samples(run=run, scenario=scenario))
        return tuple(collected)


def main() -> int:
    parser = argparse.ArgumentParser(description="Measure iDroid Linux x86_64 performance")
    parser.add_argument("--run", required=True, help="Run identifier (output folder name)")
    parser.add_argument("--scenario", default="idle", help="Scenario name (e.g. idle, swipe)")
    parser.add_argument("--duration", type=float, default=10.0, help="Measurement window in seconds")
    parser.add_argument("--interval", type=float, default=1.0, help="Sampling interval in seconds")
    parser.add_argument("--panel-url", default="http://127.0.0.1:8080", help="Web panel base URL")
    parser.add_argument("--out-dir", default="build/performance", help="Root output directory")
    arguments = parser.parse_args()

    proc_source = LinuxProcessSampleSource()
    all_samples: list[PerformanceSample] = []
    panel_samples: dict[tuple[int, str], PerformanceSample] = {}
    panel_missing: list[PerformanceSample] = []
    start_ns = time.monotonic_ns()
    end_ns = start_ns + int(max(0.0, arguments.duration) * 1_000_000_000)
    panel_source = WebPanelMetricsSampleSource(
        arguments.panel_url, start_ns=start_ns, end_ns=end_ns
    )
    interval_seconds = max(0.1, arguments.interval)
    while time.monotonic_ns() < end_ns:
        resource_samples = proc_source.collect_samples(arguments.run, arguments.scenario)
        resource_done_ns = time.monotonic_ns()
        if resource_done_ns > end_ns:
            # A procfs scan that straddles the deadline cannot be assigned a
            # trustworthy in-window timestamp; retain its metrics as explicit misses.
            all_samples.extend(
                PerformanceSample(
                    run=sample.run,
                    scenario=sample.scenario,
                    source=sample.source,
                    monotonic_ns=end_ns,
                    metric=sample.metric,
                    value=None,
                    unit=sample.unit,
                    missing_reason="sample_completed_after_window",
                )
                for sample in resource_samples
            )
        else:
            all_samples.extend(
                sample for sample in resource_samples
                if start_ns <= sample.monotonic_ns <= end_ns
            )
        if time.monotonic_ns() >= end_ns:
            break
        for sample in panel_source.collect_samples(arguments.run, arguments.scenario):
            if sample.value is not None:
                panel_samples[(sample.monotonic_ns, sample.metric)] = sample
            else:
                panel_missing.append(sample)
        now_ns = time.monotonic_ns()
        if now_ns >= end_ns:
            break
        time.sleep(min(interval_seconds, max(0.0, (end_ns - now_ns) / 1_000_000_000)))
    # The final history fetch may finish later, but only frame timestamps inside
    # the fixed run window are accepted by the source.
    for sample in panel_source.collect_samples(arguments.run, arguments.scenario):
        if sample.value is not None:
            panel_samples[(sample.monotonic_ns, sample.metric)] = sample
        else:
            panel_missing.append(sample)
    all_samples.extend(panel_samples.values())
    all_samples.extend(panel_missing)

    summaries = SummarizePerformanceRun.summarize(all_samples)
    out_dir = Path(arguments.out_dir) / arguments.run
    out_dir.mkdir(parents=True, exist_ok=True)
    with (out_dir / "samples.jsonl").open("w", encoding="utf-8") as fh:
        for sample in all_samples:
            fh.write(json.dumps(asdict(sample)) + "\n")
    summary_payload = [asdict(item) for item in summaries]
    (out_dir / "summary.json").write_text(json.dumps(summary_payload, indent=2), encoding="utf-8")

    for item in summaries:
        p50 = f"{item.p50:.2f}" if item.p50 is not None else "n/a"
        p95 = f"{item.p95:.2f}" if item.p95 is not None else "n/a"
        print(
            f"{item.scenario:12s} {item.metric:24s} n={item.sample_count:3d} "
            f"miss={item.missing_count:2d} p50={p50} p95={p95} {item.unit}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
