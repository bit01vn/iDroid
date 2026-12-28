# SPDX-License-Identifier: GPL-3.0-or-later
"""Port for route/DNS publication, independent of the Linux file implementation."""
from typing import Protocol
from .network_snapshot import NetworkSnapshot


class NetworkSnapshotSink(Protocol):
    def publish(self, snapshot: NetworkSnapshot, state: str) -> None:
        """Publish a complete routed/offline/unavailable observation."""

    def close(self) -> None:
        """Withdraw this publisher's snapshots and release its ownership lease."""
