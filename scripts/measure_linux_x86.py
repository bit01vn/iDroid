#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Read-only performance measurement CLI for iDroid Linux x86_64 sessions."""

from __future__ import annotations

import argparse
from dataclasses import asdict
import json
from pathlib import Path
import sys
import threading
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
        self.identified_epochs: dict[tuple[str, int], dict] = {}
        self.poll_count = 0
        self.failed_polls = 0
        self.connected_polls = 0
        self.disconnected_polls = 0
        self.unknown_connection_polls = 0
        self.unsequenced_frames = 0
        self.unbounded_timestamp_frames = 0
        self.pending_encode_drops: dict[tuple[str, int], dict] = {}
        self.unattributed_drop_snapshot_max: int | None = None

    def note_poll(self, failed: bool = False, connected: bool | None = None) -> None:
        self.poll_count += 1
        self.failed_polls += int(failed)
        self.connected_polls += int(connected is True)
        self.disconnected_polls += int(connected is False)
        self.unknown_connection_polls += int(connected is None)

    def note_drops(self, identity: tuple[str, int] | None, count: int | None) -> None:
        if count is None or count < 0:
            return
        if identity is None:
            self.unattributed_drop_snapshot_max = max(
                count, self.unattributed_drop_snapshot_max or 0
            )
            return
        record = self.pending_encode_drops.get(identity)
        if record is None:
            self.pending_encode_drops[identity] = {
                "first_poll_cumulative": count, "last_poll_cumulative": count,
                "max_cumulative": count, "counter_reset_observed": False,
            }
            return
        if count < record["last_poll_cumulative"]:
            record["counter_reset_observed"] = True
        record["last_poll_cumulative"] = count
        record["max_cumulative"] = max(record["max_cumulative"], count)

    def _new_epoch(self, reason: str | None,
                   identity: tuple[str, int] | None = None) -> dict:
        epoch = {"seen": {}, "last": None, "reset_reason": reason, "identity": identity}
        self.epochs.append(epoch)
        self.current = epoch
        return epoch

    def observe(self, frames: tuple[tuple[str | None, int | None,
                                           int | None, int | None], ...]) -> None:
        for stream_id, generation, sequence, stamp in frames:
            if sequence is None or sequence <= 0:
                self.unsequenced_frames += 1
                continue
            if stamp is None:
                self.unbounded_timestamp_frames += 1
                continue
            identity = (stream_id, generation) if stream_id and generation is not None else None
            if identity is not None:
                epoch = self.identified_epochs.get(identity)
                if epoch is None:
                    reason = "connection_identity_changed" if self.identified_epochs else None
                    epoch = self._new_epoch(reason, identity)
                    self.identified_epochs[identity] = epoch
            else:
                if self.current is None or self.current["identity"] is not None:
                    reason = "stream_identity_unavailable" if self.epochs else None
                    self.current = self._new_epoch(reason)
                epoch = self.current
            seen_stamp = epoch["seen"].get(sequence)
            if seen_stamp is not None:
                if seen_stamp == stamp:
                    continue
                epoch["sequence_anomaly"] = "sequence_reused_with_different_timestamp"
            elif epoch["last"] is not None and sequence < epoch["last"]:
                if identity is None:
                    epoch = self._new_epoch("sequence_counter_decreased_without_stream_identity")
                else:
                    epoch["sequence_anomaly"] = "sequence_decreased_within_connection_identity"
            epoch["seen"][sequence] = stamp
            epoch["last"] = max(sequence, epoch["last"] or 0)

    def report(self) -> dict:
        epochs = []
        all_missing = []
        observed = span_total = 0
        for epoch_number, epoch in enumerate(self.epochs, 1):
            seqs = sorted(epoch["seen"])
            if not seqs:
                continue
            missing = [{"epoch": epoch_number, "first_frame": a + 1, "last_frame": b - 1}
                       for a, b in zip(seqs, seqs[1:]) if b > a + 1]
            span = seqs[-1] - seqs[0] + 1
            observed += len(seqs)
            span_total += span
            all_missing.extend(missing)
            epochs.append({"epoch": epoch_number, "identity": epoch["identity"],
                           "reset_reason": epoch["reset_reason"],
                           "first_frame": seqs[0], "last_frame": seqs[-1],
                           "observed_frames": len(seqs), "sequence_span_frames": span,
                           "missing_sequence_count": span - len(seqs), "missing_ranges": missing,
                           "sequence_anomaly": epoch.get("sequence_anomaly")})
        identities = {epoch["identity"] for epoch in self.epochs if epoch["identity"] is not None}
        unknown_epochs = sum(epoch["identity"] is None for epoch in self.epochs)
        reset_reasons = [epoch["reset_reason"] for epoch in self.epochs
                         if epoch["reset_reason"] is not None]
        counter_resets = sum(reason.startswith("sequence_counter_decreased")
                             for reason in reset_reasons)
        if observed:
            if self.disconnected_polls:
                status = "observed_with_disconnect"
            elif unknown_epochs:
                status = "observed_with_partial_identity"
            elif len(identities) > 1:
                status = "observed_multiple_connections"
            elif reset_reasons:
                status = "observed_with_resets"
            else:
                status = "observed"
        elif self.unsequenced_frames or self.unbounded_timestamp_frames:
            status = "sequence_or_window_unknown"
        elif self.failed_polls == self.poll_count and self.poll_count:
            status = "metrics_unavailable"
        elif self.disconnected_polls == self.poll_count and self.poll_count:
            status = "panel_disconnected"
        elif self.disconnected_polls:
            status = "partial_disconnect_no_sequences"
        elif self.failed_polls:
            status = "partial_poll_failure_no_sequences"
        elif self.poll_count:
            status = "empty_window"
        else:
            status = "no_evidence"
        return {
            "schema": "panel_frame_sequence_coverage.v1", "status": status,
            "identity": "stream_id + per-frame connection_generation when present",
            "interpretation": "Missing ranges are unobserved publication sequences; cause is unknown.",
            "coverage_scope": "internal sequence spans only; initial/final window coverage is unknown",
            "global_coverage_percent": None,
            "cross_connection_coverage": "unknown" if len(identities) > 1 else "not measured",
            "connection_epochs": len(identities),
            "unknown_identity_epochs": unknown_epochs,
            "poll_count": self.poll_count, "failed_polls": self.failed_polls,
            "connected_polls": self.connected_polls,
            "disconnected_polls": self.disconnected_polls,
            "unknown_connection_polls": self.unknown_connection_polls,
            "pending_encode_drops_window_relative": (
                "unknown: no counter baseline was recorded exactly at window start"),
            "pending_encode_drops": [
                {"stream_id": identity[0], "connection_generation": identity[1], **record,
                 "observed_delta_since_first_poll": (
                     record["last_poll_cumulative"] - record["first_poll_cumulative"]
                     if not record["counter_reset_observed"] else None)}
                for identity, record in self.pending_encode_drops.items()
            ],
            "unattributed_drop_snapshot_max": self.unattributed_drop_snapshot_max,
            "unsequenced_frames": self.unsequenced_frames,
            "unbounded_timestamp_frames": self.unbounded_timestamp_frames,
            "counter_resets": counter_resets,
            "connection_epoch_changes": max(0, len(identities) - 1),
            "reset_reasons": reset_reasons,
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
        self.last_frame_observations: tuple[tuple[str | None, int | None,
                                                  int | None, int | None], ...] = ()
        self.last_sample_keys: tuple[tuple[str | None, int | None,
                                           int | None, int, str], ...] = ()
        self.last_poll_failed = False
        self.last_panel_connected: bool | None = None
        self.last_drop_identity: tuple[str, int] | None = None
        self.last_dropped_frames: int | None = None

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
            self.last_panel_connected = None
            self.last_drop_identity = None
            self.last_dropped_frames = None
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
        sample_keys: list[tuple[str | None, int | None, int | None, int, str]] = []
        frame_observations: list[tuple[str | None, int | None, int | None, int | None]] = []
        recent = payload.get("recent_frames") or ()
        stream_id = payload.get("stream_id")
        if not isinstance(stream_id, str) or not stream_id:
            stream_id = None
        connected = payload.get("connected")
        self.last_panel_connected = connected if isinstance(connected, bool) else None
        try:
            current_generation = int(payload["connection_generation"])
        except (KeyError, TypeError, ValueError):
            current_generation = None
        self.last_drop_identity = ((stream_id, current_generation)
                                   if stream_id and current_generation is not None else None)
        try:
            self.last_dropped_frames = int(payload["dropped_frames"])
        except (KeyError, TypeError, ValueError):
            self.last_dropped_frames = None
        for item in recent:
            raw_stamp = item.get("monotonic_ns")
            stamp = int(raw_stamp) if raw_stamp is not None else now_ns
            if stamp < self._start_ns or (self._end_ns is not None and stamp > self._end_ns):
                continue
            try:
                sequence = int(item["frame"])
            except (KeyError, TypeError, ValueError):
                sequence = None
            try:
                generation = int(item["connection_generation"])
            except (KeyError, TypeError, ValueError):
                generation = None
            frame_stamp = int(raw_stamp) if raw_stamp is not None else None
            frame_observations.append((stream_id, generation, sequence, frame_stamp))
            if "recv_ms" in item:
                sample_keys.append((stream_id, generation, sequence, stamp, "panel_recv_ms"))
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
                sample_keys.append((stream_id, generation, sequence, stamp, "panel_encode_ms"))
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
            for field, metric in (
                ("queue_ms", "panel_queue_ms"),
                ("receive_to_encode_done_ms", "panel_receive_to_encode_done_ms"),
            ):
                if field in item:
                    sample_keys.append((stream_id, generation, sequence, stamp, metric))
                    samples.append(PerformanceSample(
                        run=run,
                        scenario=scenario,
                        source="web_panel",
                        monotonic_ns=stamp,
                        metric=metric,
                        value=float(item[field]),
                        unit="ms",
                    ))
            if ("frame_interval_ms" in item and
                    stamp - int(float(item["frame_interval_ms"]) * 1_000_000) >= self._start_ns):
                sample_keys.append((stream_id, generation, sequence, stamp, "frame_interval_ms"))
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


class PanelFrameCollector(threading.Thread):
    """Poll frame history independently of slower process/resource sampling."""

    def __init__(self, source: WebPanelMetricsSampleSource, run: str, scenario: str,
                 interval_seconds: float, end_ns: int) -> None:
        super().__init__(name="panel-frame-collector", daemon=True)
        self.source = source
        self.run_id = run
        self.scenario = scenario
        self.interval_seconds = interval_seconds
        self.end_ns = end_ns
        self.coverage = PanelFrameSequenceCoverage()
        self.samples: dict[tuple, PerformanceSample] = {}
        self.missing: list[PerformanceSample] = []
        self.completed = False
        self.cpu_ms: float | None = None
        self.poll_wall_ms_total = 0.0
        self.poll_wall_ms_max = 0.0
        self.errors: list[str] = []
        self.last_poll_completed_ns: int | None = None
        self.final_history_poll_attempted = False

    def _poll(self) -> None:
        wall_start = time.perf_counter_ns()
        try:
            samples = self.source.collect_samples(self.run_id, self.scenario)
            self.coverage.note_poll(getattr(self.source, "last_poll_failed", False),
                                    getattr(self.source, "last_panel_connected", None))
            self.coverage.note_drops(getattr(self.source, "last_drop_identity", None),
                                     getattr(self.source, "last_dropped_frames", None))
            self.coverage.observe(getattr(self.source, "last_frame_observations", ()))
            sample_keys = getattr(self.source, "last_sample_keys", tuple(
                (None, None, None, sample.monotonic_ns, sample.metric) for sample in samples
            ))
            for key, sample in zip(sample_keys, samples):
                if sample.value is not None:
                    self.samples[key] = sample
            self.missing.extend(sample for sample in samples if sample.value is None)
        except Exception as error:
            self.coverage.note_poll(True)
            self.errors.append(f"{type(error).__name__}: {error}")
            self.missing.append(PerformanceSample(
                run=self.run_id, scenario=self.scenario, source="web_panel",
                monotonic_ns=self.end_ns, metric="panel_encode_ms", value=None, unit="ms",
                missing_reason="panel_frame_collector_poll_exception",
            ))
        finally:
            elapsed_ms = (time.perf_counter_ns() - wall_start) / 1_000_000
            self.poll_wall_ms_total += elapsed_ms
            self.poll_wall_ms_max = max(self.poll_wall_ms_max, elapsed_ms)
            self.last_poll_completed_ns = time.monotonic_ns()

    def run(self) -> None:
        cpu_start = time.thread_time_ns()
        try:
            while time.monotonic_ns() < self.end_ns:
                self._poll()
                now_ns = time.monotonic_ns()
                if now_ns >= self.end_ns:
                    break
                time.sleep(min(self.interval_seconds,
                               max(0.0, (self.end_ns - now_ns) / 1_000_000_000)))
            # A poll that completes after the deadline already fetched the final
            # bounded history. Otherwise take one final snapshot now.
            if self.last_poll_completed_ns is None or self.last_poll_completed_ns <= self.end_ns:
                self.final_history_poll_attempted = True
                self._poll()
        finally:
            self.cpu_ms = (time.thread_time_ns() - cpu_start) / 1_000_000
            self.completed = True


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
    start_ns = time.monotonic_ns()
    end_ns = start_ns + int(max(0.0, arguments.duration) * 1_000_000_000)
    panel_source = WebPanelMetricsSampleSource(
        arguments.panel_url, start_ns=start_ns, end_ns=end_ns
    )
    interval_seconds = max(0.1, arguments.interval)
    panel_collector = PanelFrameCollector(
        panel_source, arguments.run, arguments.scenario, interval_seconds, end_ns
    )
    panel_collector.start()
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
        now_ns = time.monotonic_ns()
        if now_ns >= end_ns:
            break
        time.sleep(min(interval_seconds, max(0.0, (end_ns - now_ns) / 1_000_000_000)))
    panel_collector.join(timeout=2.0)
    collector_completed = not panel_collector.is_alive() and panel_collector.completed
    if collector_completed:
        all_samples.extend(panel_collector.samples.values())
        all_samples.extend(panel_collector.missing)
        coverage_payload = panel_collector.coverage.report()
    else:
        coverage_payload = PanelFrameSequenceCoverage().report()
        coverage_payload["status"] = "collector_shutdown_timeout"
        all_samples.append(PerformanceSample(
            run=arguments.run,
            scenario=arguments.scenario,
            source="web_panel",
            monotonic_ns=end_ns,
            metric="panel_encode_ms",
            value=None,
            unit="ms",
            missing_reason="panel_frame_collector_shutdown_timeout",
        ))
    coverage_payload.update({
        "window_start_ns": start_ns,
        "window_end_ns": end_ns,
        "window_duration_ns": end_ns - start_ns,
        "collector_completed": collector_completed,
        "collector_thread_cpu_ms": panel_collector.cpu_ms if collector_completed else None,
        "collector_thread_cpu_scope": "measurement process frame collector thread; excludes panel server",
        "collector_poll_wall_ms_total": (
            panel_collector.poll_wall_ms_total if collector_completed else None),
        "collector_poll_wall_ms_max": (
            panel_collector.poll_wall_ms_max if collector_completed else None),
        "collector_shutdown_timeout_ms": 2000,
        "collector_errors": panel_collector.errors if collector_completed else None,
        "final_history_poll_attempted": (
            panel_collector.final_history_poll_attempted if collector_completed else None),
        "resource_sampling": (
            "procfs remains synchronous and can delay CLI completion; frame collection runs independently"
        ),
    })
    if collector_completed and panel_collector.errors:
        coverage_payload["status"] = "collector_error"

    summaries = SummarizePerformanceRun.summarize(all_samples)
    out_dir = Path(arguments.out_dir) / arguments.run
    out_dir.mkdir(parents=True, exist_ok=True)
    with (out_dir / "samples.jsonl").open("w", encoding="utf-8") as fh:
        for sample in all_samples:
            fh.write(json.dumps(asdict(sample)) + "\n")
    summary_payload = [asdict(item) for item in summaries]
    (out_dir / "summary.json").write_text(json.dumps(summary_payload, indent=2), encoding="utf-8")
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
