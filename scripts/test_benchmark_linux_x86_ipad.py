#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Firmware-free regression checks for honest benchmark summaries."""
import unittest
import tempfile
import json
import sys
from pathlib import Path
from unittest.mock import patch
from PIL import Image
import benchmark_linux_x86_ipad as benchmark
from process_identity import ProcessIdentity
from scene_recognition import ScenarioSpec, classify, crop_image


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

    def test_cli_uses_shared_probe_and_persists_failed_attempt(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            a, b, output = root / 'a.png', root / 'b.png', root / 'report.json'
            Image.new('RGB', (120, 120), 'black').save(a)
            Image.new('RGB', (120, 120), 'white').save(b)
            trial = {'iteration': 0, 'outcome': 'invalid_start', 'interactive_verified': False,
                     'errors': ['unexpected starting scene']}
            def run(base, refs, dimensions, count, record_attempt, record_intent):
                record_attempt(trial)
                return {'swipes': [trial], 'frames': [], 'metrics_errors': [], 'metrics_available': False, 'metrics_coverage': 'unknown'}
            args = ['benchmark', '--reference-page1', str(a), '--reference-page2', str(b),
                    '--output', str(output), '--swipes', '2']
            with patch.object(sys, 'argv', args), \
                 patch.object(benchmark.swipe_probe, 'run', side_effect=run) as probe, \
                 patch.object(benchmark, 'collect_process_resources', return_value={}), \
                 patch('builtins.print'):
                with self.assertRaises(SystemExit) as exit_code:
                    benchmark.main()
            self.assertEqual(exit_code.exception.code, 1)
            self.assertEqual(probe.call_args.args[3], 2)
            report = json.loads(output.read_text())
            self.assertEqual(report['schema_version'], 4)
            self.assertIsNone(report['open_settings_app'])
            journal = json.loads(Path(report['trial_journal']).read_text())
            self.assertEqual(journal['outcome'], 'invalid_start')
            self.assertEqual(journal['reference_set']['sha256'], report['reference_set']['sha256'])
            self.assertFalse(journal['interactive_verified'])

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

    def test_crop_box_and_scenario_spec(self):
        img = Image.new('RGB', (100, 100), 'black')
        cropped = crop_image(img, crop_box=(0.2, 0.2, 0.8, 0.8))
        self.assertEqual(cropped.size, (96, 32))
        ref_a = crop_image(Image.new('RGB', (100, 100), 'black'), crop_box=(0.2, 0.2, 0.8, 0.8))
        ref_b = crop_image(Image.new('RGB', (100, 100), 'white'), crop_box=(0.2, 0.2, 0.8, 0.8))
        self.assertEqual(classify(cropped, [ref_a, ref_b], crop_box=(0.2, 0.2, 0.8, 0.8)), 0)

        scenarios = benchmark.default_p1c_scenarios()
        names = [s.name for s in scenarios]
        self.assertEqual(names, ['home_ab', 'home_ba', 'settings_scroll', 'files_recents', 'switcher_toggle'])
        self.assertTrue(all(isinstance(s, ScenarioSpec) for s in scenarios))
        self.assertIn('unavailable_reason', scenarios[2].action_payload)

    def test_process_identity_recorded_in_report(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            a, b, output = root / 'a.png', root / 'b.png', root / 'report.json'
            Image.new('RGB', (120, 120), 'black').save(a)
            Image.new('RGB', (120, 120), 'white').save(b)
            trial = {'iteration': 0, 'outcome': 'confirmed', 'interactive_verified': False}
            before_snap = {'ikernel': ProcessIdentity(10, '100', '/bin/ikernel', 'boot1', 'ok')}
            after_snap = {'ikernel': ProcessIdentity(10, '100', '/bin/ikernel', 'boot1', 'ok')}
            args = ['benchmark', '--reference-page1', str(a), '--reference-page2', str(b),
                    '--output', str(output), '--swipes', '1']
            with patch.object(sys, 'argv', args), \
                 patch.object(benchmark.swipe_probe, 'run', return_value={
                     'swipes': [trial], 'frames': [], 'metrics_errors': [],
                     'metrics_available': False, 'metrics_coverage': 'unknown',
                 }), \
                 patch.object(benchmark, 'collect_process_resources', return_value={}), \
                 patch('builtins.print'):
                benchmark.main(process_snapshotter=lambda _pids, _idx=[0]: (
                    before_snap if _idx.__setitem__(0, _idx[0] + 1) or _idx[0] == 1 else after_snap
                ))
            report = json.loads(output.read_text())
            self.assertEqual(report['process_transition'], {'ikernel': 'resumed'})
            self.assertEqual(report['process_identity_before']['ikernel']['pid'], 10)
            self.assertEqual(report['process_identity_after']['ikernel']['status'], 'ok')


if __name__ == '__main__':
    unittest.main()
