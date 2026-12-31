# SPDX-License-Identifier: GPL-3.0-or-later
"""Bounded HTTP-handler and event-state tests for the optional browser observer."""
import email.message
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("boot60_web_panel", ROOT / "docker/web-panel.py")
panel = importlib.util.module_from_spec(spec)
spec.loader.exec_module(panel)
BrowserObserver = panel.BrowserObserver


class FakeBridge:
    connected = True
    stream_id = "stream-a"
    generation = 7

    def metrics_snapshot(self):
        return {"connected": self.connected, "stream_id": self.stream_id,
                "connection_generation": self.generation}


class BrowserObserverHandlerTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.out = self.root / "cold"
        self.out.mkdir()
        ref_a, ref_b = self.root / "a.jpg", self.root / "b.jpg"
        ref_a.write_bytes(b"\xff\xd8a\xff\xd9")
        ref_b.write_bytes(b"\xff\xd8b\xff\xd9")
        self.observer = BrowserObserver(self.out, ref_a, ref_b, "trial-1", "cold")
        self.bridge = FakeBridge()
        self.handler_type = panel.make_handler(self.bridge, boot60=self.observer)

    def tearDown(self):
        self.temp.cleanup()

    def call(self, method, path, payload=None, allowed=True):
        handler = object.__new__(self.handler_type)
        handler.path = path
        handler.headers = email.message.Message()
        body = b"" if payload is None else json.dumps(payload).encode()
        handler.headers["Content-Length"] = str(len(body))
        handler.headers["Content-Type"] = "application/json"
        handler.rfile = io.BytesIO(body)
        handler.wfile = io.BytesIO()
        response = {}
        handler.send_error = lambda code, message=None: response.update(status=int(code), error=message)
        handler.send_response = lambda code: response.update(status=int(code))
        handler.send_header = lambda *_args: None
        handler.end_headers = lambda: None
        handler._host_access_allowed = lambda _enabled: allowed
        handler._same_origin_ok = lambda: True
        getattr(handler, method)()
        response["body"] = handler.wfile.getvalue()
        return response

    def event(self, name, **extra):
        return self.call("do_POST", "/api/boot60/observation", {
            "event": name, "stream_id": "stream-a", "generation": 7, **extra})

    def test_opt_in_page_and_reference_route(self):
        page = self.call("do_GET", "/")
        self.assertEqual(page["status"], 200)
        self.assertIn(b"/boot60-browser-observer.js", page["body"])
        self.assertIn(b"/stream.mjpg", page["body"])
        script = self.call("do_GET", "/boot60-browser-observer.js")
        self.assertEqual(script["status"], 200)
        self.assertIn(b"drawImage", script["body"])
        ref = self.call("do_GET", "/api/boot60/reference/a")
        self.assertEqual((ref["status"], ref["body"]), (200, b"\xff\xd8a\xff\xd9"))

    def test_default_page_does_not_load_or_serve_observer(self):
        handler_type = panel.make_handler(self.bridge)
        handler = object.__new__(handler_type)
        handler.path = "/"
        handler.headers = email.message.Message()
        handler.wfile = io.BytesIO()
        status = {}
        handler.send_response = lambda code: status.update(code=int(code))
        handler.send_header = lambda *_args: None
        handler.end_headers = lambda: None
        handler._host_access_allowed = lambda _enabled: True
        handler.do_GET()
        self.assertNotIn(b"boot60-browser-observer.js", handler.wfile.getvalue())
        handler.path = "/boot60-browser-observer.js"
        handler.send_error = lambda code, _message=None: status.update(code=int(code))
        handler.do_GET()
        self.assertEqual(status["code"], 404)

    def test_records_host_receipt_with_identity_and_three_event_order(self):
        self.assertEqual(self.event("home_a_stable", score=1.5, stable_ms=1100)["status"], 200)
        click = self.event("trusted_next_click")
        self.assertEqual(click["status"], 200)
        self.assertEqual(json.loads(click["body"])["event"], "trusted_next_click")
        self.assertEqual(self.event("home_b_stable", score=1.2, stable_ms=1200)["status"], 200)
        rows = [json.loads(line) for line in self.observer.output.read_text().splitlines()]
        self.assertEqual([row["event"] for row in rows],
                         ["home_a_stable", "trusted_next_click", "home_b_stable"])
        self.assertTrue(all(row["run_id"] == "trial-1" and row["phase"] == "cold" for row in rows))
        self.assertTrue(all(row["host_received_monotonic_ns"] > 0 for row in rows))
        self.assertIn("no compositor", rows[0]["image_semantics"])

    def test_wrong_order_changed_stream_and_nonlocal_request_are_rejected(self):
        self.assertEqual(self.event("trusted_next_click")["status"], 409)
        self.assertEqual(self.event("home_a_stable", score=1.0, stable_ms=1000)["status"], 200)
        self.bridge.generation = 8
        self.assertEqual(self.event("trusted_next_click")["status"], 409)
        denied = self.call("do_GET", "/api/boot60/reference/a", allowed=False)
        self.assertEqual(denied["status"], 403)
        self.assertEqual(len(self.observer.output.read_text().splitlines()), 1)


if __name__ == "__main__":
    unittest.main()
