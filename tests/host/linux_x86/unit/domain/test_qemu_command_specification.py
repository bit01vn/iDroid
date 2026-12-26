# SPDX-License-Identifier: GPL-3.0-or-later

from __future__ import annotations

import unittest

from tools.linux_x86.domain.value_objects.qemu_command_specification import (
    QemuCommandSpecification,
)


class QemuCommandSpecificationTest(unittest.TestCase):
    def test_should_format_shell_command_safely(self) -> None:
        spec = QemuCommandSpecification(
            arguments=("qemu-system-aarch64", "-append", "console=ttyAMA0 root=/dev/vda rw")
        )
        rendered = spec.to_shell_command()
        self.assertIn("qemu-system-aarch64", rendered)
        self.assertIn("'console=ttyAMA0 root=/dev/vda rw'", rendered)


if __name__ == "__main__":
    unittest.main()
