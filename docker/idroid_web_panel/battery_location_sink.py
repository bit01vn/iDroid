# SPDX-License-Identifier: GPL-3.0-or-later
"""Existing hostlink.h IDBT/IDLC records on the same-user Unix battery stream."""
import os
import socket
import struct
from .location_fix import LocationFix


class BatteryLocationSink:
    def __init__(self, path):
        self.path = str(path)
        self.connection = None

    def prepare(self):
        if self.connection is not None:
            return
        connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        connection.settimeout(0.5)
        try:
            connection.connect(self.path)
            _, user_identifier, _ = struct.unpack(
                "3i", connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
            if user_identifier != os.getuid():
                raise PermissionError("location link is not owned by the current user")
            # Match battery::default_ac_charging_report(), not host battery telemetry.
            connection.sendall(struct.pack("<I9i", 0x54424449,
                                           100, 2, 1, 1, 250, 4200, 500, 5000, 1))
            self.connection = connection
        except OSError:
            connection.close()
            raise

    def send(self, fix: LocationFix):
        try:
            self.prepare()
            self.connection.sendall(struct.pack("<Iddfffffq", 0x434C4449,
                fix.latitude, fix.longitude, float("nan"), fix.accuracy,
                -1, -1, -1, fix.boottime_ns))
        except OSError:
            self.close()
            raise

    def close(self):
        if self.connection is not None:
            self.connection.close()
            self.connection = None
