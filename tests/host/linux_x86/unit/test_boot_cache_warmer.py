# SPDX-License-Identifier: GPL-3.0-or-later
"""Unit tests for BootCacheWarmer and PosixFadvisePageCacheAdvisor."""

from pathlib import Path
import sys
import tempfile
import unittest

REPOSITORY_ROOT = Path(__file__).resolve().parents[4]
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from tools.linux_x86.domain.boot_cache_warmer import BootCacheWarmer
from tools.linux_x86.domain.ports.page_cache_advisor import PageCacheAdvisor
from tools.linux_x86.infrastructure.adapters.posix_fadvise_page_cache_advisor import (
    PosixFadvisePageCacheAdvisor,
)


class _RecordingPageCacheAdvisor(PageCacheAdvisor):
    def __init__(self, *, fail_on: set[Path] | None = None) -> None:
        self.advised: list[tuple[Path, int]] = []
        self._fail_on = fail_on or set()

    def advise_willneed(self, path: Path, size: int) -> None:
        if path in self._fail_on:
            raise OSError("simulated fadvise failure")
        self.advised.append((path, size))


class TestBootCacheWarmer(unittest.TestCase):
    """Tests for BootCacheWarmer domain service."""

    def test_warms_cryptexes_and_system_dyld_shared_cache_and_shared_tb_pool(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "rootfs"
            cryptex_dyld_dir = (
                root / "private/preboot/Cryptexes/OS/System/Library/Caches/com.apple.dyld"
            )
            cryptex_dyld_dir.mkdir(parents=True)
            cryptex_dsc = cryptex_dyld_dir / "dyld_shared_cache_arm64e"
            cryptex_dsc.write_bytes(b"x" * 24)

            dyld_dir = root / "System/Library/Caches/com.apple.dyld"
            dyld_dir.mkdir(parents=True)
            dsc_main = dyld_dir / "dyld_shared_cache_arm64e"
            dsc_sub = dyld_dir / "dyld_shared_cache_arm64e.01"
            unrelated = dyld_dir / "other.bin"
            dsc_main.write_bytes(b"a" * 16)
            dsc_sub.write_bytes(b"b" * 32)
            unrelated.write_bytes(b"c" * 8)

            pool = Path(tmp) / "cache" / "shared_tb.pool"
            pool.parent.mkdir(parents=True)
            pool.write_bytes(b"p" * 64)

            chronod_bin = root / "System/Library/PrivateFrameworks/ChronoCore.framework/Support/chronod"
            chronod_bin.parent.mkdir(parents=True)
            chronod_bin.write_bytes(b"d" * 40)

            wr_bin = root / "Applications/WidgetRenderer_Default.app/WidgetRenderer_Default"
            wr_bin.parent.mkdir(parents=True)
            wr_bin.write_bytes(b"w" * 48)

            advisor = _RecordingPageCacheAdvisor()
            warmer = BootCacheWarmer(advisor)
            warmed = warmer.warm(root=root, shared_tb_store=pool)

            self.assertEqual(
                warmed,
                [
                    (cryptex_dsc, 24),
                    (dsc_main, 16),
                    (dsc_sub, 32),
                    (chronod_bin, 40),
                    (wr_bin, 48),
                    (pool, 64),
                ],
            )
            self.assertEqual(advisor.advised, warmed)

    def test_skips_missing_and_empty_files_and_ignores_os_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "rootfs"
            dyld_dir = root / "System/Library/Caches/com.apple.dyld"
            dyld_dir.mkdir(parents=True)
            empty_dsc = dyld_dir / "dyld_shared_cache_arm64e.00"
            empty_dsc.write_bytes(b"")
            failing_dsc = dyld_dir / "dyld_shared_cache_arm64e.01"
            failing_dsc.write_bytes(b"x" * 10)

            missing_pool = Path(tmp) / "cache" / "shared_tb.pool"

            advisor = _RecordingPageCacheAdvisor(fail_on={failing_dsc})
            warmer = BootCacheWarmer(advisor)
            warmed = warmer.warm(root=root, shared_tb_store=missing_pool)

            self.assertEqual(warmed, [])
            self.assertEqual(advisor.advised, [])


class TestPosixFadvisePageCacheAdvisor(unittest.TestCase):
    """Tests for PosixFadvisePageCacheAdvisor infrastructure adapter."""

    def test_advise_willneed_succeeds_on_real_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "sample.bin"
            target.write_bytes(b"hello world")
            advisor = PosixFadvisePageCacheAdvisor()
            advisor.advise_willneed(target, 11)


if __name__ == "__main__":
    unittest.main()
