# SPDX-License-Identifier: GPL-3.0-or-later
"""Domain policy for routing iOS guest binaries to shared vs per-app TB caches."""

from __future__ import annotations

import re
from pathlib import Path

CORE_CACHE_FILENAME = "shared_core.tb"

_CORE_PATH_PREFIXES: tuple[str, ...] = (
    "/System/Library/",
    "/usr/lib/",
    "/usr/libexec/",
    "/usr/sbin/",
    "/usr/bin/",
    "/sbin/",
    "/bin/",
    "/private/preboot/Cryptexes/OS/System/Library/",
)

_SANITIZE_RE = re.compile(r"[^A-Za-z0-9._-]+")


class TbCachePolicy:
    """Routes guest binary paths/process names to `shared_core.tb` or `app_<name>.tb`."""

    def cache_filename(self, guest_binary_path: str | None) -> str:
        """Return the target TB cache filename for a guest binary path."""
        if not guest_binary_path:
            return CORE_CACHE_FILENAME
        normalized = guest_binary_path.strip()
        if not normalized:
            return CORE_CACHE_FILENAME
        if "dyld_shared_cache" in normalized:
            return CORE_CACHE_FILENAME
        if any(normalized.startswith(prefix) for prefix in _CORE_PATH_PREFIXES):
            return CORE_CACHE_FILENAME
        app_name = self._extract_app_name(normalized)
        if not app_name:
            return CORE_CACHE_FILENAME
        return f"app_{app_name}.tb"

    def cache_path(self, cache_dir: Path, guest_binary_path: str | None) -> Path:
        """Return the full cache file path under `cache_dir`."""
        return cache_dir / self.cache_filename(guest_binary_path)

    @staticmethod
    def _extract_app_name(guest_binary_path: str) -> str:
        parts = [p for p in guest_binary_path.split("/") if p]
        for part in parts:
            if part.endswith(".app"):
                stem = part[:-4]
                sanitized = _SANITIZE_RE.sub("_", stem).strip("._-")
                if sanitized:
                    return sanitized
        basename = parts[-1] if parts else ""
        sanitized = _SANITIZE_RE.sub("_", basename).strip("._-")
        return sanitized
