# SPDX-License-Identifier: GPL-3.0-or-later
"""Domain service for warming the host OS page cache before guest boot."""

from collections.abc import Sequence
from pathlib import Path

from tools.linux_x86.domain.ports.page_cache_advisor import PageCacheAdvisor

_DYLD_CACHE_DIRS: tuple[str, ...] = (
    "private/preboot/Cryptexes/OS/System/Library/Caches/com.apple.dyld",
    "System/Library/Caches/com.apple.dyld",
)
_DYLD_CACHE_GLOB = "dyld_shared_cache_arm64e*"
_WIDGET_PREWARM_BINARIES: tuple[str, ...] = (
    "System/Library/PrivateFrameworks/ChronoCore.framework/Support/chronod",
    "Applications/WidgetRenderer_Default.app/WidgetRenderer_Default",
)


class BootCacheWarmer:
    """Discovers large boot-critical files and advises the page cache to preload them."""

    def __init__(self, advisor: PageCacheAdvisor) -> None:
        self._advisor = advisor

    def warm(
        self,
        root: Path,
        shared_tb_store: Path | None = None,
        shared_tb_stores: Sequence[Path] | None = None,
    ) -> list[tuple[Path, int]]:
        """Warm dyld shared cache files, widget binaries, and optional shared TB pools."""
        candidates: list[Path] = []
        for rel_dir in _DYLD_CACHE_DIRS:
            dyld_dir = root / rel_dir
            if dyld_dir.is_dir():
                candidates.extend(sorted(dyld_dir.glob(_DYLD_CACHE_GLOB)))
        for rel_bin in _WIDGET_PREWARM_BINARIES:
            candidates.append(root / rel_bin)
        if shared_tb_store is not None:
            candidates.append(shared_tb_store)
        if shared_tb_stores is not None:
            for store in shared_tb_stores:
                if store not in candidates:
                    candidates.append(store)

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
