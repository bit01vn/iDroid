# SPDX-License-Identifier: GPL-3.0-or-later

from __future__ import annotations

import unittest

from tools.linux_x86.application.use_cases.build_qemu_arm64_micro_vm_command_use_case import (
    BuildQemuArm64MicroVmCommandUseCase,
)
from tools.linux_x86.domain.value_objects.micro_vm_image_bundle import MicroVmImageBundle
from tools.linux_x86.domain.value_objects.micro_vm_resource_profile import (
    MicroVmResourceProfile,
)
from tools.linux_x86.domain.value_objects.qemu_command_specification import (
    QemuCommandSpecification,
)


class FakeMicroVmCommandBuilder:
    def __init__(self) -> None:
        self.invocation_count = 0

    def build_command(
        self,
        resource_profile: MicroVmResourceProfile,
        image_bundle: MicroVmImageBundle,
    ) -> QemuCommandSpecification:
        self.invocation_count += 1
        return QemuCommandSpecification(
            arguments=("qemu-system-aarch64", "-smp", str(resource_profile.cpu_count), image_bundle.kernel_image_path)
        )


class BuildQemuArm64MicroVmCommandUseCaseTest(unittest.TestCase):
    def test_should_build_command_specification_through_injected_port(self) -> None:
        fake_builder = FakeMicroVmCommandBuilder()
        use_case = BuildQemuArm64MicroVmCommandUseCase(command_builder=fake_builder)
        profile = MicroVmResourceProfile.create_default()
        bundle = MicroVmImageBundle(
            kernel_image_path="vmlinuz-arm64",
            rootfs_disk_image_path="rootfs-arm64.img",
        )

        spec = use_case.execute(profile, bundle)
        self.assertEqual(fake_builder.invocation_count, 1)
        self.assertIn("vmlinuz-arm64", spec.arguments)


if __name__ == "__main__":
    unittest.main()
