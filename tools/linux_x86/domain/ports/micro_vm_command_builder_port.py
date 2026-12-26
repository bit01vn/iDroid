# SPDX-License-Identifier: GPL-3.0-or-later
"""Narrow domain port for building a QEMU ARM64 MicroVM command specification."""

from __future__ import annotations

from typing import Protocol

from tools.linux_x86.domain.value_objects.micro_vm_image_bundle import MicroVmImageBundle
from tools.linux_x86.domain.value_objects.micro_vm_resource_profile import (
    MicroVmResourceProfile,
)
from tools.linux_x86.domain.value_objects.qemu_command_specification import (
    QemuCommandSpecification,
)


class MicroVmCommandBuilderPort(Protocol):
    """Builds a QemuCommandSpecification from validated domain value objects."""

    def build_command(
        self,
        resource_profile: MicroVmResourceProfile,
        image_bundle: MicroVmImageBundle,
    ) -> QemuCommandSpecification:
        ...
