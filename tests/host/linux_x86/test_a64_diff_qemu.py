#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""F1.4 & F1.5 deterministic differential test suite: a64_trace_lifter vs QEMU Y."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
TEST_DIR = Path(__file__).resolve().parent
QEMU_Y = REPO_ROOT / "build/host-kernel-tools/qemu-native-o3-build/qemu-aarch64"


def parse_cases(stdout: str) -> dict[str, dict]:
    parsed: dict[str, dict] = {}
    for line in stdout.splitlines():
        if not line.startswith("CASE "):
            continue
        parts = line.split()
        name = parts[1]
        if len(parts) == 3 and parts[2] in ("UNSUPPORTED_SKIP", "UNSUPPORTED_AND_REJECTED", "INVALID_TRACE"):
            parsed[name] = {"status": parts[2]}
            continue
        fields = {"status": "OK"}
        for tok in parts[2:]:
            k, v = tok.split("=", 1)
            fields[k] = v
        parsed[name] = fields
    return parsed


class A64DiffQemuTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if not QEMU_Y.exists():
            raise unittest.SkipTest(f"QEMU Y not found at {QEMU_Y}")
        cls.tmpdir = tempfile.TemporaryDirectory(prefix="a64diff-")
        cls.oracle_bin = Path(cls.tmpdir.name) / "diff_oracle_guest"
        cls.lifter_bin = Path(cls.tmpdir.name) / "diff_lifter_host"

        subprocess.run(
            [
                "aarch64-linux-gnu-gcc", "-O2", "-static", "-Wall", "-Wextra", "-Werror",
                str(TEST_DIR / "diff_oracle_guest.c"), "-o", str(cls.oracle_bin),
            ],
            check=True,
        )
        subprocess.run(
            [
                "gcc", "-O2", "-Wall", "-Wextra", "-Werror",
                "-fsanitize=undefined,address", "-g",
                str(TEST_DIR / "diff_lifter_host.c"),
                str(TEST_DIR / "a64_trace_lifter.c"),
                "-o", str(cls.lifter_bin),
            ],
            check=True,
        )

    @classmethod
    def tearDownClass(cls) -> None:
        if hasattr(cls, "tmpdir"):
            cls.tmpdir.cleanup()

    def test_differential_against_qemu_y(self) -> None:
        q_res = subprocess.run([str(QEMU_Y), str(self.oracle_bin)], capture_output=True, text=True, check=True)
        l_res = subprocess.run([str(self.lifter_bin)], capture_output=True, text=True, check=True)

        q_cases = parse_cases(q_res.stdout)
        l_cases = parse_cases(l_res.stdout)
        self.assertEqual(set(q_cases.keys()), set(l_cases.keys()))

        # Cases that spill caller sentinel x30 via STP [sp, #-16]! have different host/sentinel LR bytes on stack.
        lr_spill_cases = {
            "bl_updates_x30_and_nested_calls",
            "indirect_blr_monomorphic",
            "indirect_blr_bimorphic_loop",
        }
        # Compare x0..x15 and x18..x28 (x16/x17 are oracle trampoline scratch).
        regs_to_check = [f"x{r}" for r in list(range(16)) + list(range(18, 29))]

        classifications: dict[str, str] = {}
        for name in q_cases:
            qc, lc = q_cases[name], l_cases[name]
            if lc["status"] == "UNSUPPORTED_AND_REJECTED":
                self.assertEqual(qc["status"], "UNSUPPORTED_SKIP", f"{name}: oracle did not expect unsupported")
                classifications[name] = "UNSUPPORTED_AND_REJECTED"
                continue
            self.assertEqual(qc["status"], "OK", f"{name}: HARNESS_FAILURE in oracle")
            self.assertEqual(lc["status"], "OK", f"{name}: {lc['status']} in lifter")
            self.assertEqual(lc["sp_delta"], qc["sp_delta"], f"{name}: MISMATCH sp_delta")
            if name not in lr_spill_cases:
                self.assertEqual(lc["stack_hash"], qc["stack_hash"], f"{name}: MISMATCH stack_hash")
            for reg in regs_to_check:
                self.assertEqual(lc[reg], qc[reg], f"{name}: MISMATCH {reg}")
            classifications[name] = "SUPPORTED_AND_MATCHED"

        self.assertEqual(classifications["unsupported_add_ror_rejected"], "UNSUPPORTED_AND_REJECTED")
        self.assertEqual(len(classifications), 11)


if __name__ == "__main__":
    unittest.main()
