#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Strict Clang/ASan smoke test for generated guarded indirect PIC code."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

TEST_DIR = Path(__file__).resolve().parent


class IndirectPicAutoTest(unittest.TestCase):
    def test_guard_dispatch_and_fallback_under_clang_sanitizers(self) -> None:
        with tempfile.TemporaryDirectory(prefix="indirect-pic-clang-") as temp:
            directory = Path(temp)
            auto = directory / "auto"
            native = directory / "native"
            common = [
                "clang", "-O2", "-std=gnu11", "-Wall", "-Wextra", "-Werror",
            ]
            workload = str(TEST_DIR / "indirect_pic_workload.c")
            subprocess.run(
                common + ["-fsanitize=address,undefined", str(TEST_DIR / "indirect_pic_auto.c"),
                          workload, str(TEST_DIR / "a64_trace_lifter.c"), "-o", str(auto)],
                check=True,
            )
            subprocess.run(
                common + [str(TEST_DIR / "indirect_pic_baseline.c"), workload, "-o", str(native)],
                check=True,
            )
            env = os.environ.copy()
            asan_options = env.get("ASAN_OPTIONS", "")
            if "detect_leaks=" not in asan_options:
                env["ASAN_OPTIONS"] = (asan_options + ":" if asan_options else "") + "detect_leaks=0"

            for targets, capacity in ((1, 1), (2, 1), (2, 2), (6, 4), (16, 6)):
                baseline = subprocess.run(
                    [str(native), str(targets), "1000"], capture_output=True, text=True,
                    check=True, timeout=5,
                )
                generated = subprocess.run(
                    [str(auto), str(targets), str(capacity), "1000"], capture_output=True,
                    text=True, check=True, timeout=5, env=env,
                )
                base_record = json.loads(baseline.stdout)
                auto_record = json.loads(generated.stdout)
                self.assertEqual(auto_record["checksum"], base_record["checksum"])
                self.assertEqual(auto_record["call_side_exits"], 1000)
                self.assertEqual(auto_record["return_side_exits"], 1000)
                self.assertEqual(auto_record["total_side_exits"], 2000)
                self.assertEqual(auto_record["cache_hits"] + auto_record["cache_misses"], 1000)
                self.assertEqual(auto_record["cache_misses"], auto_record["fallback_calls"])
                self.assertEqual(auto_record["guard_rejects"], 1)


if __name__ == "__main__":
    unittest.main()
