# SPDX-License-Identifier: GPL-3.0-or-later
"""RED-phase regression test capping default_translation_cache_mib() at 64 MiB."""
from pathlib import Path
import unittest
from unittest.mock import patch

from tools.linux_x86.linux_session import default_translation_cache_mib


class TranslationCacheCapTest(unittest.TestCase):
    def test_ample_memory_caps_translation_cache_at_64_mib(self):
        def ample_memory(path):
            if str(path) == "/proc/meminfo":
                return "MemTotal:       33554432 kB\n"
            return "max"

        with patch.object(Path, "read_text", ample_memory):
            self.assertEqual(default_translation_cache_mib(), 64)


if __name__ == "__main__":
    unittest.main()
