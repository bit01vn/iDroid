# SPDX-License-Identifier: GPL-3.0-or-later
"""Browser receipt reporting validates identity and full-start timing."""
import json
from pathlib import Path
import tempfile
import unittest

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


if __name__ == '__main__':
    unittest.main()
