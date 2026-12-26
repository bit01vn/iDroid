# SPDX-License-Identifier: GPL-3.0-or-later
"""Immutable resource profile value object for the ARM64 Linux MicroVM."""

from __future__ import annotations

from dataclasses import dataclass

from tools.linux_x86.domain.exceptions.invalid_micro_vm_configuration_exception import (
    InvalidMicroVmConfigurationException,
)


@dataclass(frozen=True)
class MicroVmResourceProfile:
    """Enforces CPU, memory, and non-colliding TCP port invariants for QEMU ARM64."""

    cpu_count: int
    memory_megabytes: int
    qemu_cpu_model: str
    panel_tcp_port: int
    audio_tcp_port: int
    gpu_tcp_port: int

    MINIMUM_CPU_COUNT: int = 1
    MAXIMUM_CPU_COUNT: int = 64
    MINIMUM_MEMORY_MEGABYTES: int = 2048
    MINIMUM_UNPRIVILEGED_PORT: int = 1024
    MAXIMUM_PORT: int = 65535

    def __post_init__(self) -> None:
        self.validate()

    @classmethod
    def create_default(cls) -> MicroVmResourceProfile:
        return cls(
            cpu_count=4,
            memory_megabytes=6144,
            qemu_cpu_model="max,pauth-impdef=on",
            panel_tcp_port=27042,
            audio_tcp_port=27043,
            gpu_tcp_port=27044,
        )

    def validate(self) -> None:
        if not (self.MINIMUM_CPU_COUNT <= self.cpu_count <= self.MAXIMUM_CPU_COUNT):
            raise InvalidMicroVmConfigurationException(
                f"cpu_count must be between {self.MINIMUM_CPU_COUNT} and {self.MAXIMUM_CPU_COUNT}, "
                f"got {self.cpu_count}."
            )
        if self.memory_megabytes < self.MINIMUM_MEMORY_MEGABYTES:
            raise InvalidMicroVmConfigurationException(
                f"memory_megabytes must be at least {self.MINIMUM_MEMORY_MEGABYTES} MiB, "
                f"got {self.memory_megabytes}."
            )
        if not self.qemu_cpu_model or not self.qemu_cpu_model.strip():
            raise InvalidMicroVmConfigurationException("qemu_cpu_model must not be empty.")

        ports = (self.panel_tcp_port, self.audio_tcp_port, self.gpu_tcp_port)
        for port in ports:
            if not (self.MINIMUM_UNPRIVILEGED_PORT <= port <= self.MAXIMUM_PORT):
                raise InvalidMicroVmConfigurationException(
                    f"TCP port {port} must be in [{self.MINIMUM_UNPRIVILEGED_PORT}, {self.MAXIMUM_PORT}]."
                )
        if len(set(ports)) != len(ports):
            raise InvalidMicroVmConfigurationException(
                f"TCP ports for panel/audio/GPU must be distinct, got {ports}."
            )
