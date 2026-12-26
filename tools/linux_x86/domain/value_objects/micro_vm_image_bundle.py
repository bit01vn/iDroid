# SPDX-License-Identifier: GPL-3.0-or-later
"""Immutable image bundle value object enforcing S13 block-backed rootfs requirements."""

from __future__ import annotations

from dataclasses import dataclass

from tools.linux_x86.domain.exceptions.invalid_micro_vm_configuration_exception import (
    InvalidMicroVmConfigurationException,
)


@dataclass(frozen=True)
class MicroVmImageBundle:
    """Holds validated paths for the ARM64 Linux kernel, optional initrd, and block rootfs."""

    kernel_image_path: str
    rootfs_disk_image_path: str
    initrd_image_path: str | None = None
    kernel_cmdline: str = "console=ttyAMA0 root=/dev/vda rw"

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        if not self.kernel_image_path or not self.kernel_image_path.strip():
            raise InvalidMicroVmConfigurationException("kernel_image_path must not be empty.")
        if not self.rootfs_disk_image_path or not self.rootfs_disk_image_path.strip():
            raise InvalidMicroVmConfigurationException(
                "rootfs_disk_image_path must not be empty (block device required by substrate S13)."
            )
        if self.initrd_image_path is not None and not self.initrd_image_path.strip():
            raise InvalidMicroVmConfigurationException(
                "initrd_image_path cannot be blank when provided."
            )
        if not self.kernel_cmdline or not self.kernel_cmdline.strip():
            raise InvalidMicroVmConfigurationException("kernel_cmdline must not be empty.")
