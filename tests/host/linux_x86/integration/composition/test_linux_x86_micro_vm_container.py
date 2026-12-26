# SPDX-License-Identifier: GPL-3.0-or-later

from __future__ import annotations

import unittest

from tools.linux_x86.composition.linux_x86_micro_vm_container import (
    LinuxX86MicroVmContainer,
)


class LinuxX86MicroVmContainerTest(unittest.TestCase):
    def test_should_resolve_complete_cli_controller_and_execute_dry_run(self) -> None:
        container = LinuxX86MicroVmContainer(qemu_binary="/usr/bin/qemu-system-aarch64")
        controller = container.build_cli_controller()
        exit_code, output = controller.run(["--mode", "dry-run"])
        self.assertEqual(exit_code, 0)
        self.assertIn("/usr/bin/qemu-system-aarch64", output)


if __name__ == "__main__":
    unittest.main()
