# SPDX-License-Identifier: GPL-3.0-or-later
"""Immutable configuration for launching ikernel directly on the Linux x86_64 host kernel."""

from __future__ import annotations

from dataclasses import dataclass

from tools.linux_x86.domain.exceptions.invalid_micro_vm_configuration_exception import (
    InvalidMicroVmConfigurationException,
)


@dataclass(frozen=True)
class HostKernelLaunchConfiguration:
    """Enforces invariants for running ARM64 ikernel under patched qemu-aarch64 on Linux x86_64."""

    translator_binary_path: str
    ikernel_binary_path: str
    exec_validation_helper_path: str
    guest_root_path: str
    scratch_directory_path: str
    guest_program_path: str = "/sbin/launchd"
    panel_tcp_port: int = 27042
    guest_arguments: tuple[str, ...] = ()

    MINIMUM_UNPRIVILEGED_PORT: int = 1024
    MAXIMUM_PORT: int = 65535

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        required_fields = (
            ("translator_binary_path", self.translator_binary_path),
            ("ikernel_binary_path", self.ikernel_binary_path),
            ("exec_validation_helper_path", self.exec_validation_helper_path),
            ("guest_root_path", self.guest_root_path),
            ("scratch_directory_path", self.scratch_directory_path),
            ("guest_program_path", self.guest_program_path),
        )
        for field_name, value in required_fields:
            if not value or not value.strip():
                raise InvalidMicroVmConfigurationException(f"{field_name} must not be empty.")
        if not self.exec_validation_helper_path.startswith("/"):
            raise InvalidMicroVmConfigurationException(
                "exec_validation_helper_path must be an absolute Linux path."
            )
        if not self.guest_program_path.startswith("/"):
            raise InvalidMicroVmConfigurationException(
                "guest_program_path must be an absolute guest path."
            )
        if self.panel_tcp_port != 0 and not (
            self.MINIMUM_UNPRIVILEGED_PORT <= self.panel_tcp_port <= self.MAXIMUM_PORT
        ):
            raise InvalidMicroVmConfigurationException(
                f"panel_tcp_port must be 0 or in [{self.MINIMUM_UNPRIVILEGED_PORT}, "
                f"{self.MAXIMUM_PORT}], got {self.panel_tcp_port}."
            )
