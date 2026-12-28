# SPDX-License-Identifier: GPL-3.0-or-later
"""Validate the normative hostlink.h wire layout and peer checks."""
import os
from pathlib import Path
import struct
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "docker"))
from idroid_web_panel.battery_location_sink import BatteryLocationSink
from idroid_web_panel.location_fix import LocationFix


class BatteryLocationSinkTest(unittest.TestCase):
    def setUp(self):
        self.connection = Mock()
        self.connection.getsockopt.return_value = struct.pack("3i", 100, os.getuid(), os.getgid())
        self.factory = patch("idroid_web_panel.battery_location_sink.socket.socket",
                             return_value=self.connection).start()
        self.addCleanup(patch.stopall)
        self.sink = BatteryLocationSink("/tmp/owned/location.sock")
        self.addCleanup(self.sink.close)

    def test_battery_and_location_records_match_existing_contract(self):
        fix = LocationFix(12.5, -17.25, 7.5, 123456789)
        self.sink.send(fix)
        battery, location = (call.args[0] for call in self.connection.sendall.call_args_list)
        self.assertEqual(len(battery), 40)
        self.assertEqual(struct.unpack("<I9i", battery),
                         (0x54424449, 100, 2, 1, 1, 250, 4200, 500, 5000, 1))
        self.assertEqual(len(location), 48)
        values = struct.unpack("<Iddfffffq", location)
        self.assertEqual(values[:3], (0x434C4449, 12.5, -17.25))
        self.assertNotEqual(values[3], values[3], "unknown altitude must be NaN")
        self.assertEqual(values[4:], (7.5, -1, -1, -1, 123456789))

    def test_different_user_gets_no_location_or_battery_data(self):
        self.connection.getsockopt.return_value = struct.pack("3i", 100, os.getuid() + 1, 1)
        with self.assertRaises(PermissionError):
            self.sink.prepare()
        self.connection.sendall.assert_not_called()
        self.connection.close.assert_called_once()

    def test_failed_write_drops_connection_for_next_attempt(self):
        self.sink.prepare()
        self.connection.sendall.side_effect = [BrokenPipeError(), None, None]
        fix = LocationFix(0, 0, 1, 1)
        with self.assertRaises(BrokenPipeError):
            self.sink.send(fix)
        self.assertIsNone(self.sink.connection)
        self.sink.send(fix)
        self.assertEqual(self.factory.call_count, 2)
