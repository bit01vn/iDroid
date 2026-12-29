# SPDX-License-Identifier: GPL-3.0-or-later
"""Domain service for warming the host OS page cache before guest boot."""

from pathlib import Path

from tools.linux_x86.domain.ports.page_cache_advisor import PageCacheAdvisor

_DYLD_CACHE_DIRS: tuple[str, ...] = (
    "private/preboot/Cryptexes/OS/System/Library/Caches/com.apple.dyld",
    "System/Library/Caches/com.apple.dyld",
)
_DYLD_CACHE_GLOB = "dyld_shared_cache_arm64e*"


class BootCacheWarmer:
    """Discovers large boot-critical files and advises the page cache to preload them."""

    def __init__(self, advisor: PageCacheAdvisor) -> None:
        self._advisor = advisor

    def warm(
        self,
        root: Path,
        shared_tb_store: Path | None = None,
    ) -> list[tuple[Path, int]]:
        """Warm dyld shared cache files and optional shared TB pool into page cache."""
        candidates: list[Path] = []
        for rel_dir in _DYLD_CACHE_DIRS:
            dyld_dir = root / rel_dir
            if dyld_dir.is_dir():
                candidates.extend(sorted(dyld_dir.glob(_DYLD_CACHE_GLOB)))
        if shared_tb_store is not None:
            candidates.append(shared_tb_store)

        warmed: list[tuple[Path, int]] = []
        for candidate in candidates:
            try:
                if not candidate.is_file():
                    continue
                size = candidate.stat().st_size
                if size <= 0:
                    continue
                self._advisor.advise_willneed(candidate, size)
                warmed.append((candidate, size))
            except OSError:
                continue
        return warmed
