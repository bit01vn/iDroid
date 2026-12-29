# SPDX-License-Identifier: GPL-3.0-or-later
"""Unit tests for TbCachePolicy."""

import unittest
from pathlib import Path

from tools.linux_x86.domain.tb_cache_policy import CORE_CACHE_FILENAME, TbCachePolicy


class TestTbCachePolicy(unittest.TestCase):
    def setUp(self) -> None:
        self.policy = TbCachePolicy()

    def test_routes_system_and_dyld_binaries_to_shared_core(self) -> None:
        self.assertEqual(
            self.policy.cache_filename("/System/Library/PrivateFrameworks/ChronoCore.framework/Support/chronod"),
            CORE_CACHE_FILENAME,
        )
        self.assertEqual(
            self.policy.cache_filename("/private/preboot/Cryptexes/OS/System/Library/Caches/com.apple.dyld/dyld_shared_cache_arm64e"),
            CORE_CACHE_FILENAME,
        )
        self.assertEqual(self.policy.cache_filename("/usr/libexec/rtcreportingd"), CORE_CACHE_FILENAME)
        self.assertEqual(self.policy.cache_filename(None), CORE_CACHE_FILENAME)
        self.assertEqual(self.policy.cache_filename(""), CORE_CACHE_FILENAME)

    def test_routes_app_bundles_to_per_app_cache(self) -> None:
        self.assertEqual(
            self.policy.cache_filename("/Applications/Preferences.app/Preferences"),
            "app_Preferences.tb",
        )
        self.assertEqual(
            self.policy.cache_filename("/Applications/WidgetRenderer_Default.app/WidgetRenderer_Default"),
            "app_WidgetRenderer_Default.tb",
        )
        self.assertEqual(
            self.policy.cache_filename("/Applications/MobileSafari.app/MobileSafari"),
            "app_MobileSafari.tb",
        )

    def test_cache_path_joins_directory(self) -> None:
        cache_dir = Path("/tmp/tb_multi")
        self.assertEqual(
            self.policy.cache_path(cache_dir, "/Applications/Files.app/Files"),
            cache_dir / "app_Files.tb",
        )


if __name__ == "__main__":
    unittest.main()
