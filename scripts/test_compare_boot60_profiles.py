# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for paired profile comparisons."""
from pathlib import Path
import unittest
from unittest.mock import patch

import compare_boot60_profiles as subject


class CompareTest(unittest.TestCase):
    def test_pairs_missing_timing_and_duplicate(self):
        runs = [Path('/tmp') / name for name in ('P01', 'C01', 'P02', 'C02')]
        def row(run, phase):
            a = 104 if run.name.startswith('P') else 100
            return {'valid': 'no' if run.name == 'C02' and phase == 'warm' else 'yes',
                    'frame_encode': 20, 'A_confirmed': a, 'B_upper': 110, 'reason': 'missing'}
        with patch.object(subject.report_boot90, 'phase_row', side_effect=row), patch.object(subject.report_boot90, 'read_json', return_value={'b': {'readiness_upper_bound_ns': 100}}), patch.object(subject, 'profile', return_value={'status': 'unknown'}):
            result = subject.compare(runs)
        self.assertFalse(result['valid_timing'])
        self.assertTrue(result['pairs'][0]['phases']['cold']['overhead_above_3_percent'])
        self.assertTrue(result['pairs'][0]['phases']['cold']['absolute_deviation_above_3_percent'])
        self.assertIsNone(result['pairs'][1]['phases']['warm']['A_relative_overhead'])
        with self.assertRaises(ValueError):
            subject.compare([runs[0]] * 4)

    def test_negative_deviation_is_flagged(self):
        runs = [Path('/tmp') / name for name in ('P01', 'C01', 'P02', 'C02')]
        def row(run, phase):
            return {'valid': 'yes', 'frame_encode': 20, 'A_confirmed': 96 if run.name.startswith('P') else 100,
                    'B_upper': 110, 'reason': ''}
        with patch.object(subject.report_boot90, 'phase_row', side_effect=row), patch.object(subject.report_boot90, 'read_json', return_value={'b': {'readiness_upper_bound_ns': 100}}), patch.object(subject, 'profile', return_value={'status': 'unknown'}):
            result = subject.compare(runs)
        phase = result['pairs'][0]['phases']['cold']
        self.assertFalse(phase['overhead_above_3_percent'])
        self.assertTrue(phase['absolute_deviation_above_3_percent'])

    def test_coverage_never_extrapolated(self):
        rows = [{'window_duration_ns': 5, 'covered_ns': 3, 'runtime_ns': 1,
                 'runqueue_ns': 1, 'residual_ns': 1},
                {'window_duration_ns': 5, 'covered_ns': 2, 'runtime_ns': 1,
                 'runqueue_ns': 0, 'residual_ns': None}]
        with patch.object(subject.analyze_boot60_profile, 'windows', return_value=({}, rows)), patch.object(subject.analyze_boot60_profile, 'whole_window', return_value={'status': 'observed'}):
            result = subject.profile(Path('/tmp/run'), 'cold')
        self.assertEqual(result['per_bin_aggregate']['coverage_ratio'], .5)
        self.assertEqual(result['per_bin_aggregate']['runtime_ns'], 2)
        self.assertIsNone(result['per_bin_aggregate']['residual_ns'])
        rows[1]['covered_ns'] = None
        with patch.object(subject.analyze_boot60_profile, 'windows', return_value=({}, rows)), patch.object(subject.analyze_boot60_profile, 'whole_window', return_value={'status': 'observed'}):
            self.assertEqual(subject.profile(Path('/tmp/run'), 'cold')['per_bin_aggregate']['status'], 'unknown')


if __name__ == '__main__':
    unittest.main()
