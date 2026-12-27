# SPDX-License-Identifier: GPL-3.0-or-later

from __future__ import annotations

import unittest

from tools.linux_x86.domain.exceptions.invalid_micro_vm_configuration_exception import (
    InvalidMicroVmConfigurationException,
)
from tools.linux_x86.domain.value_objects.host_kernel_launch_configuration import (
    HostKernelLaunchConfiguration,
)


class HostKernelLaunchConfigurationTest(unittest.TestCase):
    def test_should_accept_valid_host_kernel_configuration(self) -> None:
        config = HostKernelLaunchConfiguration(
            translator_binary_path="/usr/local/bin/qemu-aarch64",
            ikernel_binary_path="/usr/local/bin/ikernel",
            exec_validation_helper_path="/usr/local/bin/exec-validation-helper",
            guest_root_path="/var/lib/idroid/root",
            scratch_directory_path="/tmp/idroid-scratch",
            guest_program_path="/sbin/launchd",
            panel_tcp_port=27042,
        )
        self.assertEqual(config.panel_tcp_port, 27042)

    def test_should_reject_relative_validation_service_path_and_invalid_port(self) -> None:
        with self.assertRaises(InvalidMicroVmConfigurationException):
            HostKernelLaunchConfiguration(
                translator_binary_path="qemu-aarch64",
                ikernel_binary_path="ikernel",
                exec_validation_helper_path="relative/helper",
                guest_root_path="/tmp/root",
                scratch_directory_path="/tmp/scratch",
            )

        with self.assertRaises(InvalidMicroVmConfigurationException):
            HostKernelLaunchConfiguration(
                translator_binary_path="qemu-aarch64",
                ikernel_binary_path="ikernel",
                exec_validation_helper_path="/usr/local/bin/helper",
                guest_root_path="/tmp/root",
                scratch_directory_path="/tmp/scratch",
                panel_tcp_port=80,
            )


if __name__ == "__main__":
    unittest.main()
