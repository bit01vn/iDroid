# SPDX-License-Identifier: GPL-3.0-or-later
"""Realistic iproute snapshots, physical transport classification and DNS policy."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "docker"))
from idroid_web_panel.linux_network_source import LinuxNetworkSource


class LinuxNetworkSourceTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)
        device = self.directory / "enp4s0"
        (device / "device").mkdir(parents=True)
        (device / "type").write_text("1\n")
        self.resolver = self.directory / "resolv.conf"
        self.resolver.write_text("nameserver 127.0.0.53\n")
        self.route = {"dev": "enp4s0", "prefsrc": "192.0.2.2", "gateway": "192.0.2.1"}
        # ip -j -4 address omits link_type, including on real Ethernet devices.
        self.link = {"ifname": "enp4s0", "ifindex": 3, "flags": ["UP", "BROADCAST"],
                     "addr_info": [{"family": "inet", "local": "192.0.2.2", "prefixlen": 24}]}
        self.runner = Mock(side_effect=self.run_command)
        self.source = LinuxNetworkSource(self.runner, self.resolver, self.directory)

    def run_command(self, arguments, **options):
        self.assertEqual(options["timeout"], 2)
        value = [self.route] if "route" in arguments else [self.link]
        return SimpleNamespace(returncode=0, stdout=json.dumps(value), stderr="")

    def test_real_ethernet_without_link_type_is_classified_correctly(self):
        snapshot = self.source.read()
        self.assertEqual(snapshot.transport, "ethernet")
        self.assertEqual(snapshot.resolvers, ("127.0.0.53",))
        self.assertEqual(snapshot.interface_index, 3)

    def test_wifi_and_vpn_are_not_reported_as_ethernet(self):
        wireless = self.directory / "enp4s0/wireless"
        wireless.mkdir()
        self.assertEqual(self.source.read().transport, "wifi")
        wireless.rmdir()
        self.link["flags"].append("POINTOPOINT")
        self.assertEqual(self.source.read().transport, "vpn")

    def test_direct_route_does_not_invent_a_gateway(self):
        del self.route["gateway"]
        self.assertIsNone(self.source.read().gateway)

    def test_source_mismatch_is_an_observation_failure(self):
        self.route["prefsrc"] = "198.51.100.1"
        with self.assertRaises(RuntimeError):
            self.source.read()

    def test_unreachable_route_is_offline(self):
        self.runner.side_effect = None
        self.runner.return_value = SimpleNamespace(returncode=2, stdout="",
                                                   stderr="RTNETLINK answers: Network is unreachable")
        self.assertIsNone(self.source.read().address)

    def test_malformed_or_timed_out_responses_are_unavailable(self):
        for failure in (subprocess.TimeoutExpired(["ip"], 2), ValueError("invalid JSON")):
            self.runner.side_effect = failure
            with self.assertRaises(RuntimeError):
                self.source.read()

    def test_no_public_resolver_fallback_is_added(self):
        self.resolver.write_text("nameserver invalid\nsearch example.invalid\n")
        self.assertEqual(self.source.read().resolvers, ())
