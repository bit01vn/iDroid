# SPDX-License-Identifier: GPL-3.0-or-later
"""Stop and source-switch races use deterministic blocked reads, not guest input."""
from pathlib import Path
import sys
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "docker"))
from idroid_web_panel.location_fix import LocationFix
from idroid_web_panel.location_service import LocationService


class LocationServiceTest(unittest.TestCase):
    def setUp(self):
        self.source = SimpleNamespace(read=Mock(return_value=None), close=Mock())
        self.sink = SimpleNamespace(prepare=Mock(), send=Mock(), close=Mock())
        self.service = LocationService(self.source, self.sink)
        self.fix = LocationFix(10, 20, 5, 10**12)
        self.service.start()
        self.addCleanup(self.service.close)

    def wait_for(self, predicate):
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            if predicate():
                return
            time.sleep(0.005)
        self.fail(f"condition not reached; state={self.service.snapshot()}")

    def test_starts_off_and_never_reads_linux_implicitly(self):
        self.wait_for(lambda: self.sink.prepare.called)
        self.source.read.assert_not_called()
        self.assertEqual(self.service.snapshot()["source"], "off")

    def test_manual_fix_does_not_read_linux(self):
        self.service.configure("manual", self.fix)
        self.wait_for(lambda: self.service.snapshot()["state"] == "sharing")
        self.sink.send.assert_called_once_with(self.fix)
        self.source.read.assert_not_called()
        self.assertNotIn("latitude", self.service.snapshot())

    def test_stop_discards_inflight_linux_result(self):
        entered, release = threading.Event(), threading.Event()
        def read():
            entered.set()
            release.wait(3)
            return self.fix
        self.source.read.side_effect = read
        self.service.configure("linux")
        self.assertTrue(entered.wait(2))
        self.service.configure("off")
        release.set()
        self.wait_for(lambda: self.source.close.call_count >= 3)
        self.sink.send.assert_not_called()
        self.assertEqual(self.service.snapshot()["state"], "off")

    def test_manual_override_discards_inflight_linux_result(self):
        entered, release = threading.Event(), threading.Event()
        def read():
            entered.set()
            release.wait(3)
            return self.fix
        self.source.read.side_effect = read
        self.service.configure("linux")
        self.assertTrue(entered.wait(2))
        manual = LocationFix(30, 40, 10, 10**12 + 1)
        self.service.configure("manual", manual)
        release.set()
        self.wait_for(lambda: self.service.snapshot()["state"] == "sharing")
        self.sink.send.assert_called_once_with(manual)

    def test_no_fix_and_denial_have_separate_states(self):
        self.service.configure("linux")
        self.wait_for(lambda: self.service.snapshot()["state"] == "no_fix")
        self.source.read.side_effect = RuntimeError("denied")
        self.service.configure("linux")
        self.wait_for(lambda: self.service.snapshot()["state"] == "source_unavailable")
        self.sink.send.assert_not_called()

    def test_send_failure_retries_the_same_original_fix(self):
        self.sink.send.side_effect = [OSError("closed"), None]
        self.service.configure("manual", self.fix)
        self.wait_for(lambda: self.service.snapshot()["state"] == "sharing")
        self.assertEqual(self.sink.send.call_count, 2)
        self.assertEqual(self.service.snapshot()["delivered"], 1)
        self.assertTrue(all(call.args == (self.fix,) for call in self.sink.send.call_args_list))

    def test_configuration_rejects_unknown_and_incomplete_sources(self):
        for mode, fix in (("gps", None), ("manual", None), (True, None)):
            with self.assertRaises(ValueError):
                self.service.configure(mode, fix)
