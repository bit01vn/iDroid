# SPDX-License-Identifier: GPL-3.0-or-later

from __future__ import annotations

import unittest

from tools.linux_x86.domain.value_objects.micro_vm_image_bundle import MicroVmImageBundle
from tools.linux_x86.domain.value_objects.micro_vm_resource_profile import (
    MicroVmResourceProfile,
)
from tools.linux_x86.infrastructure.adapters.qemu_system_aarch64_command_builder_adapter import (
    QemuSystemAarch64CommandBuilderAdapter,
)


class QemuSystemAarch64CommandBuilderAdapterTest(unittest.TestCase):
    def test_should_emit_virt_mttcg_block_and_hostfwd_arguments(self) -> None:
        adapter = QemuSystemAarch64CommandBuilderAdapter()
        profile = MicroVmResourceProfile.create_default()
        bundle = MicroVmImageBundle(
            kernel_image_path="work/linux-x86/vmlinuz-arm64",
            rootfs_disk_image_path="work/linux-x86/rootfs-arm64.img",
            initrd_image_path="work/linux-x86/initrd.img",
        )

        spec = adapter.build_command(profile, bundle)
        cmd = spec.to_shell_command()
        self.assertIn("-M virt", cmd)
        self.assertIn("-accel tcg,thread=multi", cmd)
        self.assertIn("virtio-blk-pci,drive=rootfs", cmd)
        self.assertIn("hostfwd=tcp:127.0.0.1:27042-:27042", cmd)
        self.assertIn("hostfwd=tcp:127.0.0.1:27043-:27043", cmd)
        self.assertIn("hostfwd=tcp:127.0.0.1:27044-:27044", cmd)
        self.assertIn("-initrd work/linux-x86/initrd.img", cmd)


if __name__ == "__main__":
    unittest.main()
