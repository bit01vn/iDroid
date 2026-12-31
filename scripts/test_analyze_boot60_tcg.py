# SPDX-License-Identifier: GPL-3.0-or-later
"""Test bounded, identity-aware TCG log summarization."""
import json
from pathlib import Path
import tempfile
import unittest

from analyze_boot60_tcg import analyze


class TcgSummaryTest(unittest.TestCase):
    def test_records_identity_and_bounds(self):
        with tempfile.TemporaryDirectory() as temp:
            run = Path(temp)
            d = run / 'cold'
            (d / 'session/tcg-diagnostics').mkdir(parents=True)
            for name, obj in {
                'result.json': {'start_ns': 10},
                'observation.json': {'start_ns': 10, 'a': {'confirmed': {'published_ns': 40}}},
                'metrics.jsonl.summary.json': {'window_monotonic_ns': {'start': 10},
                                               'frames': {'first_fresh_frame_monotonic_ns': 15}},
            }.items():
                (d / name).write_text(json.dumps(obj))
            sample = {'monotonic_ns': 20, 'processes': {'SpringBoard': {'status': 'observed', 'pid': 3, 'starttime': 4}}}
            profile = d / 'metrics.boot90-profile.jsonl'
            profile.write_text(json.dumps(sample) + '\n')
            log = d / 'session/tcg-diagnostics/3'
            log.write_text('pid=3 tid=3 monotonic_ns=30 type=translation_batch translation_count=1024 elapsed_us=5\n'
                           'pid=3 tid=3 monotonic_ns=50 type=capacity_flush translation_count=1 elapsed_us=0\n')
            result = analyze(run, 'cold')
            self.assertEqual(result['translation_batch_records'], 1)
            self.assertEqual(result['capacity_flush_records'], 0)
            self.assertEqual(result['recorded_elapsed_us'], 5)
            self.assertEqual(result['total_file_records'], 2)
            log.write_text('pid=4 tid=3 monotonic_ns=30 type=translation_batch translation_count=1024 elapsed_us=5\n')
            self.assertEqual(analyze(run, 'cold')['status'], 'unknown')
            sample['processes']['SpringBoard']['starttime'] = 5
            profile.write_text(profile.read_text() + json.dumps(sample) + '\n')
            self.assertEqual(analyze(run, 'cold')['status'], 'unknown')


if __name__ == '__main__':
    unittest.main()
