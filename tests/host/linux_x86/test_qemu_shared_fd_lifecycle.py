# SPDX-License-Identifier: GPL-3.0-or-later
"""Guest descriptor replacement must not leave stale cache ownership at fork."""
import importlib.util
import os
import re
from pathlib import Path
import signal
import subprocess
import time
import unittest

spec = importlib.util.spec_from_file_location(
    'async_support', Path(__file__).with_name('test_qemu_shared_async.py'))
support = importlib.util.module_from_spec(spec)
spec.loader.exec_module(support)


@unittest.skipUnless(os.environ.get('IDROID_ASYNC_QEMU'), 'set IDROID_ASYNC_QEMU')
class FdLifecycleTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture = support.AsyncQemuTest('test_reader_reopen_observes_warm_async_records')
        cls.fixture.setUpClass()
        cls.binary = cls.fixture.root / 'fd-lifecycle'
        subprocess.run(['aarch64-linux-gnu-gcc', '-O2', '-static', '-Wall', '-Wextra', '-Werror',
                        str(support.ROOT / 'tests/host/linux_x86/translated_async_fd_lifecycle.c'),
                        '-o', str(cls.binary)], check=True, timeout=30)

    @classmethod
    def tearDownClass(cls):
        cls.fixture.tearDownClass()

    def test_reused_guest_descriptors_survive_fork(self):
        for mode in ('range', 'loop', 'dup'):
            with self.subTest(mode=mode):
                self.fixture.setUp()
                try:
                    self.fixture.start_writer()
                    process = subprocess.Popen(
                        [support.QEMU, str(self.binary), mode], env=self.fixture.environment(),
                        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                        start_new_session=True)
                    try:
                        out, err = process.communicate(timeout=30)
                    except subprocess.TimeoutExpired:
                        os.killpg(process.pid, signal.SIGKILL)
                        process.communicate(timeout=5)
                        raise
                    self.assertEqual(process.returncode, 0, err[-2000:])
                    self.assertEqual(out.strip(), 'FD_LIFECYCLE_OK')
                finally:
                    self.fixture.tearDown()

    @unittest.skipUnless(os.environ.get('IDROID_TEST_PRIVATE_FALLBACK_CHAIN') in ('1', '2'),
                         'set IDROID_TEST_PRIVATE_FALLBACK_CHAIN for chaining experiment')
    def test_private_fallback_preserves_warm_code_and_descriptor_reuse(self):
        self.fixture.setUp()
        try:
            self.fixture.start_writer()
            selected = os.environ['IDROID_TEST_PRIVATE_FALLBACK_CHAIN']
            for iteration, enabled in enumerate(('0', selected, selected)):
                if iteration == 2:
                    store = self.fixture.path / 'shared_core.tb'
                    previous, stable = -1, 0
                    for _ in range(100):
                        size = store.stat().st_size
                        stable = stable + 1 if size == previous else 0
                        if stable >= 3:
                            break
                        previous = size
                        time.sleep(.02)
                    self.assertGreaterEqual(stable, 3, 'writer did not settle before warm run')
                env = self.fixture.environment()
                env.update(IDROID_QEMU_PRIVATE_FALLBACK_CHAIN=enabled,
                           IDROID_QEMU_SHARED_TB_PROFILE='1', IDROID_QEMU_SHARED_TB_TRACE='')
                result = subprocess.run([support.QEMU, str(self.binary), 'range-work'],
                                        env=env, capture_output=True, text=True, timeout=30)
                self.assertEqual(result.returncode, 0, result.stderr[-3000:])
                self.assertEqual(result.stdout.strip(), 'FD_LIFECYCLE_OK')
                if enabled == '0':
                    self.assertNotIn('kind=private-fallback', result.stderr)
                else:
                    self.assertEqual(result.stderr.count('kind=private-fallback'), 1)
                    links = re.findall(r'private_links=(\d+)', result.stderr)
                    self.assertTrue(links, result.stderr[-3000:])
                    self.assertGreater(max(map(int, links)), 0)
                    if enabled == '2':
                        hits = re.findall(r'private_indirect_samples=(\d+)', result.stderr)
                        rejected = re.findall(r'private_indirect_rejected=(\d+)', result.stderr)
                        self.assertGreater(max(map(int, hits)), 0)
                        self.assertEqual(max(map(int, rejected)), 0)
                    if iteration == 2:
                        hits = re.findall(r'prehit=(\d+)', result.stderr)
                        self.assertGreater(max(map(int, hits)), 0,
                                           'warm imported code must execute before private fallback')
            env = self.fixture.environment()
            env.update(IDROID_QEMU_PRIVATE_FALLBACK_CHAIN=selected,
                       IDROID_QEMU_SHARED_TB_PROFILE='1', IDROID_QEMU_SHARED_TB_TRACE='')
            shifted = subprocess.run([support.QEMU, '-B', '0x2000000000',
                                      str(self.binary), 'range-work'], env=env,
                                     capture_output=True, text=True, timeout=30)
            self.assertEqual(shifted.returncode, 0, shifted.stderr[-3000:])
            self.assertEqual(shifted.stdout.strip(), 'FD_LIFECYCLE_OK')
            self.assertIn('kind=private-fallback', shifted.stderr)
            hits = re.findall(r'prehit=(\d+)', shifted.stderr)
            self.assertEqual(max(map(int, hits)), 0, 'different guest base must not import old records')
        finally:
            self.fixture.tearDown()


if __name__ == '__main__':
    unittest.main()
