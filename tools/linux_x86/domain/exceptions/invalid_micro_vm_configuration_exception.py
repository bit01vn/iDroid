# SPDX-License-Identifier: GPL-3.0-or-later
"""Domain exception raised when a Linux x86_64 MicroVM configuration violates invariants."""

from __future__ import annotations


class InvalidMicroVmConfigurationException(ValueError):
    """Explicit domain failure for invalid MicroVM resource or image configuration."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason
