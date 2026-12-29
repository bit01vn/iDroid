# SPDX-License-Identifier: GPL-3.0-or-later
"""Infrastructure adapter implementing PageCacheAdvisor via os.posix_fadvise."""

import os
from pathlib import Path

from tools.linux_x86.domain.ports.page_cache_advisor import PageCacheAdvisor


class PosixFadvisePageCacheAdvisor(PageCacheAdvisor):
    """Advises the Linux page cache using POSIX_FADV_WILLNEED."""

    def advise_willneed(self, path: Path, size: int) -> None:
        """Issue posix_fadvise(POSIX_FADV_WILLNEED) for [0, size) on path."""
        if size <= 0:
            return
        posix_fadvise = getattr(os, "posix_fadvise", None)
        willneed = getattr(os, "POSIX_FADV_WILLNEED", None)
        if posix_fadvise is None or willneed is None:
            return
        fd = os.open(path, os.O_RDONLY)
        try:
            posix_fadvise(fd, 0, size, willneed)
        finally:
            os.close(fd)
