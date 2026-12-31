# SPDX-License-Identifier: GPL-3.0-or-later
"""Baseline summaries retain invalid runs and distinguish unknown registry evidence."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import summarize_boot60_baseline as subject


class BaselineTest(unittest.TestCase):
    def test_group_aggregation_and_missing_phase(self):
        with tempfile.TemporaryDirectory() as tmp:
            runs = [Path(tmp) / str(i) for i in range(3)]
            def report90(run, phase):
                return {'valid': 'yes', 'frame_encode': 20, 'A_confirmed': 80,
                        'B_confirmed': 90, 'B_upper': 91}
            def report60(run, phase):
                return {'valid': 'no' if run.name == '2' and phase == 'warm' else 'yes', 'reason': 'missing'}
            with patch.object(subject.report_boot90, 'phase_row', side_effect=report90), patch.object(subject.report_boot60, 'phase_row', side_effect=report60):
                result = subject.summarize(runs)
            self.assertFalse(result['valid_timing'])
            self.assertEqual(len(result['runs']), 3)
            self.assertEqual(result['phases']['cold']['F']['median_s'], 20)
            self.assertIsNone(result['phases']['warm']['F']['median_s'])
            self.assertEqual(result['runs'][0]['registry']['status'], 'unknown')
            with self.assertRaises(ValueError):
                subject.summarize([runs[0], runs[0], runs[1]])

    def test_registry_mismatch_and_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp)
            snap = {name: {'sha256': 'a' * 64} for name in ('registry.version', 'registry.bin', 'DeviceTree')}
            snap['registry.version']['stamp'] = 'pad-12\n'
            merged = json.loads(json.dumps(snap))
            merged['registry.version']['stamp'] = 'pad-13\n'
            record = {'source_before': snap, 'source_after': snap, 'merged_after': merged, 'return_code': 0}
            path = run / 'registry-refresh.json'
            path.write_text(json.dumps(record))
            self.assertEqual(subject.registry(run)['status'], 'verified')
            record['merged_after']['registry.version']['stamp'] = 'pad-12\n'
            path.write_text(json.dumps(record))
            self.assertEqual(subject.registry(run)['status'], 'mismatch')


if __name__ == '__main__':
    unittest.main()
