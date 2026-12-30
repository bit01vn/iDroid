#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Compile and execute the native shared-TB store/transport regression suites.

Set IDROID_TEST_SANITIZERS=1 for ASan/UBSan. These tests need ordinary local
Unix sockets and fork support; a sandbox denying those operations cannot run
the complete suite. No firmware, guest session or persistent cache is used.
"""
import os
from pathlib import Path
import shlex
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[3]


class SharedTbStoreTest(unittest.TestCase):
    def test_native_suites(self):
        compiler = shlex.split(os.environ.get('CC', 'cc'))
        flags = ['-std=gnu11', '-O1', '-g', '-Wall', '-Wextra', '-Werror',
                 '-pthread', '-I', str(ROOT)]
        if os.environ.get('IDROID_TEST_SANITIZERS') == '1':
            flags += ['-fsanitize=address,undefined', '-fno-omit-frame-pointer']
        with tempfile.TemporaryDirectory(prefix='idroid-tb-regression-') as directory:
            for name in ('store', 'concurrency', 'try_find', 'reader_open',
                         'recovery', 'async_writer'):
                with self.subTest(suite=name):
                    binary = str(Path(directory) / name)
                    sources = [str(ROOT / f'tests/host/linux_x86/shared_tb_{name}_test.c'),
                               str(ROOT / 'tools/linux_x86/shared_tb/store.c')]
                    extra = []
                    if name == 'async_writer':
                        sources.append(str(ROOT / 'tools/linux_x86/shared_tb/async_writer.c'))
                    if name == 'try_find':
                        extra += ['-Wl,--wrap=open', '-Wl,--wrap=flock']
                    if name == 'recovery':
                        extra.append('-Wl,--wrap=pwrite')
                    subprocess.run(compiler + flags + sources + extra + ['-o', binary],
                                   check=True, timeout=60)
                    subprocess.run([binary], check=True, timeout=45)


if __name__ == '__main__':
    unittest.main()
