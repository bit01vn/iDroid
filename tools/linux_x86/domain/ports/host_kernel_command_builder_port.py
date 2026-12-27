# SPDX-License-Identifier: GPL-3.0-or-later
"""Narrow domain port for building a host-kernel translated ikernel command."""

from __future__ import annotations

from typing import Protocol

from tools.linux_x86.domain.value_objects.host_kernel_launch_configuration import (
    HostKernelLaunchConfiguration,
)
from tools.linux_x86.domain.value_objects.qemu_command_specification import (
    QemuCommandSpecification,
)


class HostKernelCommandBuilderPort(Protocol):
    """Builds the argv sequence for patched qemu-aarch64 launching ARM64 ikernel."""

    def build_command(
        self,
        configuration: HostKernelLaunchConfiguration,
    ) -> QemuCommandSpecification:
        ...
