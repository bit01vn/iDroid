# SPDX-License-Identifier: GPL-3.0-or-later
"""Unit tests for SelectLinuxVulkanIcdUseCase."""

from __future__ import annotations

import unittest

from tools.linux_x86.application.use_cases.select_linux_vulkan_icd_use_case import (
    SelectLinuxVulkanIcdUseCase,
)
from tools.linux_x86.domain.ports.vulkan_icd_manifest_catalog_port import (
    VulkanIcdManifestCatalogPort,
)


class InMemoryVulkanIcdManifestCatalogStub(VulkanIcdManifestCatalogPort):
    """In-memory stub implementation of VulkanIcdManifestCatalogPort for unit tests."""

    def __init__(self, manifest_paths: tuple[str, ...]) -> None:
        self._manifest_paths = manifest_paths

    def list_available_manifest_paths(self) -> tuple[str, ...]:
        return self._manifest_paths


class SelectLinuxVulkanIcdUseCaseTest(unittest.TestCase):
    def test_prefers_nvidia_manifest_when_present_alongside_other_icds(self) -> None:
        catalog = InMemoryVulkanIcdManifestCatalogStub(
            (
                "/usr/share/vulkan/icd.d/intel_icd.json",
                "/usr/share/vulkan/icd.d/lvp_icd.json",
                "/usr/share/vulkan/icd.d/nvidia_icd.json",
            )
        )
        result = SelectLinuxVulkanIcdUseCase(catalog).execute()
        self.assertEqual(result.manifest_path, "/usr/share/vulkan/icd.d/nvidia_icd.json")
        self.assertEqual(result.driver_kind, "nvidia")
        self.assertTrue(result.is_hardware_accelerated)

    def test_selects_other_hardware_icd_when_nvidia_is_absent(self) -> None:
        catalog = InMemoryVulkanIcdManifestCatalogStub(
            (
                "/usr/share/vulkan/icd.d/lvp_icd.json",
                "/usr/share/vulkan/icd.d/radeon_icd.json",
            )
        )
        result = SelectLinuxVulkanIcdUseCase(catalog).execute()
        self.assertEqual(result.manifest_path, "/usr/share/vulkan/icd.d/radeon_icd.json")
        self.assertEqual(result.driver_kind, "hardware")
        self.assertTrue(result.is_hardware_accelerated)

    def test_falls_back_to_llvmpipe_when_only_software_icd_exists(self) -> None:
        catalog = InMemoryVulkanIcdManifestCatalogStub(
            (
                "/usr/share/vulkan/icd.d/gfxstream_vk_icd.json",
                "/usr/share/vulkan/icd.d/lvp_icd.json",
                "/usr/share/vulkan/icd.d/virtio_icd.json",
            )
        )
        result = SelectLinuxVulkanIcdUseCase(catalog).execute()
        self.assertEqual(result.manifest_path, "/usr/share/vulkan/icd.d/lvp_icd.json")
        self.assertEqual(result.driver_kind, "software_fallback")
        self.assertFalse(result.is_hardware_accelerated)

    def test_respects_explicit_vk_icd_filenames_override(self) -> None:
        catalog = InMemoryVulkanIcdManifestCatalogStub(
            ("/usr/share/vulkan/icd.d/nvidia_icd.json",)
        )
        result = SelectLinuxVulkanIcdUseCase(catalog).execute(
            explicit_vk_icd_filenames="/custom/vulkan/custom_icd.json"
        )
        self.assertEqual(result.manifest_path, "/custom/vulkan/custom_icd.json")
        self.assertEqual(result.driver_kind, "explicit")
        self.assertTrue(result.is_hardware_accelerated)

    def test_returns_system_default_when_no_manifests_exist(self) -> None:
        catalog = InMemoryVulkanIcdManifestCatalogStub(())
        result = SelectLinuxVulkanIcdUseCase(catalog).execute()
        self.assertIsNone(result.manifest_path)
        self.assertEqual(result.driver_kind, "system_default")
        self.assertFalse(result.is_hardware_accelerated)


if __name__ == "__main__":
    unittest.main()
