#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Correctness and sanitizer checks for the isolated fused PIC experiment."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

TEST_DIR = Path(__file__).resolve().parent


class FusedIndirectPicTest(unittest.TestCase):
    def test_fused_and_control_match_with_real_decoded_bodies(self) -> None:
        with tempfile.TemporaryDirectory(prefix="indirect-pic-fused-") as temp:
            directory = Path(temp)
            control, fused, native = (directory / name for name in ("control", "fused", "native"))
            common = ["clang", "-O2", "-std=gnu11", "-Wall", "-Wextra", "-Werror"]
            sources = [str(TEST_DIR / "indirect_pic_workload.c"), str(TEST_DIR / "a64_trace_lifter.c")]
            subprocess.run(common + [str(TEST_DIR / "indirect_pic_auto.c"), *sources,
                                     "-o", str(control)], check=True)
            subprocess.run(common + ["-fsanitize=address,undefined",
                                     str(TEST_DIR / "indirect_pic_fused.c"), *sources,
                                     "-o", str(fused)], check=True)
            subprocess.run(common + [str(TEST_DIR / "indirect_pic_baseline.c"),
                                     str(TEST_DIR / "indirect_pic_workload.c"),
                                     "-o", str(native)], check=True)
            env = os.environ.copy()
            env["ASAN_OPTIONS"] = env.get("ASAN_OPTIONS", "") + ":detect_leaks=0"

            for targets, capacity in ((1, 1), (2, 2), (4, 4), (6, 4), (16, 4)):
                args = (str(targets), str(capacity), "2000")
                expected = json.loads(subprocess.run(
                    [str(native), str(targets), "2000"], check=True, capture_output=True,
                    text=True, timeout=5).stdout)
                old = json.loads(subprocess.run(
                    [str(control), *args], check=True, capture_output=True,
                    text=True, timeout=5).stdout)
                new = json.loads(subprocess.run(
                    [str(fused), *args], check=True, capture_output=True,
                    text=True, timeout=5, env=env).stdout)
                self.assertEqual(new["checksum"], expected["checksum"])
                self.assertEqual(new["checksum"], old["checksum"])
                self.assertEqual(new["call_side_exits"], 2000)
                self.assertEqual(new["return_side_exits"], 2000)
                self.assertEqual(new["host_to_jit_entries"], 2000)
                self.assertEqual(new["cache_hits"] + new["cache_misses"], 2000)
                self.assertEqual(new["cache_misses"], new["fallback_calls"])
                self.assertEqual(new["guard_rejects"], 2)


if __name__ == "__main__":
    unittest.main()
