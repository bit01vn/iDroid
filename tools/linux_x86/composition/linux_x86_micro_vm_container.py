# SPDX-License-Identifier: GPL-3.0-or-later
"""Composition root wiring concrete Linux x86_64 MicroVM adapters into use cases."""

from __future__ import annotations

from tools.linux_x86.application.use_cases.build_host_kernel_launch_command_use_case import (
    BuildHostKernelLaunchCommandUseCase,
)
from tools.linux_x86.application.use_cases.build_qemu_arm64_micro_vm_command_use_case import (
    BuildQemuArm64MicroVmCommandUseCase,
)
from tools.linux_x86.application.use_cases.evaluate_substrate_probe_output_use_case import (
    EvaluateSubstrateProbeOutputUseCase,
)
from tools.linux_x86.application.use_cases.select_linux_vulkan_icd_use_case import (
    SelectLinuxVulkanIcdUseCase,
)
from tools.linux_x86.infrastructure.adapters.filesystem_vulkan_icd_manifest_catalog_adapter import (
    DEFAULT_VULKAN_ICD_SEARCH_DIRECTORIES,
    FilesystemVulkanIcdManifestCatalogAdapter,
)
from tools.linux_x86.infrastructure.adapters.p0_probe_stdout_parser_adapter import (
    P0ProbeStdoutParserAdapter,
)
from tools.linux_x86.infrastructure.adapters.qemu_system_aarch64_command_builder_adapter import (
    QemuSystemAarch64CommandBuilderAdapter,
)
from tools.linux_x86.infrastructure.adapters.qemu_user_host_kernel_command_builder_adapter import (
    QemuUserHostKernelCommandBuilderAdapter,
)
from tools.linux_x86.infrastructure.adapters.synthetic_macho_fixture_writer_adapter import (
    SyntheticMachoFixtureWriterAdapter,
)
from tools.linux_x86.presentation.controllers.linux_x86_micro_vm_cli_controller import (
    LinuxX86MicroVmCliController,
)


class LinuxX86MicroVmContainer:
    """Constructs the complete dependency graph for the Linux x86_64 CLI."""

    def __init__(self, qemu_binary: str = "qemu-system-aarch64") -> None:
        self._qemu_binary = qemu_binary

    def build_cli_controller(self) -> LinuxX86MicroVmCliController:
        command_builder = QemuSystemAarch64CommandBuilderAdapter(
            qemu_binary=self._qemu_binary
        )
        host_kernel_builder = QemuUserHostKernelCommandBuilderAdapter()
        probe_parser = P0ProbeStdoutParserAdapter()
        fixture_writer = SyntheticMachoFixtureWriterAdapter()

        build_command_use_case = BuildQemuArm64MicroVmCommandUseCase(
            command_builder=command_builder
        )
        build_host_kernel_use_case = BuildHostKernelLaunchCommandUseCase(
            command_builder=host_kernel_builder
        )
        evaluate_probe_use_case = EvaluateSubstrateProbeOutputUseCase(
            parser=probe_parser
        )
        return LinuxX86MicroVmCliController(
            build_command_use_case=build_command_use_case,
            evaluate_probe_use_case=evaluate_probe_use_case,
            build_host_kernel_command_use_case=build_host_kernel_use_case,
            synthetic_fixture_writer=fixture_writer,
        )

    def build_vulkan_icd_selection_use_case(
        self,
        search_directories: tuple[str, ...] = DEFAULT_VULKAN_ICD_SEARCH_DIRECTORIES,
    ) -> SelectLinuxVulkanIcdUseCase:
        manifest_catalog = FilesystemVulkanIcdManifestCatalogAdapter(
            search_directories=search_directories
        )
        return SelectLinuxVulkanIcdUseCase(manifest_catalog=manifest_catalog)
