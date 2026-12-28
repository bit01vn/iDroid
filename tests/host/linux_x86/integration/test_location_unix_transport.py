# SPDX-License-Identifier: GPL-3.0-or-later
"""Real Unix transport and service delivery using original synthetic coordinates."""
from pathlib import Path
import socket
import struct
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "docker"))
from idroid_web_panel.battery_location_sink import BatteryLocationSink
from idroid_web_panel.location_fix import LocationFix
from idroid_web_panel.location_service import LocationService


class LocationUnixTransportTest(unittest.TestCase):
    @staticmethod
    def receive(connection, length):
        result = bytearray()
        while len(result) < length:
            fragment = connection.recv(length - len(result))
            if not fragment:
                raise AssertionError("location stream ended within a record")
            result.extend(fragment)
        return result

    def test_manual_delivery_and_stop_on_real_same_user_unix_stream(self):
        with tempfile.TemporaryDirectory(prefix="idroid-location-") as directory:
            path = Path(directory) / "battery.sock"
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
                server.bind(str(path))
                server.listen(1)
                server.settimeout(3)
                source = SimpleNamespace(read=Mock(return_value=None), close=Mock())
                service = LocationService(source, BatteryLocationSink(path))
                service.start()
                try:
                    connection, _ = server.accept()
                    with connection:
                        connection.settimeout(3)
                        battery = self.receive(connection, 40)
                        self.assertEqual(battery[:4], b"IDBT")
                        measured = time.clock_gettime_ns(time.CLOCK_BOOTTIME)
                        service.configure("manual", LocationFix(0, 0, 10, measured))
                        report = self.receive(connection, 48)
                        self.assertEqual(report[:4], b"IDLC")
                        self.assertEqual(struct.unpack_from("<dd", report, 4), (0, 0))
                        self.assertEqual(struct.unpack_from("<q", report, 40)[0], measured)
                        service.configure("off")
                        connection.settimeout(0.1)
                        with self.assertRaises(TimeoutError):
                            connection.recv(1)
                        source.read.assert_not_called()
                finally:
                    service.close()
