# SPDX-License-Identifier: GPL-3.0-or-later
"""Refresh policies use injected ports and never manipulate host connections."""
from pathlib import Path
import sys
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "docker"))
from idroid_web_panel.network_snapshot import NetworkSnapshot
from idroid_web_panel.network_service import NetworkService


class NetworkServiceTest(unittest.TestCase):
    def test_ethernet_and_wifi_share_the_same_publication_path(self):
        for transport in ("ethernet", "wifi", "vpn"):
            snapshot = NetworkSnapshot("192.0.2.2", 24, None, "net0", 3, transport)
            sink = SimpleNamespace(publish=Mock(), close=Mock())
            NetworkService(SimpleNamespace(read=lambda: snapshot), sink).refresh()
            sink.publish.assert_called_once_with(snapshot, "routed")

    def test_offline_and_observation_failure_are_distinct(self):
        source = SimpleNamespace(read=Mock(return_value=NetworkSnapshot()))
        sink = SimpleNamespace(publish=Mock(), close=Mock())
        service = NetworkService(source, sink)
        service.refresh()
        sink.publish.assert_called_with(NetworkSnapshot(), "offline")
        source.read.side_effect = RuntimeError("source unavailable")
        service.refresh()
        sink.publish.assert_called_with(NetworkSnapshot(), "unavailable")

    def test_stop_closes_publication(self):
        stopped = threading.Event()
        sink = SimpleNamespace(publish=Mock(side_effect=lambda *args: stopped.set()), close=Mock())
        NetworkService(SimpleNamespace(read=NetworkSnapshot), sink).run(stopped)
        sink.close.assert_called_once()
