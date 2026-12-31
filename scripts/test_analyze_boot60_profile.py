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
        self.assertIsNone(rows[0]['ctxt_switches'])
        self.assertIsNone(rows[0]['faults'])
        self.write('observation.json', {'start_ns': 2})
        with self.assertRaises(ValueError):
            windows(self.run, 'cold')

    def test_ctxt_faults_and_worker_threads_summary(self):
        def rich_sample(ts, *, baseline=False, vol=None, nonvol=None, minflt=None, majflt=None, workers=()):
            main = {'tid': 2, 'thread_starttime': 3, 'baseline': baseline,
                    'sched_runtime_ns_delta': 10, 'runqueue_wait_ns_delta': 5,
                    'wchan_status': 'observed', 'wchan': 'futex_do_wait'}
            if vol is not None:
                main['voluntary_ctxt_switches_delta'] = vol
            if nonvol is not None:
                main['nonvoluntary_ctxt_switches_delta'] = nonvol
            if minflt is not None:
                main['minflt_delta'] = minflt
            if majflt is not None:
                main['majflt_delta'] = majflt
            return {'monotonic_ns': ts, 'processes': {'SpringBoard': {'status': 'observed',
                    'pid': 2, 'starttime': 3, 'threads': [main, *workers]}}}

        w1_base = {'tid': 10, 'thread_starttime': 5, 'baseline': True,
                   'sched_runtime_ns_delta': 0, 'runqueue_wait_ns_delta': 0,
                   'state': 'S', 'wchan_status': 'observed', 'wchan': 'futex_do_wait'}
        w2_base = {'tid': 11, 'thread_starttime': 6, 'baseline': True,
                   'sched_runtime_ns_delta': 0, 'runqueue_wait_ns_delta': 0,
                   'state': 'R', 'wchan_status': 'observed', 'wchan': '0'}
        w1_t1 = {'tid': 10, 'thread_starttime': 5, 'baseline': False,
                 'sched_runtime_ns_delta': 100, 'runqueue_wait_ns_delta': 20,
                 'state': 'S', 'wchan_status': 'observed', 'wchan': 'futex_do_wait'}
        w2_t1 = {'tid': 11, 'thread_starttime': 6, 'baseline': False,
                 'sched_runtime_ns_delta': 200, 'runqueue_wait_ns_delta': 30,
                 'state': 'R', 'wchan_status': 'observed', 'wchan': '0'}
        w1_t2 = {'tid': 10, 'thread_starttime': 5, 'baseline': False,
                 'sched_runtime_ns_delta': 50, 'runqueue_wait_ns_delta': 10,
                 'state': 'S', 'wchan_status': 'observed', 'wchan': 'ep_poll'}
        records = [
            rich_sample(1, baseline=True, workers=[w1_base, w2_base]),
            rich_sample(2_000_000_001, vol=12, nonvol=3, minflt=7, majflt=1, workers=[w1_t1, w2_t1]),
            rich_sample(4_000_000_001, vol=8, nonvol=2, minflt=3, majflt=0, workers=[w1_t2]),
        ]
        (self.phase / 'metrics.boot90-profile.jsonl').write_text(''.join(json.dumps(x) + '\n' for x in records))
        _, rows = windows(self.run, 'cold')
        whole = whole_window(self.run, 'cold')
        self.assertEqual(json.loads(rows[0]['ctxt_switches']), {'voluntary': 20, 'nonvoluntary': 5})
        self.assertEqual(json.loads(rows[0]['faults']), {'minflt': 10, 'majflt': 1})
        self.assertEqual(json.loads(rows[0]['worker_threads_summary']), {
            'runtime_ns': 350,
            'runqueue_ns': 60,
            'wchan_snapshot_counts': {'R': 1, 'futex_do_wait': 1, 'other': 1},
        })
        self.assertEqual(whole['ctxt_switches'], {'voluntary': 20, 'nonvoluntary': 5})
        self.assertEqual(whole['faults'], {'minflt': 10, 'majflt': 1})
        self.assertEqual(whole['worker_threads_summary'], {
            'runtime_ns': 350,
            'runqueue_ns': 60,
            'wchan_snapshot_counts': {'R': 1, 'futex_do_wait': 1, 'other': 1},
        })


if __name__ == '__main__':
    unittest.main()
