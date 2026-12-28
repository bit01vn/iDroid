# SPDX-License-Identifier: GPL-3.0-or-later
"""Real HTTP requests cover local-only policy and validated external controls."""
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import importlib.util
import json
from pathlib import Path
import sys
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "docker"))
specification = importlib.util.spec_from_file_location("location_web_panel", ROOT / "docker/web-panel.py")
panel = importlib.util.module_from_spec(specification)
specification.loader.exec_module(panel)


class LocationHttpTest(unittest.TestCase):
    def setUp(self):
        self.location = SimpleNamespace(configure=Mock(), snapshot=Mock(return_value={
            "source": "off", "state": "off", "link_connected": True, "delivered": 0}))
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), panel.make_handler(None, self.location))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.stop)

    def stop(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(2)

    def request(self, method, data=None, headers=None):
        connection = HTTPConnection("127.0.0.1", self.server.server_port, timeout=3)
        try:
            body = json.dumps(data) if data is not None else None
            values = {"Content-Type": "application/json"}
            values.update(headers or {})
            connection.request(method, "/api/location", body, values)
            response = connection.getresponse()
            return response.status, response.read()
        finally:
            connection.close()

    def test_linux_manual_and_stop_are_explicit(self):
        self.assertEqual(self.request("POST", {"source": "linux"})[0], 204)
        self.location.configure.assert_called_with("linux", None)
        self.assertEqual(self.request("POST", {"source": "manual", "latitude": 10,
                                             "longitude": 20, "accuracy": 5})[0], 204)
        mode, fix = self.location.configure.call_args.args
        self.assertEqual((mode, fix.latitude, fix.longitude, fix.accuracy), ("manual", 10, 20, 5))
        self.assertGreater(fix.boottime_ns, 0)
        self.assertEqual(self.request("POST", {"source": "off"})[0], 204)

    def test_invalid_coordinates_and_incomplete_inputs_are_refused(self):
        for data in ({"source": "gps"}, {"source": "manual"},
                     {"source": "linux", "latitude": 0},
                     {"source": "manual", "latitude": True, "longitude": 0, "accuracy": 1},
                     {"source": "manual", "latitude": 91, "longitude": 0, "accuracy": 1}):
            with self.subTest(data=data):
                self.assertEqual(self.request("POST", data)[0], 400)
        self.location.configure.assert_not_called()

    def test_cross_origin_and_dns_rebinding_hosts_are_refused(self):
        for headers in ({"Origin": "http://evil.invalid"},
                        {"Sec-Fetch-Site": "cross-site"},
                        {"Host": f"evil.invalid:{self.server.server_port}"},
                        {"Host": f"localhost.evil.invalid:{self.server.server_port}"}):
            with self.subTest(headers=headers):
                self.assertEqual(self.request("POST", {"source": "linux"}, headers)[0], 403)
        self.location.configure.assert_not_called()

    def test_disabled_host_management_is_denied(self):
        self.server.RequestHandlerClass = panel.make_handler(None)
        for method in ("GET", "POST"):
            self.assertEqual(self.request(method, {"source": "linux"})[0], 403)

    def test_status_does_not_expose_coordinates(self):
        status, body = self.request("GET")
        self.assertEqual(status, 200)
        self.assertNotIn("latitude", json.loads(body))
