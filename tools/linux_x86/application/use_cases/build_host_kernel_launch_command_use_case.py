# SPDX-License-Identifier: GPL-3.0-or-later
"""Use case for building a validated host-kernel translated ikernel launch command."""

from __future__ import annotations

from tools.linux_x86.domain.ports.host_kernel_command_builder_port import (
    HostKernelCommandBuilderPort,
)
from tools.linux_x86.domain.value_objects.host_kernel_launch_configuration import (
    HostKernelLaunchConfiguration,
)
from tools.linux_x86.domain.value_objects.qemu_command_specification import (
    QemuCommandSpecification,
)


class BuildHostKernelLaunchCommandUseCase:
    """Validates HostKernelLaunchConfiguration and delegates argv assembly."""

    def __init__(self, command_builder: HostKernelCommandBuilderPort) -> None:
        self._command_builder = command_builder

    def execute(
        self,
        configuration: HostKernelLaunchConfiguration,
    ) -> QemuCommandSpecification:
        configuration.validate()
        return self._command_builder.build_command(configuration)
