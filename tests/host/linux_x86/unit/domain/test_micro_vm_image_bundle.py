# SPDX-License-Identifier: GPL-3.0-or-later

from __future__ import annotations

import unittest

from tools.linux_x86.domain.exceptions.invalid_micro_vm_configuration_exception import (
    InvalidMicroVmConfigurationException,
)
from tools.linux_x86.domain.value_objects.micro_vm_image_bundle import MicroVmImageBundle


class MicroVmImageBundleTest(unittest.TestCase):
    def test_should_accept_valid_kernel_and_rootfs_paths(self) -> None:
        bundle = MicroVmImageBundle(
            kernel_image_path="work/linux-x86/vmlinuz-arm64",
            rootfs_disk_image_path="work/linux-x86/rootfs-arm64.img",
            initrd_image_path="work/linux-x86/initrd.img",
        )
        self.assertEqual(bundle.kernel_image_path, "work/linux-x86/vmlinuz-arm64")
        self.assertEqual(bundle.initrd_image_path, "work/linux-x86/initrd.img")

    def test_should_reject_blank_kernel_or_rootfs_paths(self) -> None:
        with self.assertRaises(InvalidMicroVmConfigurationException):
            MicroVmImageBundle(kernel_image_path="   ", rootfs_disk_image_path="disk.img")

        with self.assertRaises(InvalidMicroVmConfigurationException):
            MicroVmImageBundle(kernel_image_path="vmlinuz", rootfs_disk_image_path="")


if __name__ == "__main__":
    unittest.main()
