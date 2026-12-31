# SPDX-License-Identifier: GPL-3.0-or-later
"""Regression tests for Z3 hybrid shared JIT correctness and isolation."""
import os
import resource
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DEFAULT_QEMU = ROOT / 'build/host-kernel-tools/qemu-z3-fixed/qemu-aarch64'
QEMU = os.environ.get('IDROID_HYBRID_QEMU') or (str(DEFAULT_QEMU) if DEFAULT_QEMU.exists() else '')


@unittest.skipUnless(QEMU, 'qemu-z3-fixed binary not built')
class HybridSharedJitTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        print(f'HybridSharedJitTest using QEMU: {QEMU}')
        cls.tmpdir = tempfile.TemporaryDirectory(prefix='idroid-z3-test-')
        cls.binary = Path(cls.tmpdir.name) / 'hybrid-jit-test'
        subprocess.run(
            ['aarch64-linux-gnu-gcc', '-O2', '-static', '-pthread', '-Wall', '-Wextra', '-Werror',
             str(ROOT / 'tests/host/linux_x86/translated_hybrid_jit_test.c'),
             '-o', str(cls.binary)],
            check=True, timeout=30,
        )

    @classmethod
    def tearDownClass(cls):
        cls.tmpdir.cleanup()

    def _run_case(self, case_name, enable_hybrid=True):
        with tempfile.TemporaryDirectory(prefix=f'z3-{case_name}-') as jit_dir:
            env = os.environ.copy()
            env.pop('IDROID_QEMU_HYBRID_SHARED_JIT', None)
            if enable_hybrid:
                env['IDROID_QEMU_HYBRID_SHARED_JIT'] = jit_dir
            res = subprocess.run(
                [QEMU, str(self.binary), case_name],
                env=env,
                capture_output=True,
                text=True,
                timeout=15,
                preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_CORE, (0, 0)),
            )
            jit_path = Path(jit_dir) / 'hybrid_jit.bin'
            jit_exists = jit_path.exists()
            shared_translated = 0
            if jit_exists and jit_path.stat().st_size >= 96:
                with jit_path.open('rb') as fh:
                    fh.seek(56)
                    _code_off, _meta_off, _hits, _misses, shared_translated = struct.unpack('<QQQQQ', fh.read(40))
            return res, jit_exists, shared_translated

    def test_default_off_does_not_create_shared_jit_file(self):
        res, jit_exists, _ = self._run_case('fork_stress', enable_hybrid=False)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stdout.strip(), 'FORK_STRESS_OK')
        self.assertFalse(jit_exists)

    def test_fork_loop_stress(self):
        res, jit_exists, shared_translated = self._run_case('fork_stress', enable_hybrid=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stdout.strip(), 'FORK_STRESS_OK')
        self.assertTrue(jit_exists)
        self.assertGreater(shared_translated, 0, 'expected shared_translated > 0 in hybrid_jit.bin')

    def test_same_pc_different_mapping_isolated(self):
        res, _, _ = self._run_case('same_pc', enable_hybrid=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stdout.strip(), 'SAME_PC_OK')

    def test_non_exec_permission_raises_sigsegv(self):
        res, _, _ = self._run_case('non_exec', enable_hybrid=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stdout.strip(), 'NON_EXEC_OK')

    def test_mprotect_write_exec_invalidates_stale_tb(self):
        res, _, _ = self._run_case('mprotect', enable_hybrid=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stdout.strip(), 'MPROTECT_OK')


if __name__ == '__main__':
    unittest.main()
