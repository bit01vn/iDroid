# SPDX-License-Identifier: GPL-3.0-or-later
"""Sequence coverage accounting for overlapping web-panel metric polls."""
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from scripts import measure_linux_x86
from scripts.measure_linux_x86 import PanelFrameSequenceCoverage, WebPanelMetricsSampleSource
from tools.linux_x86.domain.value_objects.performance_sample import PerformanceSample


def frame(sequence, stamp=None, **metrics):
    return {"frame": sequence, "monotonic_ns": sequence if stamp is None else stamp, **metrics}


class PanelSequenceCoverageTest(unittest.TestCase):
    def test_300_frames_in_overlapping_batches_are_counted_once(self):
        coverage = PanelFrameSequenceCoverage()
        coverage.observe(tuple((sequence, sequence * 10) for sequence in range(1, 257)))
        coverage.observe(tuple((sequence, sequence * 10) for sequence in range(45, 301)))

        report = coverage.report()
        self.assertEqual(report["observed_frames"], 300)
        self.assertEqual(report["sequence_span_frames"], 300)
        self.assertEqual(report["missing_sequence_count"], 0)
        self.assertEqual(report["coverage_percent_within_observed_spans"], 100.0)
        self.assertEqual(report["cross_reset_coverage"], "stream identity unavailable")
        self.assertIsNone(report["global_coverage_percent"])
        self.assertIn("initial/final window coverage is unknown", report["coverage_scope"])

    def test_gap_larger_than_ring_reports_only_unobserved_sequences(self):
        coverage = PanelFrameSequenceCoverage()
        coverage.observe(tuple((sequence, sequence * 10) for sequence in range(1, 21)))
        coverage.observe(tuple((sequence, sequence * 10) for sequence in range(300, 556)))

        report = coverage.report()
        self.assertEqual(report["missing_sequence_count"], 279)
        self.assertEqual(report["missing_ranges"], [
            {"epoch": 1, "first_frame": 21, "last_frame": 299},
        ])
        self.assertIn("unobserved publication sequences", report["interpretation"])

    def test_same_timestamp_does_not_merge_distinct_frame_sequences(self):
        payload = {"recent_frames": [
            frame(7, 500, encode_ms=1.0), frame(8, 500, encode_ms=2.0),
        ]}
        source = WebPanelMetricsSampleSource("http://localhost", start_ns=0, end_ns=1000)
        with patch("urllib.request.urlopen",
                   return_value=io.BytesIO(json.dumps(payload).encode("utf-8"))):
            samples = source.collect_samples("run", "swipe")

        self.assertEqual([sample.value for sample in samples], [1.0, 2.0])
        self.assertEqual(source.last_sample_keys, (
            (7, 500, "panel_encode_ms"), (8, 500, "panel_encode_ms"),
        ))
        coverage = PanelFrameSequenceCoverage()
        coverage.observe(source.last_frame_observations)
        self.assertEqual(coverage.report()["observed_frames"], 2)

    def test_counter_reset_starts_unknown_epoch_without_cross_epoch_gap(self):
        coverage = PanelFrameSequenceCoverage()
        coverage.observe(tuple((sequence, sequence * 10) for sequence in range(250, 261)))
        coverage.observe(tuple((sequence, 10000 + sequence) for sequence in range(1, 11)))

        report = coverage.report()
        self.assertEqual(report["counter_resets"], 1)
        self.assertEqual(report["reset_reasons"], [
            "sequence_counter_decreased_without_stream_identity",
        ])
        self.assertEqual(report["missing_sequence_count"], 0)
        self.assertEqual(report["cross_reset_coverage"], "unknown")
        self.assertEqual(len(report["epochs"]), 2)

    def test_absent_sequence_is_reported_as_no_coverage_evidence(self):
        coverage = PanelFrameSequenceCoverage()
        coverage.observe(((None, 100),))
        report = coverage.report()
        self.assertEqual(report["status"], "sequence_or_window_unknown")
        self.assertIsNone(report["coverage_percent_within_observed_spans"])

    def test_missing_publication_timestamp_is_not_fabricated_for_coverage(self):
        payload = {"recent_frames": [{"frame": 1, "encode_ms": 1.0}]}
        source = WebPanelMetricsSampleSource("http://localhost", start_ns=0, end_ns=1000)
        with patch("urllib.request.urlopen",
                   return_value=io.BytesIO(json.dumps(payload).encode("utf-8"))):
            samples = source.collect_samples("run", "swipe")

        self.assertEqual(len(samples), 1)
        self.assertEqual(source.last_frame_observations, ((1, None),))
        coverage = PanelFrameSequenceCoverage()
        coverage.observe(source.last_frame_observations)
        report = coverage.report()
        self.assertEqual(report["status"], "sequence_or_window_unknown")
        self.assertEqual(report["unbounded_timestamp_frames"], 1)
        self.assertEqual(report["observed_frames"], 0)

    def test_failed_poll_keeps_an_explicit_missing_sample(self):
        source = WebPanelMetricsSampleSource("http://localhost", start_ns=100, end_ns=200)
        with patch("urllib.request.urlopen", side_effect=OSError("unavailable")):
            samples = source.collect_samples("run", "swipe")

        self.assertTrue(source.last_poll_failed)
        self.assertEqual(len(samples), 1)
        self.assertIsNone(samples[0].value)
        self.assertEqual(samples[0].missing_reason, "web_panel_metrics_unavailable")

    def test_main_persists_failed_poll_sample_without_a_sequence_key(self):
        class EmptyProcSource:
            def collect_samples(self, run, scenario):
                return ()

        class FailedPanelSource:
            last_poll_failed = True
            last_frame_observations = ()
            last_sample_keys = ()

            def __init__(self, panel_url, start_ns, end_ns):
                pass

            def collect_samples(self, run, scenario):
                return (PerformanceSample(
                    run=run, scenario=scenario, source="web_panel", monotonic_ns=100,
                    metric="panel_encode_ms", value=None, unit="ms",
                    missing_reason="web_panel_metrics_unavailable",
                ),)

        with tempfile.TemporaryDirectory() as output_dir, \
             patch.object(sys, "argv", ["measure_linux_x86.py", "--run", "poll-miss",
                                         "--duration", "0", "--out-dir", output_dir]), \
             patch.object(measure_linux_x86, "LinuxProcessSampleSource", EmptyProcSource), \
             patch.object(measure_linux_x86, "WebPanelMetricsSampleSource", FailedPanelSource):
            self.assertEqual(measure_linux_x86.main(), 0)
            run_dir = Path(output_dir) / "poll-miss"
            samples = [json.loads(line) for line in
                       (run_dir / "samples.jsonl").read_text().splitlines()]
            coverage = json.loads((run_dir / "coverage.json").read_text())

        self.assertEqual(len(samples), 1)
        self.assertEqual(samples[0]["missing_reason"], "web_panel_metrics_unavailable")
        self.assertEqual(coverage["failed_polls"], 1)


if __name__ == "__main__":
    unittest.main()
