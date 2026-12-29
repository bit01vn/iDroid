#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Firmware-free regression checks for honest benchmark summaries."""
import unittest
import tempfile
import json
from pathlib import Path
from unittest.mock import patch
from PIL import Image
import benchmark_linux_x86_ipad as benchmark


class BenchmarkTest(unittest.TestCase):
    def test_nearest_rank_percentiles(self):
        self.assertEqual(benchmark.percentile([1829.7, 2410.2, 462.7, 1112.7], 50), 1112.7)
        self.assertEqual(benchmark.percentile([1829.7, 2410.2, 462.7, 1112.7], 95), 2410.2)
        self.assertIsNone(benchmark.percentile([], 50))

    def test_no_change_is_not_a_success(self):
        result = benchmark.summarize_swipes([
            {'first_change_ms': None, 'last_observed_change_ms': None, 'server_frames_delta': 0},
            {'first_change_ms': 800, 'last_observed_change_ms': 900, 'server_frames_delta': 2},
        ])
        self.assertEqual(result['no_change_count'], 1)
        self.assertEqual(result['destination_verified_count'], 0)
        self.assertNotIn('settle_p50_ms', result)

    def test_resource_pool_uses_session_path_and_missing_is_unknown(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pool = root / "cache" / "shared_tb.pool"
            pool.parent.mkdir()
            pool.write_bytes(b"x" * (2 * 1024 * 1024))
            (root / "session.json").write_text(json.dumps({"shared_tb_store": str(pool)}))
            with patch.object(benchmark.os, "listdir", return_value=[]), \
                 patch.object(benchmark.subprocess, "check_output", side_effect=OSError):
                self.assertEqual(benchmark.collect_process_resources(root)["shared_tb_pool_mib"], 2.0)
                pool.unlink()
                self.assertIsNone(benchmark.collect_process_resources(root)["shared_tb_pool_mib"])

    def test_final_diff_uses_actual_final_frame(self):
        baseline = Image.new('RGB', (20, 20), (0, 0, 0))
        final = Image.new('RGB', (20, 20), (1, 1, 1))
        with patch.object(benchmark, 'api_get_frame', side_effect=[(b'', baseline), (b'', final)]), \
             patch.object(benchmark, 'api_get_json', return_value={'frames': 1}), \
             patch.object(benchmark.time, 'monotonic', side_effect=[0, 0.1, 0.2, 0.3, 2]), \
             patch.object(benchmark.time, 'sleep'):
            result = benchmark.measure_transition('unused', lambda: None, window_s=1)
        self.assertEqual(result['final_diff_from_start'], 1.0)
        self.assertIsNone(result['first_change_ms'])
        self.assertFalse(result['destination_verified'])
        self.assertNotIn('settle_ms', result)


if __name__ == '__main__':
    unittest.main()
