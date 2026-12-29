# SPDX-License-Identifier: GPL-3.0-or-later
"""Port for advising the host OS page cache about upcoming file reads."""

from abc import ABC, abstractmethod
from pathlib import Path


class PageCacheAdvisor(ABC):
    """Abstract port for advising the OS page cache to preload file ranges."""

    @abstractmethod
    def advise_willneed(self, path: Path, size: int) -> None:
        """Advise the OS that the given file range will be needed soon."""
