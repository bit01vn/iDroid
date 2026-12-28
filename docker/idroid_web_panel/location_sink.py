# SPDX-License-Identifier: GPL-3.0-or-later
"""Application port for the existing guest location link."""
from typing import Protocol
from .location_fix import LocationFix


class LocationSink(Protocol):
    def prepare(self) -> None:
        """Establish the link and its required initial non-location report."""

    def send(self, fix: LocationFix) -> None:
        """Deliver the original measurement or raise OSError."""

    def close(self) -> None:
        """Close the transport, allowing a later prepare to reconnect."""
