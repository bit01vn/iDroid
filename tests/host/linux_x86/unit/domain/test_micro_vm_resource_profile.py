# SPDX-License-Identifier: GPL-3.0-or-later

from __future__ import annotations

import unittest

from tools.linux_x86.domain.exceptions.invalid_micro_vm_configuration_exception import (
    InvalidMicroVmConfigurationException,
)
from tools.linux_x86.domain.value_objects.micro_vm_resource_profile import (
    MicroVmResourceProfile,
)


class MicroVmResourceProfileTest(unittest.TestCase):
    def test_should_create_valid_default_profile(self) -> None:
        profile = MicroVmResourceProfile.create_default()
        self.assertEqual(profile.cpu_count, 4)
        self.assertEqual(profile.memory_megabytes, 6144)
        self.assertEqual(profile.panel_tcp_port, 27042)
        self.assertEqual(profile.audio_tcp_port, 27043)
        self.assertEqual(profile.gpu_tcp_port, 27044)

    def test_should_reject_memory_below_minimum_and_colliding_ports(self) -> None:
        with self.assertRaises(InvalidMicroVmConfigurationException):
            MicroVmResourceProfile(
                cpu_count=4,
                memory_megabytes=1024,
                qemu_cpu_model="max",
                panel_tcp_port=27042,
                audio_tcp_port=27043,
                gpu_tcp_port=27044,
            )

        with self.assertRaises(InvalidMicroVmConfigurationException):
            MicroVmResourceProfile(
                cpu_count=4,
                memory_megabytes=4096,
                qemu_cpu_model="max",
                panel_tcp_port=27042,
                audio_tcp_port=27042,
                gpu_tcp_port=27044,
            )

        with self.assertRaises(InvalidMicroVmConfigurationException):
            MicroVmResourceProfile(
                cpu_count=0,
                memory_megabytes=4096,
                qemu_cpu_model="max",
                panel_tcp_port=27042,
                audio_tcp_port=27043,
                gpu_tcp_port=27044,
            )


if __name__ == "__main__":
    unittest.main()
