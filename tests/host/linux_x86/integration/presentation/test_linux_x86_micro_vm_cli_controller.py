# SPDX-License-Identifier: GPL-3.0-or-later

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from tools.linux_x86.composition.linux_x86_micro_vm_container import (
    LinuxX86MicroVmContainer,
)


class LinuxX86MicroVmCliControllerTest(unittest.TestCase):
    def test_should_render_qemu_command_in_dry_run_mode(self) -> None:
        controller = LinuxX86MicroVmContainer().build_cli_controller()
        exit_code, output = controller.run(
            ["--mode", "dry-run", "--cpus", "6", "--memory-mb", "8192"]
        )
        self.assertEqual(exit_code, 0)
        self.assertIn("-smp 6", output)
        self.assertIn("-m 8192", output)

    def test_should_evaluate_probe_file_and_return_zero_on_pass(self) -> None:
        controller = LinuxX86MicroVmContainer().build_cli_controller()
        sample = (
            "  LSE cas ok\n"
            "  LSE ldadd ok\n"
            "  tpidrro_el0 read ok\n"
            "  cntvct_el0 read ok\n"
            "  reserve 8..64 GiB: ok\n"
            "  reserve shared cache base 0x180000000: ok\n"
            "  memfd across fork + shared futex: ok\n"
            "  guest svc trapped=1 linux-nr(x8)=0 ret=42; host getpid still works: 1\n"
        )
        with tempfile.TemporaryDirectory() as tmp_dir:
            probe_file = Path(tmp_dir) / "p0probe.log"
            probe_file.write_text(sample, encoding="utf-8")
            exit_code, output = controller.run(
                ["--mode", "evaluate-probe", "--probe-output", str(probe_file)]
            )
            self.assertEqual(exit_code, 0)
            self.assertIn("SUBSTRATE COMPLIANT", output)


if __name__ == "__main__":
    unittest.main()
