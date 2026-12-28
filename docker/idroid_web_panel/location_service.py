# SPDX-License-Identifier: GPL-3.0-or-later
"""Serialize source changes and delivery without publishing superseded fixes."""
import threading
from .location_fix import LocationFix
from .location_source import LocationSource
from .location_sink import LocationSink


class LocationService:
    def __init__(self, source: LocationSource, sink: LocationSink):
        self.source = source
        self.sink = sink
        self.condition = threading.Condition()
        self.mode = "off"
        self.manual = None
        self.generation = 0
        self.state = "off"
        self.delivered = 0
        self.link_connected = False
        self.stopped = False
        self.thread = None

    def start(self):
        if self.thread is not None:
            raise RuntimeError("location service already started")
        self.thread = threading.Thread(target=self._run, name="linux-location", daemon=True)
        self.thread.start()

    def configure(self, mode, fix: LocationFix | None = None):
        if mode not in ("off", "linux", "manual"):
            raise ValueError("location source must be off, linux or manual")
        if mode == "manual" and not isinstance(fix, LocationFix):
            raise ValueError("manual location requires a valid fix")
        with self.condition:
            if self.stopped:
                raise ValueError("location service stopped")
            self.mode, self.manual = mode, fix if mode == "manual" else None
            self.generation += 1
            self.state = "off" if mode == "off" else "waiting"
            self.condition.notify_all()

    def snapshot(self):
        with self.condition:
            return {"source": self.mode, "state": self.state,
                    "link_connected": self.link_connected, "delivered": self.delivered}

    def _run(self):
        previous_generation = -1
        last_fix = None
        try:
            while True:
                with self.condition:
                    if self.stopped:
                        return
                    generation, mode, manual = self.generation, self.mode, self.manual
                if generation != previous_generation:
                    self.source.close()
                    last_fix = None
                    previous_generation = generation
                try:
                    self.sink.prepare()
                    with self.condition:
                        self.link_connected = True
                    fix = self.source.read() if mode == "linux" else manual
                    with self.condition:
                        if generation == self.generation and not self.stopped:
                            if fix is not None and fix != last_fix:
                                self.sink.send(fix)
                                last_fix = fix
                                self.delivered += 1
                            self.state = ("off" if mode == "off" else
                                          "sharing" if fix is not None else "no_fix")
                except (RuntimeError, OSError) as error:
                    with self.condition:
                        if generation == self.generation:
                            if isinstance(error, OSError):
                                self.link_connected = False
                                self.state = "link_unavailable"
                                last_fix = None
                            else:
                                self.state = "source_unavailable"
                with self.condition:
                    if not self.stopped and generation == self.generation:
                        self.condition.wait(timeout=1 if self.state != "source_unavailable" else 5)
        finally:
            self.source.close()
            self.sink.close()

    def close(self):
        with self.condition:
            self.stopped = True
            self.mode, self.manual, self.state = "off", None, "off"
            self.generation += 1
            self.condition.notify_all()
        if self.thread is not None:
            self.thread.join(timeout=15)
            if self.thread.is_alive():
                raise RuntimeError("location source did not stop within its I/O deadline")
