# SPDX-License-Identifier: GPL-3.0-or-later
"""Anonymous RX code stays private across pressure and self modification."""
import resource
import struct
import subprocess
import unittest

import test_qemu_shared_async as support


@unittest.skipUnless(support.QEMU, 'set IDROID_ASYNC_QEMU')
class AnonPrivateTest(unittest.TestCase):
    def test_anonymous_pages_execute_but_never_publish(self):
        fixture = support.AsyncQemuTest('test_reader_reopen_observes_warm_async_records')
        fixture.setUpClass()
        fixture.setUp()
        try:
            binary = fixture.root / 'anon-pages'
            subprocess.run(['aarch64-linux-gnu-gcc', '-O2', '-static', '-Wall', '-Wextra', '-Werror',
                            str(support.ROOT / 'tests/host/linux_x86/translated_anon_pages.c'),
                            '-o', str(binary)], check=True, timeout=30)
            fixture.start_writer()
            env = fixture.environment()
            env.update(IDROID_QEMU_FD_OWNERSHIP='1', IDROID_QEMU_MAP_TRACE_PC='0x1000000000')
            result = subprocess.run([support.QEMU, '-tb-size', '128', str(binary), '1024'],
                                    env=env, capture_output=True, text=True, timeout=20,
                                    preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_CORE, (0, 0)))
            self.assertEqual(result.returncode, 0, result.stderr[-2500:])
            self.assertEqual(result.stdout.strip(), 'ANON_PRIVATE_OK')
            self.assertRegex(result.stderr, r'pc=1000000000 image=0 generation=anonymous private=1')
            self.assertNotRegex(result.stderr, r'prehit pc=1000000000\b')
            fixture.writer.terminate()
            fixture.writer.communicate(timeout=5)
            fixture.writer = None
            store = (fixture.path / 'shared_core.tb').read_bytes()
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
        finally:
            fixture.tearDown()
            fixture.tearDownClass()


if __name__ == '__main__':
    unittest.main()
