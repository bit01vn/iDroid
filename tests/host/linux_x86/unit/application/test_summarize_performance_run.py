# SPDX-License-Identifier: GPL-3.0-or-later
"""Unit tests for SummarizePerformanceRun use case."""

from __future__ import annotations

import unittest

from tools.linux_x86.application.use_cases.summarize_performance_run import (
    SummarizePerformanceRun,
)
from tools.linux_x86.domain.ports.performance_sample_source import (
    PerformanceSampleSource,
)
from tools.linux_x86.domain.value_objects.performance_sample import PerformanceSample


class StubPerformanceSampleSource(PerformanceSampleSource):
    def __init__(self, samples: tuple[PerformanceSample, ...]) -> None:
        self._samples = samples

    def collect_samples(self, run: str, scenario: str) -> tuple[PerformanceSample, ...]:
        return self._samples


class SummarizePerformanceRunTest(unittest.TestCase):
    def test_computes_p50_p95_over_100ms_and_tracks_missing(self) -> None:
        values = [float(i) for i in range(1, 20)] + [120.0]
        samples = tuple(
            PerformanceSample(
                run="r1",
                scenario="swipe",
                source="web_panel",
                monotonic_ns=i,
                metric="frame_interval_ms",
                value=val,
                unit="ms",
            )
            for i, val in enumerate(values, start=1)
        ) + (
            PerformanceSample(
                run="r1",
                scenario="swipe",
                source="web_panel",
                monotonic_ns=999,
                metric="frame_interval_ms",
                value=None,
                unit="ms",
                missing_reason="stream_reconnecting",
            ),
        )
        _, summaries = SummarizePerformanceRun(StubPerformanceSampleSource(samples)).collect_and_summarize("r1", "swipe")
        self.assertEqual(len(summaries), 1)
        s = summaries[0]
        self.assertEqual(s.sample_count, 20)
        self.assertEqual(s.missing_count, 1)
        self.assertEqual(s.p50, 10.0)
        self.assertEqual(s.p95, 19.0)
        self.assertEqual(s.p99, 120.0)
        self.assertEqual(s.maximum, 120.0)
        self.assertAlmostEqual(s.over_100ms_ratio or 0.0, 0.05)
        self.assertEqual(s.missing_reasons, ("stream_reconnecting",))

    def test_handles_empty_sample_stream(self) -> None:
        _, summaries = SummarizePerformanceRun(StubPerformanceSampleSource(())).collect_and_summarize("r1", "idle")
        self.assertEqual(summaries, ())


if __name__ == "__main__":
    unittest.main()
