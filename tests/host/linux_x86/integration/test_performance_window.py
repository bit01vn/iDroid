# SPDX-License-Identifier: GPL-3.0-or-later
"""The panel's bounded history must not leak earlier frames into a run."""
import io
import json
import unittest
from unittest.mock import patch

from scripts.measure_linux_x86 import WebPanelMetricsSampleSource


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


if __name__ == "__main__":
    unittest.main()
