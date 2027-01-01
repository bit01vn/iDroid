# SPDX-License-Identifier: GPL-3.0-or-later
"""Counter replay keeps identities and denominators explicit."""
import unittest
from audit_boot60_windows import summarize_window


def sample(t, usage, throttled=0, path='scope'):
    return dict(sample_start_monotonic_ns=t, whole_run_cgroup=dict(
        path=path, cpu_usage_usec=usage, cpu_throttled_usec=throttled))


class WindowsTest(unittest.TestCase):
    def test_denominators(self):
        r = summarize_window([sample(1_000_000_000, 0), sample(3_000_000_000, 8_000_000)],
                             0, 4_000_000_000)['cpu_usage_usec']
        self.assertEqual(r['coverage_ratio'], .5)
        self.assertEqual(r['per_covered_wall_second'], 4)
        self.assertEqual(r['per_full_window_second'], 2)

    def test_no_bridging(self):
        for rows in ([sample(0,100),sample(1,50)],
                     [sample(0,100),sample(1,None),sample(2,200)],
                     [sample(0,100),sample(1,200,path='other')]):
            self.assertIsNone(summarize_window(rows,0,3)['cpu_usage_usec']['delta_s'])

    def test_independent_counters(self):
        r = summarize_window([sample(0,0,None),sample(2,3,5)],0,2)
        self.assertEqual(r['cpu_usage_usec']['delta_s'], .000003)
        self.assertIsNone(r['cpu_throttled_usec']['delta_s'])

    def test_boundaries(self):
        r = summarize_window([sample(0,0),sample(2,4),sample(4,8)],1,3)
        self.assertIsNone(r['cpu_usage_usec']['delta_s'])

    def test_rejects_malformed_or_boolean_timestamps(self):
        for rows in ([sample(True, 0), sample(2, 1)],
                     [sample(2, 0), sample(2, 1)],
                     [dict(sample(0, 0), sample_end_monotonic_ns=0), sample(2, 1)]):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                summarize_window(rows, 0, 3)

    def test_malformed_cgroup_objects_are_skipped_without_bridging(self):
        rows = [sample(0, 1), {'sample_start_monotonic_ns': 1,
                               'whole_run_cgroup': 'bad'}, sample(2, 3)]
        result = summarize_window(rows, 0, 3)['cpu_usage_usec']
        self.assertIsNone(result['delta_s'])
        self.assertEqual(result['skipped_intervals'], 2)


if __name__ == '__main__':
    unittest.main()
