# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for conservative boot profile windows."""
import json
from pathlib import Path
import tempfile
import unittest

from analyze_boot60_profile import windows, whole_window


class ProfileTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.run = Path(self.tmp.name)
        self.phase = self.run / 'cold'
        self.phase.mkdir()
        self.write('result.json', {'start_ns': 1})
        self.write('observation.json', {'start_ns': 1, 'a': {'confirmed': {'published_ns': 10_000_000_001}}})
        self.write('metrics.jsonl.summary.json', {'window_monotonic_ns': {'start': 1},
                   'frames': {'first_fresh_frame_monotonic_ns': 1}})

    def write(self, name, data):
        (self.phase / name).write_text(json.dumps(data))

    def sample(self, ts, *, baseline=False, start=3, wait=1, wchan='futex'):
        return {'monotonic_ns': ts, 'processes': {'SpringBoard': {'status': 'observed',
                'pid': 2, 'starttime': 3, 'threads': [{'tid': 2, 'thread_starttime': start,
                'baseline': baseline, 'sched_runtime_ns_delta': 2, 'runqueue_wait_ns_delta': wait,
                'wchan_status': 'observed', 'wchan': wchan}]}}}

    def test_boundaries_missing_and_identity(self):
        records = [self.sample(1, baseline=True), self.sample(2_000_000_001),
                   self.sample(4_000_000_001), self.sample(6_000_000_001),
                   self.sample(8_000_000_001, start=4), self.sample(10_000_000_001, start=4)]
        (self.phase / 'metrics.boot90-profile.jsonl').write_text(''.join(json.dumps(x) + '\n' for x in records))
        markers, rows = windows(self.run, 'cold')
        self.assertEqual(markers['frame_1_encode_ns'], 1)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]['covered_ns'], 4_000_000_000)
        self.assertEqual(rows[0]['runtime_ns'], 4)
        self.assertEqual(rows[0]['runqueue_ns'], 2)
        self.assertEqual(rows[0]['residual_ns'], 3_999_999_994)
        self.assertEqual(rows[1]['covered_ns'], 2_000_000_000)
        self.assertEqual(json.loads(rows[1]['wchan_snapshot_counts']), {'futex': 2})

    def test_whole_window_includes_bin_crossing_once_and_guards_identity(self):
        records = [self.sample(1, baseline=True), self.sample(4_000_000_001),
                   self.sample(6_000_000_001), self.sample(8_000_000_001, start=4),
                   self.sample(10_000_000_001, start=4, baseline=True)]
        (self.phase / 'metrics.boot90-profile.jsonl').write_text(''.join(json.dumps(x) + '\n' for x in records))
        _, rows = windows(self.run, 'cold')
        whole = whole_window(self.run, 'cold')
        self.assertEqual(sum(row['covered_ns'] or 0 for row in rows), 4_000_000_000)
        self.assertEqual(whole['covered_ns'], 6_000_000_000)
        self.assertEqual(whole['runtime_ns'], 4)
        self.assertEqual(whole['runqueue_ns'], 2)

    def test_snapshot_on_boundary_counted_once(self):
        records = [self.sample(1, baseline=True), self.sample(5_000_000_001),
                   self.sample(10_000_000_001)]
        (self.phase / 'metrics.boot90-profile.jsonl').write_text(''.join(json.dumps(x) + '\n' for x in records))
        _, rows = windows(self.run, 'cold')
        self.assertIsNone(rows[0]['wchan_snapshot_counts'])
        self.assertEqual(json.loads(rows[1]['wchan_snapshot_counts']), {'futex': 1})

    def test_missing_profile_and_bad_timestamps(self):
        _, rows = windows(self.run, 'cold')
        self.assertIsNone(rows[0]['runtime_ns'])
        self.write('observation.json', {'start_ns': 2})
        with self.assertRaises(ValueError):
            windows(self.run, 'cold')


if __name__ == '__main__':
    unittest.main()
