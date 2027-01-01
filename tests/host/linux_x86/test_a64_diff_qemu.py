#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""F1.4 & F1.5 deterministic differential test suite: a64_trace_lifter vs QEMU Y."""

import hashlib
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
TEST_DIR = Path(__file__).resolve().parent
QEMU_Y = REPO_ROOT / "build/host-kernel-tools/qemu-native-o3-build/qemu-aarch64"
QEMU_Y_SHA256 = "fc15fabd587d2c9a62f6048c7683cc5187a2c05fdb089add73a8d9238477f080"
RUN_TIMEOUT_SECONDS = 5


def parse_cases(stdout: str) -> dict[str, dict]:
    parsed: dict[str, dict] = {}
    for line in stdout.splitlines():
        if not line.startswith("CASE "):
            continue
        parts = line.split()
        if len(parts) < 3:
            raise ValueError(f"HARNESS_FAILURE: malformed case line: {line!r}")
        name = parts[1]
        if name in parsed:
            raise ValueError(f"HARNESS_FAILURE: duplicate case name: {name}")
        if len(parts) >= 3 and parts[2] in (
            "UNSUPPORTED_SKIP", "UNSUPPORTED_AND_REJECTED", "HARNESS_FAILURE", "INVALID_TRACE"
        ):
            parsed[name] = {"status": parts[2]}
            continue
        fields = {"status": "SUPPORTED_AND_MATCHED"}
        for tok in parts[2:]:
            k, v = tok.split("=", 1)
            fields[k] = v
        parsed[name] = fields
    return parsed


class A64DiffQemuTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if not QEMU_Y.exists():
            raise RuntimeError(f"HARNESS_FAILURE: QEMU Y not found at {QEMU_Y}")
        digest = hashlib.sha256(QEMU_Y.read_bytes()).hexdigest()
        if digest != QEMU_Y_SHA256:
            raise RuntimeError(f"HARNESS_FAILURE: QEMU Y hash mismatch: expected {QEMU_Y_SHA256}, got {digest}")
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
        env = os.environ.copy()
        # LeakSanitizer is unavailable in this host environment; ASan and UBSan remain enabled.
        asan_options = env.get("ASAN_OPTIONS", "")
        if "detect_leaks=" not in asan_options:
            env["ASAN_OPTIONS"] = (asan_options + ":" if asan_options else "") + "detect_leaks=0"
        try:
            q_res = subprocess.run(
                [str(QEMU_Y), str(self.oracle_bin)], capture_output=True, text=True,
                check=True, timeout=RUN_TIMEOUT_SECONDS,
            )
        except subprocess.TimeoutExpired as exc:
            self.fail(f"TIMEOUT: QEMU oracle exceeded {RUN_TIMEOUT_SECONDS}s: {exc}")
        except subprocess.CalledProcessError as exc:
            self.fail(f"HARNESS_FAILURE: QEMU oracle exited {exc.returncode}: {exc.stderr}")
        try:
            l_res = subprocess.run(
                [str(self.lifter_bin)], capture_output=True, text=True, check=True,
                timeout=RUN_TIMEOUT_SECONDS, env=env,
            )
        except subprocess.TimeoutExpired as exc:
            self.fail(f"TIMEOUT: lifter exceeded {RUN_TIMEOUT_SECONDS}s: {exc}")
        except subprocess.CalledProcessError as exc:
            self.fail(f"HARNESS_FAILURE: lifter exited {exc.returncode}: {exc.stderr}")

        q_cases = parse_cases(q_res.stdout)
        l_cases = parse_cases(l_res.stdout)
        self.assertTrue(q_cases, "HARNESS_FAILURE: oracle emitted no CASE records")
        self.assertTrue(l_cases, "HARNESS_FAILURE: lifter emitted no CASE records")
        self.assertEqual(set(q_cases.keys()), set(l_cases.keys()))
        expected_cases = {
            "zero_and_movz_movk", "signed_unsigned_boundaries", "shift_boundaries_lsl_lsr_asr",
            "bl_updates_x30_and_nested_calls", "cbz_and_loop_bne", "cbz_taken_cold_target",
            "randomized_seed_alu_stack", "indirect_blr_monomorphic", "blr_x30_preserves_old_target",
            "xzr_and_sp_operand_roles", "modified_lr_controls_runtime_ret",
            "nested_direct_calls_x29_lr_stack", "indirect_blr_bimorphic_loop",
            "indirect_br_six_targets_dispatch", "unsupported_add_ror_rejected",
        }
        self.assertEqual(set(q_cases), expected_cases, "HARNESS_FAILURE: corpus fixture set changed")

        # x16/x17 are scratch in the oracle trampoline. x30 is normalized to the shared sentinel.
        regs_to_check = [f"x{r}" for r in list(range(16)) + list(range(18, 31))]

        classifications: dict[str, str] = {}
        for name in q_cases:
            qc, lc = q_cases[name], l_cases[name]
            if lc["status"] == "UNSUPPORTED_AND_REJECTED":
                self.assertEqual(qc["status"], "UNSUPPORTED_SKIP", f"{name}: oracle did not expect unsupported")
                classifications[name] = "UNSUPPORTED_AND_REJECTED"
                continue
            self.assertEqual(qc["status"], "SUPPORTED_AND_MATCHED", f"{name}: HARNESS_FAILURE in oracle")
            self.assertEqual(lc["status"], "SUPPORTED_AND_MATCHED", f"{name}: {lc['status']} in lifter")
            # trace_exit/runtime_exits are dispatcher metadata. Compare terminal PC only;
            # QEMU output does not expose intermediate dispatcher side-exit PCs.
            for field in ("pc", "zf"):
                self.assertEqual(lc[field], qc[field], f"{name}: MISMATCH {field}")
            self.assertEqual(lc["sp_delta"], qc["sp_delta"], f"{name}: MISMATCH sp_delta")
            self.assertEqual(lc["stack_hash"], qc["stack_hash"], f"{name}: MISMATCH stack_hash")
            for reg in regs_to_check:
                self.assertEqual(lc[reg], qc[reg], f"{name}: MISMATCH {reg}")
            classifications[name] = "SUPPORTED_AND_MATCHED"

        self.assertEqual(classifications["unsupported_add_ror_rejected"], "UNSUPPORTED_AND_REJECTED")
        self.assertEqual(int(l_cases["modified_lr_controls_runtime_ret"]["x0"], 16), 9)
        self.assertEqual(len(classifications), len(expected_cases))


if __name__ == "__main__":
    unittest.main()
