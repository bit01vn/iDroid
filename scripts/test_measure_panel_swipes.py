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

    def frame(self, base):
        self.revision += 1
        return (720, 1096), self.refs[self.scene], measure.parse_identity({'X-Frame-Stream': 'test', 'X-Frame-Revision': str(self.revision), 'X-Frame-Monotonic-Ns': str(time.monotonic_ns())})

    def swipe(self, base, expected):
        self.phases.append(expected)
        self.scene = expected

    def test_scene_validation_and_order(self):
        with patch.object(measure, 'fetch_image', self.frame), \
             patch.object(measure, 'send_swipe', self.swipe), \
             patch.object(measure.urllib.request, 'urlopen', side_effect=OSError('metrics unavailable')):
            result = measure.run('http://localhost', self.refs, (720, 1096), 2)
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
            result = measure.run(f'http://127.0.0.1:{server.server_port}', self.refs, (720, 1096), 2)
            self.assertEqual(len(result['swipes']), 2)
            self.assertEqual([x['x0'] for x in state['requests']], [.82, .18])
        finally:
            server.shutdown()
            thread.join()
            server.server_close()

    def test_rejects_wrong_initial_scene(self):
        self.scene = 1
        with patch.object(measure, 'fetch_image', self.frame), patch.object(measure, 'send_swipe', self.swipe):
            with self.assertRaisesRegex(RuntimeError, 'page 1'):
                measure.run('http://localhost', self.refs, (720, 1096), 2)
        self.assertEqual(self.phases, [])

    def test_failed_input_stops_sequence(self):
        def fail(base, expected):
            raise OSError('offline')
        with patch.object(measure, 'fetch_image', self.frame), patch.object(measure, 'send_swipe', fail), \
             patch.object(measure.urllib.request, 'urlopen', side_effect=OSError('offline')), \
             patch.object(measure.time, 'sleep', return_value=None):
            with patch.object(measure, 'classify', return_value=0):
                result = measure.run('http://localhost', self.refs, (720, 1096), 2)
        self.assertEqual(len(result['swipes']), 1)
        self.assertTrue(result['swipes'][0]['errors'])


if __name__ == '__main__':
    unittest.main()
