# SPDX-License-Identifier: GPL-3.0-or-later
"""Live translator ownership with the production kernel adapter and real fork."""
import resource
import re
import os
import signal
import subprocess
import unittest

import test_qemu_shared_async as support


@unittest.skipUnless(support.QEMU, 'set IDROID_ASYNC_QEMU')
class OwnedFdTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture = support.AsyncQemuTest('test_reader_reopen_observes_warm_async_records')
        cls.fixture.setUpClass()
        cls.binary = cls.fixture.root / 'owned-fds'
        subprocess.run(['aarch64-linux-gnu-g++', '-O2', '-static', '-pthread', '-std=c++20',
                        '-Wall', '-Wextra', '-Werror', '-I', str(support.ROOT),
                        str(support.ROOT / 'tests/host/linux_x86/translated_owned_fds.cpp'),
                        '-o', str(cls.binary)], check=True, timeout=30)

    @classmethod
    def tearDownClass(cls):
        cls.fixture.tearDownClass()

    def test_fork_sweep_lease_and_close_reuse(self):
        for mode in ('fork', 'inherit', 'reuse', 'dup', 'range', 'split', 'cloexec', 'unsupported',
                     'low-limit', 'partial-limit'):
            with self.subTest(mode=mode):
                self.fixture.setUp()
                try:
                    self.fixture.start_writer()
                    env = self.fixture.environment()
                    env.update(IDROID_QEMU_FD_OWNERSHIP='0' if mode == 'unsupported' else '1')
                    def limits():
                        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
                        if mode in ('low-limit', 'partial-limit'):
                            limit = 1024 if mode == 'low-limit' else 2001
                            resource.setrlimit(resource.RLIMIT_NOFILE, (limit, limit))
                    process = subprocess.Popen([support.QEMU, str(self.binary), mode], env=env,
                                               stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                               text=True, start_new_session=True, preexec_fn=limits)
                    try:
                        out, err = process.communicate(timeout=20)
                    except subprocess.TimeoutExpired:
                        os.killpg(process.pid, signal.SIGKILL)
                        process.communicate(timeout=5)
                        raise
                    result = subprocess.CompletedProcess(process.args, process.returncode, out, err)
                    self.assertEqual(result.returncode, 0, result.stderr[-2500:])
                    self.assertEqual(result.stdout.strip(),
                                     'OWNED_FDS_UNSUPPORTED_OK' if mode == 'unsupported'
                                     else 'OWNED_FDS_OK')
                    if mode in ('fork', 'inherit'):
                        child = re.search(r'OWNED_CHILD_PID=(\d+)', result.stderr)
                        self.assertIsNotNone(child, result.stderr[-2500:])
                        sent = dict(re.findall(r'idroid-async-tb pid=(\d+) sent=(\d+)', result.stderr))
                        self.assertGreater(int(sent.get(child[1], '0')), 0,
                                           'child must publish using its inherited backing lease')
                finally:
                    self.fixture.tearDown()


if __name__ == '__main__':
    unittest.main()
