# SPDX-License-Identifier: GPL-3.0-or-later
"""Refresh underlay observations through injected source/publication ports."""
from .network_snapshot import NetworkSnapshot
from .network_source import NetworkSource
from .network_snapshot_sink import NetworkSnapshotSink


class NetworkService:
    def __init__(self, source: NetworkSource, sink: NetworkSnapshotSink):
        self.source = source
        self.sink = sink

    def refresh(self):
        try:
            snapshot = self.source.read()
            state = "routed" if snapshot.address is not None else "offline"
        except (OSError, RuntimeError):
            snapshot, state = NetworkSnapshot(), "unavailable"
        self.sink.publish(snapshot, state)

    def run(self, stopped):
        try:
            while not stopped.is_set():
                self.refresh()
                stopped.wait(2)
        finally:
            self.sink.close()
