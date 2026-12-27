# SPDX-License-Identifier: GPL-3.0-or-later
"""Infrastructure adapter discovering Linux Vulkan ICD manifests from disk."""

from __future__ import annotations

from pathlib import Path

from tools.linux_x86.domain.ports.vulkan_icd_manifest_catalog_port import (
    VulkanIcdManifestCatalogPort,
)

DEFAULT_VULKAN_ICD_SEARCH_DIRECTORIES: tuple[str, ...] = (
    "/etc/vulkan/icd.d",
    "/usr/share/vulkan/icd.d",
)


class FilesystemVulkanIcdManifestCatalogAdapter(VulkanIcdManifestCatalogPort):
    """Reads available Vulkan ICD JSON manifests from configured Linux directories."""

    def __init__(
        self,
        search_directories: tuple[str, ...] = DEFAULT_VULKAN_ICD_SEARCH_DIRECTORIES,
    ) -> None:
        self._search_directories = search_directories

    def list_available_manifest_paths(self) -> tuple[str, ...]:
        discovered: list[str] = []
        seen_paths: set[str] = set()
        for directory_text in self._search_directories:
            directory_path = Path(directory_text)
            if not directory_path.is_dir():
                continue
            try:
                entries = sorted(directory_path.iterdir(), key=lambda entry: entry.name)
            except OSError:
                continue
            for entry in entries:
                if entry.suffix != ".json" or not entry.is_file():
                    continue
                resolved_text = str(entry)
                if resolved_text not in seen_paths:
                    seen_paths.add(resolved_text)
                    discovered.append(resolved_text)
        return tuple(discovered)
