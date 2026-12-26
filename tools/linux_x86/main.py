# SPDX-License-Identifier: GPL-3.0-or-later
"""Executable entrypoint for the iDroid Linux x86_64 MicroVM orchestrator."""

from __future__ import annotations

import sys

from tools.linux_x86.composition.linux_x86_micro_vm_container import (
    LinuxX86MicroVmContainer,
)


def main(argv: list[str] | None = None) -> int:
    container = LinuxX86MicroVmContainer()
    controller = container.build_cli_controller()
    exit_code, output = controller.run(sys.argv[1:] if argv is None else argv)
    stream = sys.stdout if exit_code == 0 else sys.stderr
    print(output, file=stream)
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
