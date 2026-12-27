# SPDX-License-Identifier: GPL-3.0-or-later
"""CLI presentation controller for Linux x86_64 MicroVM command generation and probe evaluation."""

from __future__ import annotations

import argparse
from pathlib import Path

from tools.linux_x86.application.use_cases.build_host_kernel_launch_command_use_case import (
    BuildHostKernelLaunchCommandUseCase,
)
from tools.linux_x86.application.use_cases.build_qemu_arm64_micro_vm_command_use_case import (
    BuildQemuArm64MicroVmCommandUseCase,
)
from tools.linux_x86.application.use_cases.evaluate_substrate_probe_output_use_case import (
    EvaluateSubstrateProbeOutputUseCase,
)
from tools.linux_x86.domain.exceptions.invalid_micro_vm_configuration_exception import (
    InvalidMicroVmConfigurationException,
)
from tools.linux_x86.domain.ports.synthetic_macho_fixture_writer_port import (
    SyntheticMachoFixtureWriterPort,
)
from tools.linux_x86.domain.value_objects.host_kernel_launch_configuration import (
    HostKernelLaunchConfiguration,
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
        build_host_kernel_command_use_case: BuildHostKernelLaunchCommandUseCase,
        synthetic_fixture_writer: SyntheticMachoFixtureWriterPort,
    ) -> None:
        self._build_command_use_case = build_command_use_case
        self._evaluate_probe_use_case = evaluate_probe_use_case
        self._build_host_kernel_command_use_case = build_host_kernel_command_use_case
        self._synthetic_fixture_writer = synthetic_fixture_writer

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

        if parsed.mode == "create-smoke-root":
            target_root = Path(parsed.guest_root)
            written = self._synthetic_fixture_writer.write_smoke_root(target_root)
            return (0, f"created synthetic arm64 Mach-O smoke root at {written}")

        if parsed.mode == "host-kernel-dry-run":
            try:
                config = HostKernelLaunchConfiguration(
                    translator_binary_path=parsed.translator,
                    ikernel_binary_path=parsed.ikernel,
                    exec_validation_helper_path=parsed.exec_validation_helper,
                    guest_root_path=parsed.guest_root,
                    scratch_directory_path=parsed.scratch,
                    guest_program_path=parsed.guest_program,
                    panel_tcp_port=parsed.panel_port,
                )
                specification = self._build_host_kernel_command_use_case.execute(config)
                return (0, specification.to_shell_command())
            except InvalidMicroVmConfigurationException as exc:
                return (2, f"invalid host-kernel configuration: {exc.reason}")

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
            description="iDroid Linux x86_64 host-kernel & MicroVM orchestrator.",
        )
        parser.add_argument(
            "--mode",
            choices=("dry-run", "host-kernel-dry-run", "create-smoke-root", "evaluate-probe"),
            default="dry-run",
            help="Operation mode.",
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
        parser.add_argument(
            "--translator",
            default="build/host-kernel-tools/qemu-user-build/qemu-aarch64",
        )
        parser.add_argument("--ikernel", default="build/linux-arm64/ikernel")
        parser.add_argument(
            "--exec-validation-helper",
            default="/usr/local/bin/exec-validation-helper",
        )
        parser.add_argument("--guest-root", default="/tmp/idroid-x86-smoke/root")
        parser.add_argument("--scratch", default="/tmp/idroid-x86-smoke/scratch")
        parser.add_argument("--guest-program", default="/sbin/launchd")
        return parser
