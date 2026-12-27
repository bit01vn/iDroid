# SPDX-License-Identifier: GPL-3.0-or-later

from __future__ import annotations

import unittest

from tools.linux_x86.application.use_cases.build_host_kernel_launch_command_use_case import (
    BuildHostKernelLaunchCommandUseCase,
)
from tools.linux_x86.domain.value_objects.host_kernel_launch_configuration import (
    HostKernelLaunchConfiguration,
)
from tools.linux_x86.infrastructure.adapters.qemu_user_host_kernel_command_builder_adapter import (
    QemuUserHostKernelCommandBuilderAdapter,
)


class BuildHostKernelLaunchCommandUseCaseTest(unittest.TestCase):
    def test_should_build_translated_ikernel_command_with_dispatch_and_validation_service(self) -> None:
        use_case = BuildHostKernelLaunchCommandUseCase(
            command_builder=QemuUserHostKernelCommandBuilderAdapter()
        )
        config = HostKernelLaunchConfiguration(
            translator_binary_path="/opt/qemu-aarch64",
            ikernel_binary_path="/opt/ikernel",
            exec_validation_helper_path="/opt/exec-validation-service",
            guest_root_path="/tmp/root",
            scratch_directory_path="/tmp/scratch",
            guest_program_path="/bin/hello",
            panel_tcp_port=0,
        )
        spec = use_case.execute(config)
        cmd = spec.to_shell_command()
        self.assertIn("-cpu max,pauth=off", cmd)
        self.assertIn("--syscall-user-dispatch", cmd)
        self.assertIn("--exec-validation-helper /opt/exec-validation-service", cmd)
        self.assertIn("--panel-port 0", cmd)
        self.assertTrue(cmd.endswith("/bin/hello"))


if __name__ == "__main__":
    unittest.main()
