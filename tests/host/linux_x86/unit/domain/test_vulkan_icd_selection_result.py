# SPDX-License-Identifier: GPL-3.0-or-later
"""Unit tests for VulkanIcdSelectionResult domain invariants."""

from __future__ import annotations

import unittest

from tools.linux_x86.domain.value_objects.vulkan_icd_selection_result import (
    VulkanIcdSelectionResult,
)


class VulkanIcdSelectionResultTest(unittest.TestCase):
    def test_accepts_valid_nvidia_selection(self) -> None:
        result = VulkanIcdSelectionResult(
            manifest_path="/usr/share/vulkan/icd.d/nvidia_icd.json",
            driver_kind="nvidia",
            is_hardware_accelerated=True,
        )
        self.assertEqual(result.driver_kind, "nvidia")
        self.assertTrue(result.is_hardware_accelerated)

    def test_rejects_unknown_driver_kind(self) -> None:
        with self.assertRaises(ValueError):
            VulkanIcdSelectionResult(
                manifest_path="/usr/share/vulkan/icd.d/nvidia_icd.json",
                driver_kind="unknown",
                is_hardware_accelerated=True,
            )

    def test_rejects_software_fallback_marked_hardware(self) -> None:
        with self.assertRaises(ValueError):
            VulkanIcdSelectionResult(
                manifest_path="/usr/share/vulkan/icd.d/lvp_icd.json",
                driver_kind="software_fallback",
                is_hardware_accelerated=True,
            )

    def test_rejects_nvidia_marked_non_hardware(self) -> None:
        with self.assertRaises(ValueError):
            VulkanIcdSelectionResult(
                manifest_path="/usr/share/vulkan/icd.d/nvidia_icd.json",
                driver_kind="nvidia",
                is_hardware_accelerated=False,
            )

    def test_system_default_requires_none_manifest_path(self) -> None:
        result = VulkanIcdSelectionResult(
            manifest_path=None,
            driver_kind="system_default",
            is_hardware_accelerated=False,
        )
        self.assertIsNone(result.manifest_path)
        with self.assertRaises(ValueError):
            VulkanIcdSelectionResult(
                manifest_path="/usr/share/vulkan/icd.d/nvidia_icd.json",
                driver_kind="system_default",
                is_hardware_accelerated=False,
            )


if __name__ == "__main__":
    unittest.main()
