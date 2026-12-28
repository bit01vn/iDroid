# SPDX-License-Identifier: GPL-3.0-or-later
"""Read-only network status is restricted to the local viewer boundary."""
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import importlib.util
import json
from pathlib import Path
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[4]
specification = importlib.util.spec_from_file_location("network_web_panel", ROOT / "docker/web-panel.py")
panel = importlib.util.module_from_spec(specification)
specification.loader.exec_module(panel)


class NetworkHttpTest(unittest.TestCase):
    def setUp(self):
        self.network = SimpleNamespace(read=Mock(return_value={"state": "routed", "transport": "ethernet",
                                        "interface": "eth0", "resolver_configured": True}))
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), panel.make_handler(None, network=self.network))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.stop)

    def stop(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(2)

    def request(self, method="GET", headers=None):
        connection = HTTPConnection("127.0.0.1", self.server.server_port, timeout=3)
        try:
            connection.request(method, "/api/network", "{}" if method == "POST" else None,
                               {"Content-Type": "application/json", **(headers or {})})
            response = connection.getresponse()
            return response.status, response.read()
        finally:
            connection.close()

    def test_local_status_reports_transport_without_claiming_internet(self):
        status, body = self.request()
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["transport"], "ethernet")
        self.assertNotIn("internet_validated", json.loads(body))

    def test_unknown_hosts_and_cross_site_reads_are_denied(self):
        for headers in ({"Host": f"evil.invalid:{self.server.server_port}"}, {"Sec-Fetch-Site": "cross-site"}):
            self.assertEqual(self.request(headers=headers)[0], 403)
        self.network.read.assert_not_called()

    def test_remote_client_address_is_denied(self):
        handler = object.__new__(self.server.RequestHandlerClass)
        handler.client_address = ("192.0.2.99", 12345)
        handler.server = self.server
        handler.headers = {"Host": f"127.0.0.1:{self.server.server_port}"}
        self.assertFalse(handler._host_access_allowed(True))

    def test_default_remote_docker_viewer_does_not_expose_host_network(self):
        self.server.RequestHandlerClass = panel.make_handler(None)
        self.assertEqual(self.request()[0], 403)

    def test_no_network_mutation_endpoint_is_available(self):
        self.assertEqual(self.request("POST")[0], 404)
        self.network.read.assert_not_called()
