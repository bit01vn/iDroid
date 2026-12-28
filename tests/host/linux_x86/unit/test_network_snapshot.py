# SPDX-License-Identifier: GPL-3.0-or-later
"""Domain invariants for effective network metadata."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "docker"))
from idroid_web_panel.network_snapshot import NetworkSnapshot


class NetworkSnapshotTest(unittest.TestCase):
    def test_offline_cannot_retain_old_dns_or_route(self):
        self.assertIsNone(NetworkSnapshot().address)
        for values in ({"resolvers": ("127.0.0.53",)}, {"interface": "eth0"}, {"gateway": "192.0.2.1"}):
            with self.assertRaises(ValueError):
                NetworkSnapshot(**values)

    def test_valid_route_and_stub_resolver(self):
        snapshot = NetworkSnapshot("192.0.2.2", 24, None, "eth0", 3, "ethernet", ("127.0.0.53",))
        self.assertEqual(snapshot.transport, "ethernet")

    def test_rejects_invalid_route_fields(self):
        for changes in ({"address": True}, {"address": "::1"}, {"prefix": True},
                        {"interface_index": 2**24}, {"address": "127.0.0.1"},
                        {"resolvers": ["127.0.0.53"]}, {"transport": "imaginary"}):
            values = dict(address="192.0.2.2", prefix=24, interface="eth0", interface_index=3, transport="ethernet")
            values.update(changes)
            with self.subTest(changes=changes):
                with self.assertRaises(ValueError):
                    NetworkSnapshot(**values)
