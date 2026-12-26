# SPDX-License-Identifier: GPL-3.0-or-later
"""Concrete QEMU system-aarch64 command builder adapter for Linux x86_64 hosts."""

from __future__ import annotations

from tools.linux_x86.domain.value_objects.micro_vm_image_bundle import MicroVmImageBundle
from tools.linux_x86.domain.value_objects.micro_vm_resource_profile import (
    MicroVmResourceProfile,
)
from tools.linux_x86.domain.value_objects.qemu_command_specification import (
    QemuCommandSpecification,
)


class QemuSystemAarch64CommandBuilderAdapter:
    """Implements MicroVmCommandBuilderPort using qemu-system-aarch64 virt + MTTCG."""

    def __init__(self, qemu_binary: str = "qemu-system-aarch64") -> None:
        self._qemu_binary = qemu_binary

    def build_command(
        self,
        resource_profile: MicroVmResourceProfile,
        image_bundle: MicroVmImageBundle,
    ) -> QemuCommandSpecification:
        hostfwd = (
            f"user,id=net0,"
            f"hostfwd=tcp:127.0.0.1:{resource_profile.panel_tcp_port}-:{resource_profile.panel_tcp_port},"
            f"hostfwd=tcp:127.0.0.1:{resource_profile.audio_tcp_port}-:{resource_profile.audio_tcp_port},"
            f"hostfwd=tcp:127.0.0.1:{resource_profile.gpu_tcp_port}-:{resource_profile.gpu_tcp_port}"
        )

        arguments: list[str] = [
            self._qemu_binary,
            "-M",
            "virt",
            "-accel",
            "tcg,thread=multi",
            "-cpu",
            resource_profile.qemu_cpu_model,
            "-smp",
            str(resource_profile.cpu_count),
            "-m",
            str(resource_profile.memory_megabytes),
            "-nographic",
            "-kernel",
            image_bundle.kernel_image_path,
        ]
        if image_bundle.initrd_image_path is not None:
            arguments.extend(["-initrd", image_bundle.initrd_image_path])

        arguments.extend(
            [
                "-append",
                image_bundle.kernel_cmdline,
                "-drive",
                f"file={image_bundle.rootfs_disk_image_path},if=none,id=rootfs,format=raw",
                "-device",
                "virtio-blk-pci,drive=rootfs",
                "-netdev",
                hostfwd,
                "-device",
                "virtio-net-pci,netdev=net0",
            ]
        )
        return QemuCommandSpecification(arguments=tuple(arguments))
