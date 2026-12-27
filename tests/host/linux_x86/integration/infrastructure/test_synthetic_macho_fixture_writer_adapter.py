# SPDX-License-Identifier: GPL-3.0-or-later

from __future__ import annotations

import struct
import tempfile
import unittest
from pathlib import Path

from tools.linux_x86.infrastructure.adapters.synthetic_macho_fixture_writer_adapter import (
    SyntheticMachoFixtureWriterAdapter,
)


class SyntheticMachoFixtureWriterAdapterTest(unittest.TestCase):
    def test_should_write_valid_clean_room_macho_headers_and_shared_cache(self) -> None:
        writer = SyntheticMachoFixtureWriterAdapter()
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = writer.write_smoke_root(Path(tmp_dir))
            cache = (root / "System/Library/Caches/com.apple.dyld/dyld_shared_cache_arm64e").read_bytes()
            hello = (root / "bin/hello").read_bytes()
            dyld = (root / "usr/lib/dyld").read_bytes()

            self.assertTrue(cache.startswith(b"dyld_v1  arm64e\x00"))
            self.assertEqual(struct.unpack_from("<I", hello, 0)[0], 0xFEEDFACF)
            self.assertEqual(struct.unpack_from("<I", dyld, 0)[0], 0xFEEDFACF)
            self.assertIn(b"IDROID_HOST_KERNEL_MACHO_OK pid=100\n", dyld)


if __name__ == "__main__":
    unittest.main()
