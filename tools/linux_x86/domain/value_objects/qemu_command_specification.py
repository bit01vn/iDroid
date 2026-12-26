# SPDX-License-Identifier: GPL-3.0-or-later
"""Immutable QEMU command-line specification value object."""

from __future__ import annotations

import shlex
from dataclasses import dataclass


@dataclass(frozen=True)
class QemuCommandSpecification:
    """Encapsulates the validated argv sequence for launching qemu-system-aarch64."""

    arguments: tuple[str, ...]

    def to_shell_command(self) -> str:
        return " ".join(shlex.quote(argument) for argument in self.arguments)
