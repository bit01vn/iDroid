# SPDX-License-Identifier: GPL-3.0-or-later
"""Untrusted/stale status cannot become a verified Internet claim."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "docker"))
from idroid_web_panel.file_network_status_reader import FileNetworkStatusReader


class FileNetworkStatusReaderTest(unittest.TestCase):
    def test_only_fresh_bounded_known_fields_are_exposed(self):
        with tempfile.TemporaryDirectory() as directory:
            reader = FileNetworkStatusReader(directory, clock=lambda: 100)
            self.assertEqual(reader.read()["state"], "unavailable")
            path = Path(directory) / "linux-network-status.json"
            value = {"state": "routed", "transport": "wifi", "interface": "wlan0",
                     "resolver_configured": True, "published_at": 99, "ssid": "private"}
            path.write_text(json.dumps(value))
            self.assertEqual(reader.read()["transport"], "wifi")
            self.assertNotIn("ssid", reader.read())
            for timestamp in (0, 101, True, float("nan")):
                value["published_at"] = timestamp
                path.write_text(json.dumps(value))
                self.assertEqual(reader.read()["state"], "unavailable")
            for malformed in ("[]", "null", "not json", "x" * 4097):
                path.write_text(malformed)
                self.assertEqual(reader.read()["state"], "unavailable")
