# SPDX-License-Identifier: GPL-3.0-or-later
"""GeoClue adapter. A client belongs to one persistent private D-Bus connection."""
import importlib
import time
from .location_fix import LocationFix


class GeoClueLocationSource:
    SERVICE = "org.freedesktop.GeoClue2"
    CLIENT = SERVICE + ".Client"
    PROPERTIES = "org.freedesktop.DBus.Properties"

    def __init__(self, bus_factory=None, clock=time):
        self.bus_factory = bus_factory
        self.clock = clock
        self.bus = None
        self.client = None
        self.measurement = None

    def _start(self):
        module = importlib.import_module("dbus") if self.bus_factory is None else None
        self.bus = self.bus_factory() if self.bus_factory else module.SystemBus(private=True)
        manager = self.bus.get_object(self.SERVICE, "/org/freedesktop/GeoClue2/Manager", introspect=False)
        path = manager.GetClient(dbus_interface=self.SERVICE + ".Manager", timeout=2)
        self.client = self.bus.get_object(self.SERVICE, path, introspect=False)
        self.client.Set(self.CLIENT, "DesktopId", "idroid-linux",
                        dbus_interface=self.PROPERTIES, signature="ssv", timeout=2)
        accuracy = module.UInt32(4) if module is not None else 4
        self.client.Set(self.CLIENT, "RequestedAccuracyLevel", accuracy,
                        dbus_interface=self.PROPERTIES, signature="ssv", timeout=2)
        self.client.Start(dbus_interface=self.CLIENT, timeout=2)

    def read(self):
        try:
            if self.client is None:
                self._start()
            path = str(self.client.Get(self.CLIENT, "Location",
                                      dbus_interface=self.PROPERTIES, timeout=2))
            if path == "/":
                return None
            location = self.bus.get_object(self.SERVICE, path, introspect=False)
            values = location.GetAll(self.SERVICE + ".Location",
                                     dbus_interface=self.PROPERTIES, timeout=2)
            seconds, microseconds = values["Timestamp"]
            measured = float(seconds) + float(microseconds) / 1_000_000
            age = self.clock.time() - measured
            if not -5 <= age <= 30:
                return None
            # A small negative wall-clock skew is clamped, never reported as a future fix.
            timestamp = self.clock.clock_gettime_ns(self.clock.CLOCK_BOOTTIME)
            timestamp -= int(max(0, age) * 1_000_000_000)
            fix = LocationFix(float(values["Latitude"]), float(values["Longitude"]),
                              float(values["Accuracy"]), timestamp)
            identity = (int(seconds), int(microseconds), fix.latitude, fix.longitude, fix.accuracy)
            if self.measurement is None or self.measurement[0] != identity:
                self.measurement = (identity, fix)
            return self.measurement[1]
        except Exception as error:
            self.close()
            raise RuntimeError("Linux location unavailable or permission denied") from error

    def close(self):
        try:
            if self.client is not None:
                self.client.Stop(dbus_interface=self.CLIENT, timeout=2)
        except Exception:
            # A disconnected bus already releases its owned client.
            self.client = None
        finally:
            self.client = None
            self.measurement = None
            if self.bus is not None:
                self.bus.close()
                self.bus = None
