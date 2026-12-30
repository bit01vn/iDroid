# SPDX-License-Identifier: GPL-3.0-or-later
"""Anonymous RX code stays private across pressure and self modification."""
import resource
import re
import struct
import subprocess
import unittest

import test_qemu_shared_async as support


@unittest.skipUnless(support.QEMU, 'set IDROID_ASYNC_QEMU')
class AnonPrivateTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture = support.AsyncQemuTest('test_reader_reopen_observes_warm_async_records')
        cls.fixture.setUpClass()
        cls.binary = cls.fixture.root / 'anon-pages'
        subprocess.run(['aarch64-linux-gnu-gcc', '-O2', '-static', '-Wall', '-Wextra', '-Werror',
                        str(support.ROOT / 'tests/host/linux_x86/translated_anon_pages.c'),
                        '-o', str(cls.binary)], check=True, timeout=30)

    @classmethod
    def tearDownClass(cls):
        cls.fixture.tearDownClass()

    def setUp(self):
        self.fixture.setUp()
        self.fixture.start_writer()

    def tearDown(self):
        self.fixture.tearDown()

    def run_pages(self, pages, mode=None, extra_env=None):
        env = self.fixture.environment()
        trace_pc = 0x1000000000 + ((pages - 1) * 4096 if mode == 'file' else 0)
        env.update(IDROID_QEMU_FD_OWNERSHIP='1', IDROID_QEMU_MAP_TRACE_PC=hex(trace_pc),
                   IDROID_QEMU_SHARED_TB_PROFILE='1', IDROID_QEMU_SHARED_TB_TRACE='')
        if extra_env:
            env.update(extra_env)
        result = subprocess.run([support.QEMU, '-tb-size', '128', str(self.binary), str(pages),
                                 *([mode] if mode else [])], env=env,
                                capture_output=True, text=True, timeout=20,
                                preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_CORE, (0, 0)))
        self.assertEqual(result.returncode, 0, result.stderr[-2500:])
        self.assertEqual(result.stdout.strip(), 'ANON_PRIVATE_OK')
        self.assertRegex(result.stderr, rf'pc={trace_pc:x} image=0 generation=anonymous private=1')
        return result

    def test_anonymous_pages_execute_but_never_publish(self):
        result = self.run_pages(1024)
        self.assertNotRegex(result.stderr, r'prehit pc=1000000000\b')
        self.fixture.writer.terminate()
        self.fixture.writer.communicate(timeout=5)
        self.fixture.writer = None
        store = (self.fixture.path / 'shared_core.tb').read_bytes()
        for offset in range(4096, len(store), 4096):
            record = store[offset:offset + 4096]
            if len(record) < 4096:
                break
            length = struct.unpack_from('<I', record, 4)[0]
            key = record[16:16 + length]
            if length >= 80 and key.startswith(b'IDPRE0'):
                pc = struct.unpack_from('<Q', key, 72)[0]
                self.assertFalse(0x1000000000 <= pc < 0x1000400000,
                                 'anonymous guest PC must not enter persistent store')

    def test_overflow_stays_private_without_rescanning_for_each_unknown_pc(self):
        result = self.run_pages(9000, 'file')
        counts = re.findall(r'map_refreshes=(\d+)', result.stderr)
        self.assertTrue(counts, result.stderr[-2500:])
        self.assertLess(max(map(int, counts)), 256,
                        'unknown file PCs must not each force a full mapping scan')


if __name__ == '__main__':
    unittest.main()
