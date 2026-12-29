# SPDX-License-Identifier: GPL-3.0-or-later
"""The panel's bounded history must not leak earlier frames into a run."""
import io
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

from scripts import measure_linux_x86
from scripts.measure_linux_x86 import WebPanelMetricsSampleSource
from tools.linux_x86.domain.value_objects.performance_sample import PerformanceSample


class PerformanceWindowTest(unittest.TestCase):
    def test_filters_frames_outside_measurement_window(self):
        payload = {"recent_frames": [
            {"monotonic_ns": 99, "encode_ms": 100},
            {"monotonic_ns": 100, "encode_ms": 2},
            {"monotonic_ns": 200, "encode_ms": 3},
            {"monotonic_ns": 201, "encode_ms": 200},
        ]}
        with patch("urllib.request.urlopen", return_value=io.BytesIO(json.dumps(payload).encode())):
            samples = WebPanelMetricsSampleSource("http://localhost", start_ns=100,
                                                 end_ns=200).collect_samples("run", "swipe")
        self.assertEqual([sample.value for sample in samples], [2, 3])

    def test_interval_crossing_start_is_not_part_of_run(self):
        payload = {"recent_frames": [
            {"monotonic_ns": 1_500_000, "frame_interval_ms": 1.0, "encode_ms": 2},
            {"monotonic_ns": 2_500_000, "frame_interval_ms": 1.0, "encode_ms": 3},
        ]}
        with patch("urllib.request.urlopen", return_value=io.BytesIO(json.dumps(payload).encode())):
            samples = WebPanelMetricsSampleSource("http://localhost", start_ns=1_000_000,
                                                 end_ns=3_000_000).collect_samples("run", "swipe")
        intervals = [sample.value for sample in samples if sample.metric == "frame_interval_ms"]
        self.assertEqual(intervals, [1.0])

    def test_main_uses_fixed_deadline_after_procfs_overrun(self):
        start_ns = 100
        deadline_ns = start_ns + 1_000_000_000
        clock = [start_ns]
        panel_polled = threading.Event()

        class SlowProcSource:
            def collect_samples(self, run, scenario):
                if not panel_polled.wait(0.25):
                    raise AssertionError("frame collector was blocked behind procfs")
                clock[0] = deadline_ns + 10
                return (PerformanceSample(
                    run=run, scenario=scenario, source="procfs", monotonic_ns=start_ns,
                    metric="process_count", value=4, unit="count",
                ),)

        class FixedPanelSource:
            last_bounds = None
            calls = 0

            def __init__(self, panel_url, start_ns, end_ns):
                type(self).last_bounds = (start_ns, end_ns)

            def collect_samples(self, run, scenario):
                type(self).calls += 1
                panel_polled.set()
                return ()

        with tempfile.TemporaryDirectory() as output_dir, \
             patch.object(sys, "argv", ["measure_linux_x86.py", "--run", "bounded",
                                         "--duration", "1", "--out-dir", output_dir]), \
             patch.object(measure_linux_x86, "LinuxProcessSampleSource", SlowProcSource), \
             patch.object(measure_linux_x86, "WebPanelMetricsSampleSource", FixedPanelSource), \
             patch.object(measure_linux_x86.time, "monotonic_ns", side_effect=lambda: clock[0]):
            self.assertEqual(measure_linux_x86.main(), 0)
            samples = [json.loads(line) for line in
                       (Path(output_dir) / "bounded" / "samples.jsonl").read_text().splitlines()]
            coverage = json.loads((Path(output_dir) / "bounded" / "coverage.json").read_text())

        self.assertEqual(FixedPanelSource.last_bounds, (start_ns, deadline_ns))
        self.assertGreaterEqual(FixedPanelSource.calls, 1)
        self.assertTrue(coverage["collector_completed"])
        self.assertIsNotNone(coverage["collector_thread_cpu_ms"])
        self.assertGreaterEqual(coverage["collector_poll_wall_ms_total"], 0.0)
        self.assertEqual(coverage["window_start_ns"], start_ns)
        self.assertEqual(coverage["window_end_ns"], deadline_ns)
        self.assertEqual(coverage["window_duration_ns"], deadline_ns - start_ns)
        self.assertEqual(len(samples), 1)
        self.assertIsNone(samples[0]["value"])
        self.assertEqual(samples[0]["missing_reason"], "sample_completed_after_window")
        # The deadline is a synthetic timestamp sentinel for this explicit miss.
        self.assertEqual(samples[0]["monotonic_ns"], deadline_ns)


if __name__ == "__main__":
    unittest.main()
