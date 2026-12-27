# SPDX-License-Identifier: GPL-3.0-or-later
"""Application use case selecting the preferred Linux Vulkan ICD manifest."""

from __future__ import annotations

from pathlib import Path

from tools.linux_x86.domain.ports.vulkan_icd_manifest_catalog_port import (
    VulkanIcdManifestCatalogPort,
)
from tools.linux_x86.domain.value_objects.vulkan_icd_selection_result import (
    VulkanIcdSelectionResult,
)

NVIDIA_MANIFEST_FILENAMES: frozenset[str] = frozenset(
    {
        "nvidia_icd.json",
        "nvidia_icd.x86_64.json",
    }
)
SOFTWARE_MANIFEST_FILENAMES: frozenset[str] = frozenset(
    {
        "lvp_icd.json",
        "lvp_icd.x86_64.json",
    }
)
NON_PHYSICAL_HARDWARE_MANIFEST_FILENAMES: frozenset[str] = frozenset(
    {
        "lvp_icd.json",
        "lvp_icd.x86_64.json",
        "virtio_icd.json",
        "virtio_icd.x86_64.json",
        "gfxstream_vk_icd.json",
    }
)


class SelectLinuxVulkanIcdUseCase:
    """Selects NVIDIA hardware Vulkan first, then other hardware, then llvmpipe fallback."""

    def __init__(self, manifest_catalog: VulkanIcdManifestCatalogPort) -> None:
        self._manifest_catalog = manifest_catalog

    def execute(
        self, explicit_vk_icd_filenames: str | None = None
    ) -> VulkanIcdSelectionResult:
        if explicit_vk_icd_filenames is not None and explicit_vk_icd_filenames.strip():
            normalized_explicit = explicit_vk_icd_filenames.strip()
            explicit_names = {
                Path(entry).name for entry in normalized_explicit.split(":") if entry
            }
            is_software_only = bool(explicit_names) and explicit_names.issubset(
                SOFTWARE_MANIFEST_FILENAMES
            )
            return VulkanIcdSelectionResult(
                manifest_path=normalized_explicit,
                driver_kind="explicit",
                is_hardware_accelerated=not is_software_only,
            )

        candidates = self._manifest_catalog.list_available_manifest_paths()
        nvidia_manifest = self._find_first_matching(candidates, NVIDIA_MANIFEST_FILENAMES)
        if nvidia_manifest is not None:
            return VulkanIcdSelectionResult(
                manifest_path=nvidia_manifest,
                driver_kind="nvidia",
                is_hardware_accelerated=True,
            )

        hardware_manifest = self._find_first_hardware_manifest(candidates)
        if hardware_manifest is not None:
            return VulkanIcdSelectionResult(
                manifest_path=hardware_manifest,
                driver_kind="hardware",
                is_hardware_accelerated=True,
            )

        software_manifest = self._find_first_matching(
            candidates, SOFTWARE_MANIFEST_FILENAMES
        )
        if software_manifest is not None:
            return VulkanIcdSelectionResult(
                manifest_path=software_manifest,
                driver_kind="software_fallback",
                is_hardware_accelerated=False,
            )

        return VulkanIcdSelectionResult(
            manifest_path=None,
            driver_kind="system_default",
            is_hardware_accelerated=False,
        )

    @staticmethod
    def _find_first_matching(
        candidates: tuple[str, ...], allowed_filenames: frozenset[str]
    ) -> str | None:
        for candidate in candidates:
            if Path(candidate).name in allowed_filenames:
                return candidate
        return None

    @staticmethod
    def _find_first_hardware_manifest(candidates: tuple[str, ...]) -> str | None:
        for candidate in candidates:
            filename = Path(candidate).name
            if (
                filename.endswith(".json")
                and filename not in NON_PHYSICAL_HARDWARE_MANIFEST_FILENAMES
            ):
                return candidate
        return None
