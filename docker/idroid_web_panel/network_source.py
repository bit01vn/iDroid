# SPDX-License-Identifier: GPL-3.0-or-later
"""Port for an effective underlay snapshot without changing host networking."""
from typing import Protocol
from .network_snapshot import NetworkSnapshot


class NetworkSource(Protocol):
    def read(self) -> NetworkSnapshot:
        """Return the effective route or an empty snapshot; raise on observation failure."""
