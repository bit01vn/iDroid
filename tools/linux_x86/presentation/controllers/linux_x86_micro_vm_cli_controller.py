# SPDX-License-Identifier: GPL-3.0-or-later
"""CLI presentation controller for Linux x86_64 MicroVM command generation and probe evaluation."""

from __future__ import annotations

import argparse
from pathlib import Path

from tools.linux_x86.application.use_cases.build_qemu_arm64_micro_vm_command_use_case import (
    BuildQemuArm64MicroVmCommandUseCase,
)
from tools.linux_x86.application.use_cases.evaluate_substrate_probe_output_use_case import (
    EvaluateSubstrateProbeOutputUseCase,
)
from tools.linux_x86.domain.exceptions.invalid_micro_vm_configuration_exception import (
    InvalidMicroVmConfigurationException,
)
from tools.linux_x86.domain.value_objects.micro_vm_image_bundle import MicroVmImageBundle
from tools.linux_x86.domain.value_objects.micro_vm_resource_profile import (
    MicroVmResourceProfile,
)


class LinuxX86MicroVmCliController:
    """Translates CLI arguments into application use cases and structured text responses."""

    def __init__(
        self,
        build_command_use_case: BuildQemuArm64MicroVmCommandUseCase,
        evaluate_probe_use_case: EvaluateSubstrateProbeOutputUseCase,
    ) -> None:
        self._build_command_use_case = build_command_use_case
        self._evaluate_probe_use_case = evaluate_probe_use_case

    def run(self, arguments: list[str]) -> tuple[int, str]:
        parser = self._create_argument_parser()
        parsed = parser.parse_args(arguments)

        if parsed.mode == "evaluate-probe":
            probe_path = Path(parsed.probe_output)
            if not probe_path.is_file():
                return (2, f"probe output file not found: {probe_path}")
            report = self._evaluate_probe_use_case.execute(
                probe_path.read_text(encoding="utf-8", errors="replace")
            )
            if report.is_substrate_compliant():
                return (0, "SUBSTRATE COMPLIANT (all mandatory S1-S14 clauses passed)")
            failed = ", ".join(report.failed_clauses())
            return (1, f"SUBSTRATE NON-COMPLIANT: failed clauses [{failed}]")

        try:
            profile = MicroVmResourceProfile(
                cpu_count=parsed.cpus,
                memory_megabytes=parsed.memory_mb,
                qemu_cpu_model=parsed.cpu_model,
                panel_tcp_port=parsed.panel_port,
                audio_tcp_port=parsed.audio_port,
                gpu_tcp_port=parsed.gpu_port,
            )
            bundle = MicroVmImageBundle(
                kernel_image_path=parsed.kernel,
                rootfs_disk_image_path=parsed.rootfs,
                initrd_image_path=parsed.initrd,
            )
            specification = self._build_command_use_case.execute(profile, bundle)
            return (0, specification.to_shell_command())
        except InvalidMicroVmConfigurationException as exc:
            return (2, f"invalid MicroVM configuration: {exc.reason}")

    def _create_argument_parser(self) -> argparse.ArgumentParser:
        parser = argparse.ArgumentParser(
            prog="idroid-linux-x86",
            description="iDroid Linux x86_64 QEMU ARM64 MicroVM orchestrator.",
        )
        parser.add_argument(
            "--mode",
            choices=("dry-run", "evaluate-probe"),
            default="dry-run",
            help="Operation mode: emit QEMU launch command or evaluate p0probe output.",
        )
        parser.add_argument("--cpus", type=int, default=4)
        parser.add_argument("--memory-mb", type=int, default=6144)
        parser.add_argument("--cpu-model", default="max,pauth-impdef=on")
        parser.add_argument("--panel-port", type=int, default=27042)
        parser.add_argument("--audio-port", type=int, default=27043)
        parser.add_argument("--gpu-port", type=int, default=27044)
        parser.add_argument("--kernel", default="work/linux-x86/vmlinuz-arm64")
        parser.add_argument("--initrd", default=None)
        parser.add_argument("--rootfs", default="work/linux-x86/rootfs-arm64.img")
        parser.add_argument("--probe-output", default="work/linux-x86/p0probe.log")
        return parser
