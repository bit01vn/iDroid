# SPDX-License-Identifier: GPL-3.0-or-later
"""Narrow domain port for creating a clean-room synthetic arm64 Mach-O smoke rootfs."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol


class SyntheticMachoFixtureWriterPort(Protocol):
    """Writes a minimal firmware-free arm64 Mach-O rootfs for ikernel smoke testing."""

    def write_smoke_root(self, root_directory: Path) -> Path:
        ...
