# SPDX-License-Identifier: GPL-3.0-or-later
"""Adapter assembling patched qemu-aarch64 + ikernel host-kernel launch commands."""

from __future__ import annotations

from tools.linux_x86.domain.value_objects.host_kernel_launch_configuration import (
    HostKernelLaunchConfiguration,
)
from tools.linux_x86.domain.value_objects.qemu_command_specification import (
    QemuCommandSpecification,
)


class QemuUserHostKernelCommandBuilderAdapter:
    """Implements HostKernelCommandBuilderPort for Linux x86_64 host-kernel execution."""

    def build_command(
        self,
        configuration: HostKernelLaunchConfiguration,
    ) -> QemuCommandSpecification:
        arguments: list[str] = [
            configuration.translator_binary_path,
            "-cpu",
            "max,pauth=off",
            configuration.ikernel_binary_path,
            "--syscall-user-dispatch",
            "--exec-validation-helper",
            configuration.exec_validation_helper_path,
            "--root",
            configuration.guest_root_path,
            "--scratch",
            configuration.scratch_directory_path,
            "--panel-port",
            str(configuration.panel_tcp_port),
            configuration.guest_program_path,
            *configuration.guest_arguments,
        ]
        return QemuCommandSpecification(arguments=tuple(arguments))
