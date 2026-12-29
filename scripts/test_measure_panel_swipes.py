#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Firmware-free checks for swipe scene validation and input ordering."""
import io
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import unittest
from unittest.mock import patch
from PIL import Image
import measure_panel_swipes as measure


class SwipeTest(unittest.TestCase):
    def test_frame_published_before_dispatch_is_not_response(self):
        identity = measure.parse_identity({'X-Frame-Stream': 'a', 'X-Frame-Revision': '2',
                                           'X-Frame-Monotonic-Ns': '99'})
        self.assertTrue(measure.published_before_dispatch(identity, 100))
        self.assertFalse(measure.published_before_dispatch(identity, 99))
        self.assertFalse(measure.published_before_dispatch(None, 100))

    def setUp(self):
        self.refs = [Image.new('RGB', (96, 32), color) for color in ('black', 'white')]
        self.scene = 0
        self.phases = []
        self.revision = 0

    def frame(self, base, timeout=4):
        self.revision += 1
        return (720, 1096), self.refs[self.scene], measure.parse_identity({'X-Frame-Stream': 'test', 'X-Frame-Revision': str(self.revision), 'X-Frame-Monotonic-Ns': str(time.monotonic_ns())})

    def swipe(self, base, expected, timeout=8):
        self.phases.append(expected)
        self.scene = expected

    def test_scene_validation_and_order(self):
        with patch.object(measure, 'fetch_image', self.frame), \
             patch.object(measure, 'send_swipe', self.swipe), \
             patch.object(measure.urllib.request, 'urlopen', side_effect=OSError('metrics unavailable')):
            result = measure.run('http://localhost', self.refs, (720, 1096), 2, trial_budget_s=.6)
        self.assertEqual(self.phases, [1, 0])
        self.assertEqual([r['expected_page'] for r in result['swipes']], [2, 1])
        self.assertTrue(all(r['scene_ready_server_s'] is not None for r in result['swipes']))
        self.assertFalse(result['metrics_available'])
        self.assertTrue(result['metrics_errors'])

    def test_real_http_orders_two_swipes(self):
        frames = []
        for color in ('black', 'white'):
            buffer = io.BytesIO()
            Image.new('RGB', (720, 1096), color).save(buffer, format='JPEG')
            frames.append(buffer.getvalue())
        state = {'page': 0, 'requests': [], 'revision': 0}
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass
            def do_GET(self):
                body = (frames[state['page']] if self.path == '/frame.jpg' else
                        json.dumps({'recent_frames': []}).encode())
                self.send_response(200)
                if self.path == '/frame.jpg':
                    state['revision'] += 1
                    self.send_header('X-Frame-Stream', 'test')
                    self.send_header('X-Frame-Revision', str(state['revision']))
                    self.send_header('X-Frame-Monotonic-Ns', str(time.monotonic_ns()))
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                state['requests'].append(body)
                state['page'] = 1 if body['x0'] > body['x1'] else 0
                self.send_response(204)
                self.send_header('Content-Length', '0')
                self.end_headers()
        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            result = measure.run(f'http://127.0.0.1:{server.server_port}', self.refs, (720, 1096), 2, trial_budget_s=.6)
            self.assertEqual(len(result['swipes']), 2)
            self.assertEqual([x['x0'] for x in state['requests']], [.82, .18])
        finally:
            server.shutdown()
            thread.join()
            server.server_close()

    def test_observes_transition_during_blocking_post(self):
        observed = threading.Event()
        def frame(base, timeout=4):
            result = self.frame(base, timeout)
            if self.scene == 1:
                observed.set()
            return result
        def swipe(base, expected, timeout=8):
            self.scene = expected
            self.assertTrue(observed.wait(1))
            time.sleep(.25)
        with patch.object(measure, 'fetch_image', frame), \
             patch.object(measure, 'send_swipe', swipe), \
             patch.object(measure.urllib.request, 'urlopen', side_effect=OSError('offline')):
            result = measure.run('http://localhost', self.refs, (720, 1096), 1, trial_budget_s=2)
        trial = result['swipes'][0]
        self.assertTrue(trial['action_success'])
        self.assertIsNotNone(trial['scene_ready_server_s'])
        self.assertLess(trial['dispatch_ns'] + int(trial['first_changed_server_s'] * 1e9), trial['action_completed_ns'])
        self.assertGreaterEqual(trial['dispatch_ns'] + int(trial['scene_tentative_server_s'] * 1e9), trial['action_completed_ns'])
        self.assertEqual(result['schema_version'], 4)

    def test_target_during_post_then_wrong_final_is_rejected(self):
        seen = threading.Event()
        def frame(base, timeout=4):
            result = self.frame(base, timeout)
            if self.scene == 1:
                seen.set()
            return result
        def swipe(base, expected, timeout=8):
            self.scene = 1
            self.assertTrue(seen.wait(.4))
            time.sleep(.12)
            self.scene = 0
        with patch.object(measure, 'fetch_image', frame), \
             patch.object(measure, 'send_swipe', swipe), \
             patch.object(measure.urllib.request, 'urlopen', side_effect=OSError('offline')):
            result = measure.run('http://localhost', self.refs, (720, 1096), 1, trial_budget_s=.7)
        trial = result['swipes'][0]
        self.assertIsNotNone(trial['first_changed_server_s'])
        self.assertIsNone(trial['scene_tentative_server_s'])
        self.assertIsNone(trial['scene_ready_server_s'])
        self.assertEqual(trial['outcome'], 'scene_not_confirmed')

    def test_transient_after_action_is_invalidated_by_wrong_final(self):
        reads = 0
        def frame(base, timeout=4):
            nonlocal reads
            result = self.frame(base, timeout)
            if self.scene == 1:
                reads += 1
                if reads == 3:
                    self.scene = 0
            return result
        with patch.object(measure, 'fetch_image', frame), \
             patch.object(measure, 'send_swipe', self.swipe), \
             patch.object(measure.urllib.request, 'urlopen', side_effect=OSError('offline')):
            result = measure.run('http://localhost', self.refs, (720, 1096), 1, trial_budget_s=.8)
        trial = result['swipes'][0]
        self.assertIsNotNone(trial['scene_tentative_server_s'])
        self.assertIsNone(trial['scene_ready_server_s'])
        self.assertEqual(trial['outcome'], 'scene_not_confirmed')

    def test_stale_publications_cannot_confirm(self):
        old = time.monotonic_ns()
        def frame(base, timeout=4):
            self.revision += 1
            identity = measure.parse_identity({'X-Frame-Stream': 'test', 'X-Frame-Revision': str(self.revision),
                                               'X-Frame-Monotonic-Ns': str(old)})
            return (720, 1096), self.refs[self.scene], identity
        with patch.object(measure, 'fetch_image', frame), \
             patch.object(measure, 'send_swipe', self.swipe), \
             patch.object(measure.urllib.request, 'urlopen', side_effect=OSError('offline')):
            result = measure.run('http://localhost', self.refs, (720, 1096), 1, trial_budget_s=.5)
        self.assertIsNone(result['swipes'][0]['scene_tentative_server_s'])
        self.assertEqual(result['swipes'][0]['outcome'], 'terminal_observation_missing')

    def test_blocked_terminal_read_cannot_preserve_tentative_confirmation(self):
        release = threading.Event()
        reads = 0
        def frame(base, timeout=4):
            nonlocal reads
            reads += 1
            if reads > 4:
                release.wait(2)
            return self.frame(base, timeout)
        try:
            with patch.object(measure, 'fetch_image', frame), \
                 patch.object(measure, 'send_swipe', self.swipe), \
                 patch.object(measure.urllib.request, 'urlopen', side_effect=OSError('offline')):
                result = measure.run('http://localhost', self.refs, (720, 1096), 1, trial_budget_s=.8)
            trial = result['swipes'][0]
            self.assertIsNotNone(trial['scene_tentative_server_s'])
            self.assertTrue(trial['terminal_observation_missing'])
            self.assertIsNone(trial['scene_ready_server_s'])
            self.assertNotEqual(trial['outcome'], 'confirmed')
        finally:
            release.set()

    def test_timed_out_input_stops_sequence(self):
        release = threading.Event()
        calls = []
        def swipe(base, expected, timeout=8):
            calls.append(expected)
            release.wait(2)
        try:
            with patch.object(measure, 'fetch_image', self.frame), \
                 patch.object(measure, 'send_swipe', swipe), \
                 patch.object(measure.urllib.request, 'urlopen', side_effect=OSError('offline')):
                started = time.monotonic()
                result = measure.run('http://localhost', self.refs, (720, 1096), 2, trial_budget_s=.15)
                self.assertLess(time.monotonic() - started, .8)
            self.assertEqual(calls, [1])
            self.assertEqual(len(result['swipes']), 1)
            self.assertIsNone(result['swipes'][0]['action_completed_ns'])
            self.assertTrue(any('uncertain' in error for error in result['swipes'][0]['errors']))
        finally:
            release.set()

    def test_late_frame_cannot_confirm_or_start_next_action(self):
        release = threading.Event()
        reads = 0
        def frame(base, timeout=4):
            nonlocal reads
            reads += 1
            if reads > 1:
                release.wait(2)
                self.scene = 1
            return self.frame(base, timeout)
        try:
            with patch.object(measure, 'fetch_image', frame), \
                 patch.object(measure, 'send_swipe', self.swipe), \
                 patch.object(measure.urllib.request, 'urlopen', side_effect=OSError('offline')):
                result = measure.run('http://localhost', self.refs, (720, 1096), 2, trial_budget_s=.15)
            self.assertEqual(self.phases, [1])
            self.assertEqual(len(result['swipes']), 1)
            self.assertIsNone(result['swipes'][0]['scene_ready_server_s'])
            self.assertEqual(result['swipes'][0]['outcome'], 'observation_timeout')
        finally:
            release.set()

    def test_start_from_second_page_uses_reverse_gesture(self):
        self.scene = 1
        with patch.object(measure, 'fetch_image', self.frame), \
             patch.object(measure, 'send_swipe', self.swipe), \
             patch.object(measure.urllib.request, 'urlopen', side_effect=OSError('offline')):
            result = measure.run('http://localhost', self.refs, (720, 1096), 1,
                                 trial_budget_s=.5, start_page=1)
        self.assertEqual(self.phases, [0])
        self.assertEqual(result['swipes'][0]['outcome'], 'confirmed')
        self.assertEqual(result['swipes'][0]['gesture'], measure.home_swipe(False))

    def test_rejects_wrong_initial_scene(self):
        self.scene = 1
        with patch.object(measure, 'fetch_image', self.frame), patch.object(measure, 'send_swipe', self.swipe):
            result = measure.run('http://localhost', self.refs, (720, 1096), 2, trial_budget_s=.6)
        self.assertEqual(result['swipes'][0]['outcome'], 'invalid_start')
        self.assertEqual(self.phases, [])

    def test_records_each_attempt_before_next_input(self):
        records = []
        def swipe(base, expected, timeout=8):
            self.assertEqual(len(records), len(self.phases))
            self.swipe(base, expected, timeout)
        with patch.object(measure, 'fetch_image', self.frame), \
             patch.object(measure, 'send_swipe', swipe), \
             patch.object(measure.urllib.request, 'urlopen', side_effect=OSError('offline')):
            result = measure.run('http://localhost', self.refs, (720, 1096), 2, trial_budget_s=.6,
                                 record_attempt=lambda trial: records.append(dict(trial)))
        self.assertEqual(len(records), 2)
        self.assertEqual([r['outcome'] for r in records], ['confirmed', 'confirmed'])
        self.assertTrue(all(not r['interactive_verified'] for r in records))
        self.assertEqual(result['swipes'], records)

    def test_intent_is_persisted_before_dispatch_and_failure_prevents_input(self):
        intents = []
        def fail_intent(intent):
            intents.append(intent)
            raise OSError('disk full')
        with patch.object(measure, 'fetch_image', self.frame), \
             patch.object(measure, 'send_swipe', self.swipe), \
             patch.object(measure.urllib.request, 'urlopen', side_effect=OSError('offline')):
            with self.assertRaisesRegex(OSError, 'disk full'):
                measure.run('http://localhost', self.refs, (720, 1096), 2, record_intent=fail_intent)
        self.assertEqual(len(intents), 1)
        self.assertEqual(self.phases, [])

    def test_journal_failure_prevents_next_input(self):
        def fail_record(_):
            raise OSError('disk full')
        with patch.object(measure, 'fetch_image', self.frame), \
             patch.object(measure, 'send_swipe', self.swipe), \
             patch.object(measure.urllib.request, 'urlopen', side_effect=OSError('offline')):
            with self.assertRaisesRegex(OSError, 'disk full'):
                measure.run('http://localhost', self.refs, (720, 1096), 2, trial_budget_s=.6, record_attempt=fail_record)
        self.assertEqual(self.phases, [1])

    def test_failed_input_stops_sequence(self):
        def fail(base, expected, timeout=8):
            raise OSError('offline')
        with patch.object(measure, 'fetch_image', self.frame), patch.object(measure, 'send_swipe', fail), \
             patch.object(measure.urllib.request, 'urlopen', side_effect=OSError('offline')), \
             patch.object(measure.time, 'sleep', return_value=None):
            with patch.object(measure, 'classify', return_value=0):
                result = measure.run('http://localhost', self.refs, (720, 1096), 2, trial_budget_s=.6)
        self.assertEqual(len(result['swipes']), 1)
        self.assertTrue(result['swipes'][0]['errors'])


if __name__ == '__main__':
    unittest.main()
