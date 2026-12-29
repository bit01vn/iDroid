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


class PanelFrameSequenceCoverage:
    """Count observed frame sequence gaps, without using timestamps as IDs."""

    def __init__(self) -> None:
        self.epochs: list[dict] = []
        self.current: dict | None = None
        self.poll_count = 0
        self.failed_polls = 0
        self.unsequenced_frames = 0
        self.unbounded_timestamp_frames = 0

    def note_poll(self, failed: bool = False) -> None:
        self.poll_count += 1
        self.failed_polls += int(failed)

    def _new_epoch(self, reason: str | None) -> None:
        self.current = {"seen": {}, "last": None, "reset_reason": reason}
        self.epochs.append(self.current)

    def observe(self, frames: tuple[tuple[int | None, int | None], ...]) -> None:
        for sequence, stamp in frames:
            if sequence is None or sequence <= 0:
                self.unsequenced_frames += 1
                continue
            if stamp is None:
                self.unbounded_timestamp_frames += 1
                continue
            if self.current is None:
                self._new_epoch(None)
            seen_stamp = self.current["seen"].get(sequence)
            if seen_stamp is not None:
                if seen_stamp == stamp:
                    continue
                self._new_epoch("sequence_reused_with_different_timestamp")
            elif self.current["last"] is not None and sequence < self.current["last"]:
                self._new_epoch("sequence_counter_decreased_without_stream_identity")
            self.current["seen"][sequence] = stamp
            self.current["last"] = sequence

    def report(self) -> dict:
        epochs = []
        all_missing = []
        observed = span_total = resets = 0
        for epoch_number, epoch in enumerate(self.epochs, 1):
            seqs = sorted(epoch["seen"])
            if not seqs:
                continue
            missing = [{"epoch": epoch_number, "first_frame": a + 1, "last_frame": b - 1}
                       for a, b in zip(seqs, seqs[1:]) if b > a + 1]
            span = seqs[-1] - seqs[0] + 1
            observed += len(seqs)
            span_total += span
            resets += int(epoch["reset_reason"] is not None)
            all_missing.extend(missing)
            epochs.append({"epoch": epoch_number, "reset_reason": epoch["reset_reason"],
                           "first_frame": seqs[0], "last_frame": seqs[-1],
                           "observed_frames": len(seqs), "sequence_span_frames": span,
                           "missing_sequence_count": span - len(seqs), "missing_ranges": missing})
        status = ("observed_with_resets" if resets else "observed") if observed else (
            "sequence_or_window_unknown" if self.unsequenced_frames or self.unbounded_timestamp_frames
            else "no_evidence")
        return {
            "schema": "panel_frame_sequence_coverage.v1", "status": status,
            "identity": "unavailable: /api/metrics has no connection or stream identifier",
            "interpretation": "Missing ranges are unobserved publication sequences; cause is unknown.",
            "coverage_scope": "internal sequence spans only; initial/final window coverage is unknown",
            "global_coverage_percent": None,
            "cross_reset_coverage": "unknown" if resets else "stream identity unavailable",
            "poll_count": self.poll_count, "failed_polls": self.failed_polls,
            "unsequenced_frames": self.unsequenced_frames,
            "unbounded_timestamp_frames": self.unbounded_timestamp_frames,
            "counter_resets": resets,
            "reset_reasons": [e["reset_reason"] for e in self.epochs if e["reset_reason"]],
            "observed_frames": observed, "sequence_span_frames": span_total,
            "missing_sequence_count": span_total - observed, "missing_ranges": all_missing,
            "coverage_percent_within_observed_spans": (
                observed * 100.0 / span_total if span_total else None),
            "epochs": epochs,
        }


class WebPanelMetricsSampleSource(PerformanceSampleSource):
    """Reads bounded frame metrics from the running web-panel HTTP /api/metrics endpoint."""

    def __init__(self, panel_url: str, timeout_seconds: float = 1.5,
                 start_ns: int = 0, end_ns: int | None = None) -> None:
        self._metrics_url = panel_url.rstrip("/") + "/api/metrics"
        self._timeout_seconds = timeout_seconds
        self._start_ns = start_ns
        self._end_ns = end_ns
        self.last_frame_observations: tuple[tuple[int | None, int | None], ...] = ()
        self.last_sample_keys: tuple[tuple[int | None, int, str], ...] = ()
        self.last_poll_failed = False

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
            self.last_frame_observations = ()
            self.last_sample_keys = ()
            self.last_poll_failed = True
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
        sample_keys: list[tuple[int | None, int, str]] = []
        frame_observations: list[tuple[int | None, int | None]] = []
        recent = payload.get("recent_frames") or ()
        for item in recent:
            raw_stamp = item.get("monotonic_ns")
            stamp = int(raw_stamp) if raw_stamp is not None else now_ns
            if stamp < self._start_ns or (self._end_ns is not None and stamp > self._end_ns):
                continue
            try:
                sequence = int(item["frame"])
            except (KeyError, TypeError, ValueError):
                sequence = None
            frame_observations.append((sequence, int(raw_stamp) if raw_stamp is not None else None))
            if "recv_ms" in item:
                sample_keys.append((sequence, stamp, "panel_recv_ms"))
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
                sample_keys.append((sequence, stamp, "panel_encode_ms"))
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
                sample_keys.append((sequence, stamp, "frame_interval_ms"))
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
        self.last_frame_observations = tuple(frame_observations)
        self.last_sample_keys = tuple(sample_keys)
        self.last_poll_failed = False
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
    panel_samples: dict[tuple[int | None, int, str], PerformanceSample] = {}
    panel_missing: list[PerformanceSample] = []
    panel_coverage = PanelFrameSequenceCoverage()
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
        collected = panel_source.collect_samples(arguments.run, arguments.scenario)
        panel_coverage.note_poll(getattr(panel_source, "last_poll_failed", False))
        panel_coverage.observe(getattr(panel_source, "last_frame_observations", ()))
        sample_keys = getattr(panel_source, "last_sample_keys", tuple(
            (None, sample.monotonic_ns, sample.metric) for sample in collected
        ))
        for key, sample in zip(sample_keys, collected):
            if sample.value is not None:
                panel_samples[key] = sample
        panel_missing.extend(sample for sample in collected if sample.value is None)
        now_ns = time.monotonic_ns()
        if now_ns >= end_ns:
            break
        time.sleep(min(interval_seconds, max(0.0, (end_ns - now_ns) / 1_000_000_000)))
    # The final history fetch may finish later, but only frame timestamps inside
    # the fixed run window are accepted by the source.
    collected = panel_source.collect_samples(arguments.run, arguments.scenario)
    panel_coverage.note_poll(getattr(panel_source, "last_poll_failed", False))
    panel_coverage.observe(getattr(panel_source, "last_frame_observations", ()))
    sample_keys = getattr(panel_source, "last_sample_keys", tuple(
        (None, sample.monotonic_ns, sample.metric) for sample in collected
    ))
    for key, sample in zip(sample_keys, collected):
        if sample.value is not None:
            panel_samples[key] = sample
    panel_missing.extend(sample for sample in collected if sample.value is None)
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
    coverage_payload = panel_coverage.report()
    (out_dir / "coverage.json").write_text(json.dumps(coverage_payload, indent=2), encoding="utf-8")

    for item in summaries:
        p50 = f"{item.p50:.2f}" if item.p50 is not None else "n/a"
        p95 = f"{item.p95:.2f}" if item.p95 is not None else "n/a"
        print(
            f"{item.scenario:12s} {item.metric:24s} n={item.sample_count:3d} "
            f"miss={item.missing_count:2d} p50={p50} p95={p95} {item.unit}"
        )
    print(
        f"panel-frame-sequences status={coverage_payload['status']} "
        f"observed={coverage_payload['observed_frames']} "
        f"missing={coverage_payload['missing_sequence_count']} "
        f"resets={coverage_payload['counter_resets']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
