# SPDX-License-Identifier: GPL-3.0-or-later
"""Browser receipt reporting validates identity and full-start timing."""
import json
import contextlib
import io
from pathlib import Path
import tempfile
import unittest

import report_boot60_browser as browser_report
from report_boot60_browser import phase_row
from validate_async_ui import read_browser_observation


class BrowserReportTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.run = Path(self.tmp.name) / 'run'
        self.phase = self.run / 'cold'
        self.phase.mkdir(parents=True)
        self.result = {'phase': 'cold', 'full_run_start_ns': 100, 'start_ns': 200,
                       'readiness_start_reference': {'kind': 'full_run_start_ns', 'monotonic_ns': 100},
                       'end_ns': 100_000_000_100, 'start_exit': 0, 'stop_exit': 0,
                       'collector_exit': 0, 'host_services_enabled': True, 'soak_completed': True,
                       'host_service_evidence': {role: {'requested': True, 'in_snapshot': True,
                                                      'alive_before_stop': True}
                                                 for role in ('host-network', 'host-audio')}}
        self.events = []
        for name, ts in [('home_a_stable', 1_000_000_100), ('trusted_next_click', 2_000_000_100),
                         ('home_b_stable', 60_000_000_100)]:
            self.events.append({'schema': 'boot60_browser_observation.v1', 'event': name,
                                'run_id': 'run', 'phase': 'cold', 'stream_id': 'stream',
                                'connection_generation': 1, 'host_received_monotonic_ns': ts,
                                'score': None if name == 'trusted_next_click' else 0,
                                'stable_ms': None if name == 'trusted_next_click' else 1000})
        self.write()

    def write(self):
        b = self.events[-1]['host_received_monotonic_ns']
        self.result.update(browser_home_response_ns=b, soak_started_ns=b,
                           soak_ends_at_ns=b + 30_000_000_000, soak_ended_ns=b + 30_000_000_000)
        (self.phase / 'browser-observation.jsonl').write_text(''.join(json.dumps(e) + '\n' for e in self.events))
        self.result['browser_observation'] = read_browser_observation(self.phase, 'run', 'cold')
        (self.phase / 'result.json').write_text(json.dumps(self.result))

    def test_sixty_second_boundary_and_operator_wait(self):
        row = phase_row(self.run, 'cold')
        self.assertEqual((row['valid'], row['within_60s']), ('yes', 'yes'))
        self.assertEqual(row['operator_wait_s'], 1)
        self.events[-1]['host_received_monotonic_ns'] += 1
        self.write()
        self.assertEqual(phase_row(self.run, 'cold')['within_60s'], 'no')

    def test_health_summary_must_match_this_boot_start(self):
        for start, expected in ((200, 'yes'), (201, 'unknown'), (True, 'unknown'), (None, 'unknown')):
            with self.subTest(start=start):
                summary = {'window_monotonic_ns': {'start': start},
                           'whole_run_cgroup_window': {'memory_events_delta': {'max': 0, 'oom': 0, 'oom_kill': 0}}}
                (self.phase / 'metrics.jsonl.summary.json').write_text(json.dumps(summary))
                for name in ('ikernel.log', 'gpu-host.log'):
                    (self.phase / name).write_text('normal session')
                row = phase_row(self.run, 'cold')
                self.assertEqual(row['health'], expected)
                self.assertEqual(row['overall_pass'], 'yes' if expected == 'yes' else 'no')

    def test_primary_is_independent_of_full_interactive_and_health(self):
        self.events[-1]['host_received_monotonic_ns'] += 1
        self.write()
        row = phase_row(self.run, 'cold')
        self.assertEqual((row['home_a_within_60s'], row['within_60s'],
                          row['health'], row['overall_pass']),
                         ('yes', 'no', 'unknown', 'no'))

    def test_missing_services_preserves_timing(self):
        self.result['host_services_enabled'] = False
        self.write()
        row = phase_row(self.run, 'cold')
        self.assertEqual((row['valid'], row['services_alive'], row['home_a_within_60s']),
                         ('no', 'no', 'yes'))

    def test_missing_stale_future_and_wrong_identity(self):
        for mutation in ('missing', 'stale', 'future', 'identity'):
            with self.subTest(mutation=mutation):
                self.setUp()
                if mutation == 'missing':
                    self.result.pop('full_run_start_ns')
                elif mutation == 'stale':
                    self.events[0]['host_received_monotonic_ns'] = 199
                elif mutation == 'future':
                    self.events[-1]['host_received_monotonic_ns'] = self.result['end_ns'] + 1
                else:
                    self.events[1]['stream_id'] = 'different'
                self.write()
                self.assertEqual(phase_row(self.run, 'cold')['valid'], 'no')

    def test_boolean_reference_and_cli_requires_overall_pass(self):
        self.result['readiness_start_reference']['monotonic_ns'] = True
        self.write()
        self.assertEqual(phase_row(self.run, 'cold')['valid'], 'no')
        self.result['readiness_start_reference']['monotonic_ns'] = 100
        self.write()
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(browser_report.main([str(self.run), '--phase', 'cold']), 1)

    def test_mismatched_run_id_is_rejected(self):
        self.result['run_id'] = 'other-run'
        self.write()
        row = phase_row(self.run, 'cold')
        self.assertEqual((row['valid'], row['overall_pass']), ('no', 'no'))
        self.assertIn('run_id', row['reason'])


if __name__ == '__main__':
    unittest.main()
