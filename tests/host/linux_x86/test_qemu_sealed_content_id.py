#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""End-to-end tests for versioned content-based identity on sealed memfds (patch 18)."""
import os
from pathlib import Path
import re
import resource
import shutil
import subprocess
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[3]
QEMU = os.environ.get('IDROID_ASYNC_QEMU')
SETARCH = shutil.which('setarch')
TARGET_PC = '1000000000'


@unittest.skipUnless(QEMU and SETARCH, 'set IDROID_ASYNC_QEMU and provide setarch for stable test mappings')
class SealedContentIdTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix='idroid-qemu-sealed-content-id-')
        cls.root = Path(cls.tmp.name)
        cls.daemon = cls.root / 'writer'
        cls.fixture = cls.root / 'sealed_content_id'
        subprocess.run([str(ROOT / 'scripts/build-shared-tb-writer.sh'), str(cls.daemon)], check=True)
        subprocess.run(['aarch64-linux-gnu-gcc', '-O2', '-static',
                        str(ROOT / 'tests/host/linux_x86/translated_sealed_content_id.c'),
                        '-o', str(cls.fixture)], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(dir=self.root)
        self.path = Path(self.directory.name)
        self.writer = None

    def tearDown(self):
        if self.writer and self.writer.poll() is None:
            self.writer.terminate()
            try:
                self.writer.communicate(timeout=3)
            except subprocess.TimeoutExpired:
                self.writer.kill()
                self.writer.communicate(timeout=3)
        self.directory.cleanup()

    def start_writer(self):
        self.writer = subprocess.Popen([str(self.daemon), str(self.path)],
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        for _ in range(100):
            if (self.path / 'writer.sock').exists() and (self.path / 'shared_core.tb').exists():
                return
            time.sleep(0.02)
        self.fail('writer did not become ready')

    def drain_writer(self):
        store = self.path / 'shared_core.tb'
        previous, stable = -1, 0
        for _ in range(100):
            size = store.stat().st_size
            stable = stable + 1 if size == previous and size > 4096 else 0
            if stable >= 5:
                return
            previous = size
            time.sleep(0.02)
        self.fail('writer did not drain')

    def run_guest(self, args, cpu='max', extra_env=None):
        env = {k: v for k, v in os.environ.items() if not k.startswith('IDROID_QEMU_')}
        env.update(
            IDROID_QEMU_ASYNC_TB='1',
            IDROID_QEMU_ASYNC_DIR=str(self.path),
            IDROID_QEMU_ASYNC_CORE_STORE=str(self.path / 'shared_core.tb'),
            IDROID_QEMU_SHARED_TB_MULTI='1',
            IDROID_QEMU_SHARED_TB_DIR=str(self.path),
            IDROID_QEMU_PORTABLE_TB='1',
            IDROID_QEMU_PRECACHE='1',
            IDROID_QEMU_SHARED_TB_TRACE='1',
            IDROID_QEMU_SHARED_TB_PROFILE='1',
            IDROID_QEMU_MAP_TRACE_PC=f'0x{TARGET_PC}',
        )
        if extra_env:
            env.update(extra_env)
        return subprocess.run(
            [SETARCH, 'x86_64', '-R', QEMU, '-cpu', cpu, str(self.fixture), *args],
            env=env,
            capture_output=True,
            text=True,
            timeout=20,
            preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_CORE, (0, 0)),
        )

    def test_a_cross_inode_reuse(self):
        self.start_writer()
        cold = self.run_guest(['sealed', '11'])
        self.assertEqual((cold.returncode, cold.stdout.strip()), (0, 'RET=11'), cold.stderr)
        self.drain_writer()

        store_bytes = (self.path / 'shared_core.tb').read_bytes()
        self.assertIn(b'IDCRE00', store_bytes, 'sealed memfd should publish IDCRE00* record')

        warm = self.run_guest(['sealed', '11'])
        self.assertEqual((warm.returncode, warm.stdout.strip()), (0, 'RET=11'), warm.stderr)
        self.assertRegex(warm.stderr, rf'prehit pc={TARGET_PC}', warm.stderr)

    def test_b_changed_contents_no_prehit(self):
        self.start_writer()
        cold = self.run_guest(['sealed', '11'])
        self.assertEqual((cold.returncode, cold.stdout.strip()), (0, 'RET=11'), cold.stderr)
        self.drain_writer()

        warm = self.run_guest(['sealed', '29'])
        self.assertEqual((warm.returncode, warm.stdout.strip()), (0, 'RET=29'), warm.stderr)
        self.assertNotRegex(warm.stderr, rf'prehit pc={TARGET_PC}', warm.stderr)

    def test_c_unsealed_and_future_write_rejected(self):
        for mode in ('unsealed_0', 'unsealed_seal', 'future_write'):
            with self.subTest(mode=mode):
                with tempfile.TemporaryDirectory(dir=self.root) as sub:
                    self.path = Path(sub)
                    self.start_writer()
                    cold = self.run_guest([mode, '11'])
                    self.assertEqual((cold.returncode, cold.stdout.strip()), (0, 'RET=11'), cold.stderr)
                    time.sleep(0.15)
                    store_bytes = (self.path / 'shared_core.tb').read_bytes()
                    self.assertNotIn(b'IDCRE00', store_bytes, f'{mode} must not emit IDCRE00*')

                    warm = self.run_guest([mode, '11'])
                    self.assertEqual((warm.returncode, warm.stdout.strip()), (0, 'RET=11'), warm.stderr)
                    self.assertNotRegex(warm.stderr, rf'prehit pc={TARGET_PC}', warm.stderr)
                    self.tearDown_writer_only()

    def tearDown_writer_only(self):
        if self.writer and self.writer.poll() is None:
            self.writer.terminate()
            try:
                self.writer.communicate(timeout=3)
            except subprocess.TimeoutExpired:
                self.writer.kill()
                self.writer.communicate(timeout=3)
        self.writer = None

    def test_d_cow_private_mapping(self):
        self.start_writer()
        res = self.run_guest(['cow'])
        self.assertEqual((res.returncode, res.stdout.strip()), (0, 'COW=11,42'), res.stderr)

    def test_e_fork_and_fd_reuse(self):
        self.start_writer()
        res = self.run_guest(['fork_reuse'], extra_env={'IDROID_QEMU_FD_OWNERSHIP': '1'})
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn('CHILD=11,55', res.stdout, res.stderr)
        self.assertIn('PARENT=11', res.stdout, res.stderr)

    def test_f_cpu_model_separation(self):
        self.start_writer()
        cold = self.run_guest(['sealed', '11'], cpu='max')
        self.assertEqual((cold.returncode, cold.stdout.strip()), (0, 'RET=11'), cold.stderr)
        self.drain_writer()

        warm = self.run_guest(['sealed', '11'], cpu='cortex-a53')
        self.assertEqual((warm.returncode, warm.stdout.strip()), (0, 'RET=11'), warm.stderr)
        self.assertNotRegex(warm.stderr, rf'prehit pc={TARGET_PC}', warm.stderr)
