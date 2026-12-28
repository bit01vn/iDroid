# SPDX-License-Identifier: GPL-3.0-or-later
"""Persistent connection ownership, freshness and measurement identity."""
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "docker"))
from idroid_web_panel.geoclue_location_source import GeoClueLocationSource


class GeoClueLocationSourceTest(unittest.TestCase):
    def setUp(self):
        self.values = {"Latitude": 10, "Longitude": 20, "Accuracy": 15,
                       "Timestamp": (1000, 0)}
        self.manager = Mock()
        self.manager.GetClient.return_value = "/client"
        self.client = Mock()
        self.client.Get.return_value = "/fix"
        self.location = Mock()
        self.location.GetAll.return_value = self.values
        self.bus = Mock()
        objects = {"/org/freedesktop/GeoClue2/Manager": self.manager,
                   "/client": self.client, "/fix": self.location}
        self.bus.get_object.side_effect = lambda service, path, **options: objects[str(path)]
        self.clock = SimpleNamespace(CLOCK_BOOTTIME=7, time=Mock(return_value=1000),
                                    clock_gettime_ns=Mock(return_value=10**12))
        self.factory = Mock(return_value=self.bus)
        self.source = GeoClueLocationSource(self.factory, self.clock)
        self.addCleanup(self.source.close)

    def test_client_lives_on_same_bus_until_close(self):
        self.assertIsNotNone(self.source.read())
        self.source.read()
        self.factory.assert_called_once()
        self.client.Start.assert_called_once()
        self.bus.close.assert_not_called()
        self.source.close()
        self.client.Stop.assert_called_once()
        self.bus.close.assert_called_once()

    def test_cached_fix_does_not_acquire_a_new_measurement_time(self):
        first = self.source.read()
        self.clock.time.return_value = 1001.0000002
        self.clock.clock_gettime_ns.return_value = 10**12 + 10**9
        self.assertEqual(first, self.source.read())

    def test_old_fix_is_not_refreshed_and_missing_fix_is_not_invented(self):
        for current in (1031, 994):
            self.clock.time.return_value = current
            self.assertIsNone(self.source.read())
        self.client.Get.return_value = "/"
        self.assertIsNone(self.source.read())

    def test_fix_preserves_original_age(self):
        self.clock.time.return_value = 1010
        self.assertEqual(self.source.read().boottime_ns, 990_000_000_000)

    def test_denial_releases_client_without_leaking_raw_error(self):
        self.client.Start.side_effect = RuntimeError("private bus detail")
        with self.assertRaisesRegex(RuntimeError, "unavailable or permission denied"):
            self.source.read()
        self.bus.close.assert_called_once()
        self.assertIsNone(self.source.client)

    def test_invalid_host_fix_is_unavailable(self):
        self.values["Accuracy"] = 0
        with self.assertRaises(RuntimeError):
            self.source.read()
