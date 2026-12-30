# SPDX-License-Identifier: GPL-3.0-or-later
"""Guest descriptor replacement must not leave stale cache ownership at fork."""
import importlib.util
import os
from pathlib import Path
import signal
import subprocess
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


if __name__ == '__main__':
    unittest.main()
