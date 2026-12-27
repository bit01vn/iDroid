# SPDX-License-Identifier: GPL-3.0-or-later
"""Domain port for enumerating available Vulkan ICD manifest files on Linux."""

from __future__ import annotations

from abc import ABC, abstractmethod


class VulkanIcdManifestCatalogPort(ABC):
    """Abstract catalog providing candidate Vulkan ICD JSON manifest paths."""

    @abstractmethod
    def list_available_manifest_paths(self) -> tuple[str, ...]:
        """Return existing Vulkan ICD JSON manifest paths in priority search order."""
