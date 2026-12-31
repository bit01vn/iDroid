# SPDX-License-Identifier: GPL-3.0-or-later
"""Post-stop milestone evidence tests."""
import json
from pathlib import Path
import tempfile
import unittest

from enrich_boot60_milestones import enrich


class EnrichTest(unittest.TestCase):
    def test_sample_is_not_spawn_and_logs_need_explicit_timestamps(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            for name, value in {
                'result.json': {'start_ns': 10, 'end_ns': 100, 'session_start_command_ns': 12},
                'observation.json': {'start_ns': 10, 'a': {'confirmed': {'published_ns': 70}}},
                'metrics.jsonl.summary.json': {'window_monotonic_ns': {'start': 10}},
            }.items():
                (d / name).write_text(json.dumps(value))
            (d / 'ikernel.log').write_text('spawn_SpringBoard without timestamp\nspawn_backboardd ns=40\n')
            (d / 'gpu-host.log').write_text('gpu_submit ns=50\n')
            records = [{'monotonic_ns': 20, 'processes': {}},
                       {'monotonic_ns': 30, 'processes': {'SpringBoard': {
                           'status': 'observed', 'pid': 3, 'starttime': 4}}}]
            (d / 'metrics.boot90-profile.jsonl').write_text(''.join(json.dumps(r) + '\n' for r in records))
            m = enrich(d)['milestones']
            self.assertEqual(m['spawn_SpringBoard']['status'], 'unknown')
            self.assertEqual(m['spawn_backboardd']['monotonic_ns'], 40)
            self.assertEqual(m['first_gpu_submit']['monotonic_ns'], 50)
            self.assertEqual(m['first_observed_SpringBoard']['resolution_ns'], 10)
            self.assertEqual(m['first_observed_SpringBoard']['monotonic_ns'], 30)
            self.assertEqual(m['home_a_published']['monotonic_ns'], 70)
            self.assertEqual(m['input_dispatch']['status'], 'unknown')

    def test_mismatched_window_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                enrich(Path(tmp))


if __name__ == '__main__':
    unittest.main()
