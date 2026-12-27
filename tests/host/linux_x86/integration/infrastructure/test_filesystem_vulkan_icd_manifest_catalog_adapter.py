# SPDX-License-Identifier: GPL-3.0-or-later
"""Integration tests for FilesystemVulkanIcdManifestCatalogAdapter."""

from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from tools.linux_x86.infrastructure.adapters.filesystem_vulkan_icd_manifest_catalog_adapter import (
    FilesystemVulkanIcdManifestCatalogAdapter,
)


class FilesystemVulkanIcdManifestCatalogAdapterTest(unittest.TestCase):
    def test_discovers_only_json_files_in_directory_priority_order(self) -> None:
        with tempfile.TemporaryDirectory(prefix="idroid-icd-catalog-") as temporary:
            root = Path(temporary)
            etc_dir = root / "etc"
            usr_dir = root / "usr"
            etc_dir.mkdir()
            usr_dir.mkdir()
            (etc_dir / "nvidia_icd.json").write_text("{}")
            (etc_dir / "ignored.txt").write_text("not json")
            (usr_dir / "lvp_icd.json").write_text("{}")
            (usr_dir / "subdir.json").mkdir()

            adapter = FilesystemVulkanIcdManifestCatalogAdapter(
                search_directories=(str(etc_dir), str(root / "missing"), str(usr_dir))
            )
            discovered = adapter.list_available_manifest_paths()
            self.assertEqual(
                discovered,
                (
                    str(etc_dir / "nvidia_icd.json"),
                    str(usr_dir / "lvp_icd.json"),
                ),
            )


if __name__ == "__main__":
    unittest.main()
