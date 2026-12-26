# SPDX-License-Identifier: GPL-3.0-or-later
"""Use case for building a validated QEMU ARM64 MicroVM launch command."""

from __future__ import annotations

from tools.linux_x86.domain.ports.micro_vm_command_builder_port import (
    MicroVmCommandBuilderPort,
)
from tools.linux_x86.domain.value_objects.micro_vm_image_bundle import MicroVmImageBundle
from tools.linux_x86.domain.value_objects.micro_vm_resource_profile import (
    MicroVmResourceProfile,
)
from tools.linux_x86.domain.value_objects.qemu_command_specification import (
    QemuCommandSpecification,
)


class BuildQemuArm64MicroVmCommandUseCase:
    """Validates MicroVM domain invariants and delegates QEMU argv construction."""

    def __init__(self, command_builder: MicroVmCommandBuilderPort) -> None:
        self._command_builder = command_builder

    def execute(
        self,
        resource_profile: MicroVmResourceProfile,
        image_bundle: MicroVmImageBundle,
    ) -> QemuCommandSpecification:
        resource_profile.validate()
        image_bundle.validate()
        return self._command_builder.build_command(resource_profile, image_bundle)
