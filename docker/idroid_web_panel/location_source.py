# SPDX-License-Identifier: GPL-3.0-or-later
"""Application port for an explicitly enabled location source."""
from typing import Protocol
from .location_fix import LocationFix


class LocationSource(Protocol):
    def read(self) -> LocationFix | None:
        """Return a fresh measurement or None; raise RuntimeError if unavailable."""

    def close(self) -> None:
        """Release the location subscription; safe before the first read."""
