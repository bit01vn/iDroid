#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Focused file-generation lease checks for an isolated async QEMU candidate."""
import os
from pathlib import Path
import re
import resource
import select
import signal
import shutil
import struct
import subprocess
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[3]
QEMU = os.environ.get('IDROID_ASYNC_QEMU')
SETARCH = shutil.which('setarch')


@unittest.skipUnless(QEMU and SETARCH, 'set IDROID_ASYNC_QEMU and provide setarch for stable test mappings')
class FileGenerationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix='idroid-qemu-file-generation-')
        cls.root = Path(cls.tmp.name)
        cls.daemon = cls.root / 'writer'
        cls.fixture = cls.root / 'file-generation'
        subprocess.run([str(ROOT / 'scripts/build-shared-tb-writer.sh'), str(cls.daemon)], check=True)
        subprocess.run(['aarch64-linux-gnu-gcc', '-O2', '-static',
                        str(ROOT / 'tests/host/linux_x86/translated_file_generation_fixture.c'),
                        '-o', str(cls.fixture)], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(dir=self.root)
        self.path = Path(self.directory.name)
        backing_dir = os.environ.get('IDROID_ASYNC_FILE_GENERATION_DIR')
        self.backing_directory = tempfile.TemporaryDirectory(dir=backing_dir) if backing_dir else None
        self.backing_path = Path(self.backing_directory.name) if self.backing_directory else self.path
        self.writer = None

    def tearDown(self):
        if self.writer and self.writer.poll() is None:
            self.writer.terminate()
            try:
                self.writer.communicate(timeout=3)
            except subprocess.TimeoutExpired:
                self.writer.kill()
                self.writer.communicate(timeout=3)
        if self.backing_directory:
            self.backing_directory.cleanup()
        self.directory.cleanup()

    def start_writer(self):
        self.writer = subprocess.Popen([str(self.daemon), str(self.path)],
                                       stderr=subprocess.PIPE, text=True)
        ready, _, _ = select.select([self.writer.stderr], [], [], 5)
        line = self.writer.stderr.readline().strip() if ready else ''
        self.assertEqual(line, 'ready', f'writer did not become ready: {line!r}')

    def environment(self, trace_pc='0x1000000000'):
        env = {k: v for k, v in os.environ.items() if not k.startswith('IDROID_QEMU_')}
        env.update(IDROID_QEMU_ASYNC_TB='1', IDROID_QEMU_ASYNC_DIR=str(self.path),
                   IDROID_QEMU_ASYNC_CORE_STORE=str(self.path / 'shared_core.tb'),
                   IDROID_QEMU_SHARED_TB_MULTI='1', IDROID_QEMU_SHARED_TB_DIR=str(self.path),
                   IDROID_QEMU_PORTABLE_TB='1', IDROID_QEMU_PRECACHE='1',
                   IDROID_QEMU_SHARED_TB_TRACE='1', IDROID_QEMU_MAP_TRACE_PC=trace_pc)
        if os.environ.get('IDROID_TEST_FD_OWNERSHIP') == '1':
            env['IDROID_QEMU_FD_OWNERSHIP'] = '1'
        return env

    def run_fixture(self, paths, trace_pc='0x1000000000', nofile=None):
        def lower_nofile():
            if nofile is not None:
                resource.setrlimit(resource.RLIMIT_NOFILE, (nofile, nofile))
        command = [SETARCH, os.uname().machine, '-R', QEMU,
                   '-B', '0x2000000000', str(self.fixture), *map(str, paths)]
        process = subprocess.Popen(command,
                                   env=self.environment(trace_pc), stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, text=True, start_new_session=True,
                                   preexec_fn=lower_nofile if nofile is not None else None)
        try:
            stdout, stderr = process.communicate(timeout=30)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.communicate(timeout=5)
            raise
        self.assertEqual(process.returncode, 0, stderr[-2000:])
        self.assertEqual(stdout.strip(), f'FILE_GENERATION_OK {len(paths)}')
        return stderr

    def run_repeat_fixture(self, path, count, trace_pc):
        command = [SETARCH, os.uname().machine, '-R', QEMU,
                   '-B', '0x2000000000', str(self.fixture), '--repeat', str(count), str(path)]
        process = subprocess.Popen(command,
                                   env=self.environment(trace_pc), stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, text=True, start_new_session=True)
        try:
            stdout, stderr = process.communicate(timeout=30)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.communicate(timeout=5)
            raise
        self.assertEqual(process.returncode, 0, stderr[-2000:])
        self.assertEqual(stdout.strip(), 'FILE_GENERATION_OVERFLOW_OK')
        return stderr

    def wait_store_stable(self):
        store = self.path / 'shared_core.tb'
        deadline = time.monotonic() + 3
        previous = -1
        stable_since = None
        while time.monotonic() < deadline:
            size = store.stat().st_size
            if size == previous:
                stable_since = stable_since or time.monotonic()
                if time.monotonic() - stable_since >= .15:
                    return size
            else:
                previous = size
                stable_since = None
            time.sleep(.01)
        return store.stat().st_size

    def generation_record_count(self, generation):
        """Count IDPRE005 packed records with this exact file metadata tuple."""
        store = (self.path / 'shared_core.tb').read_bytes()
        self.assertEqual(store[:4], b'IDTP', 'expected packed shared-TB store')
        count = 0
        record_size = 4096
        for offset in range(4096, len(store), record_size):
            record = store[offset:offset + record_size]
            if len(record) != record_size:
                break
            key_length = struct.unpack_from('<I', record, 4)[0]
            if key_length < 432 or key_length > record_size - 16:
                continue
            key = record[16:16 + key_length]
            if key[:8] != b'IDPRE005':
                continue
            values = struct.unpack_from('<QQQqqqq', key, 376)
            if values == generation:
                count += 1
        return count

    @staticmethod
    def stat_generation(path):
        st = path.stat()
        return (st.st_dev, st.st_ino, st.st_size,
                st.st_mtime_ns // 1_000_000_000, st.st_mtime_ns % 1_000_000_000,
                st.st_ctime_ns // 1_000_000_000, st.st_ctime_ns % 1_000_000_000)

    def test_same_file_warm_reuse_and_metadata_mutation_changes_generation(self):
        self.start_writer()
        backing = self.backing_path / 'backing.bin'
        code = struct.pack('<II', 0x528000e0, 0xd65f03c0)  # mov w0, #7; ret
        backing.write_bytes(code + bytes(4096 - len(code)))

        first = self.run_fixture([backing])
        first_generation = self.stat_generation(backing)
        first_gen = re.search(r'generation=tracked size=\d+ mtime=[^ ]+ ctime=[^\n]+', first)
        self.assertIsNotNone(first_gen, first[-2000:])
        self.wait_store_stable()
        first_records = self.generation_record_count(first_generation)
        self.assertGreater(first_records, 0, 'first mapping should publish an IDPRE005 record')

        warm = self.run_fixture([backing])
        warm_gen = re.search(r'generation=tracked size=\d+ mtime=[^ ]+ ctime=[^\n]+', warm)
        self.assertIsNotNone(warm_gen, warm[-2000:])
        self.assertEqual(first_gen.group(0), warm_gen.group(0), 'unchanged mapping generation must remain stable')
        self.assertTrue(re.search(r'idroid-shared-tb prehit pc=1000000000\b', warm),
                        'unchanged mapped PC did not hit its shared record')
        self.wait_store_stable()
        self.assertEqual(self.generation_record_count(first_generation), first_records,
                         'unchanged mapped PC should not append a duplicate generation record')

        # Change bytes outside the translated 256-byte window through a distinct
        # descriptor. The TB code remains identical while the file generation moves.
        fd = os.open(backing, os.O_WRONLY)
        try:
            os.pwrite(fd, b'G', 2048)
        finally:
            os.close(fd)
        st = backing.stat()
        os.utime(backing, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
        changed_generation = self.stat_generation(backing)
        changed = self.run_fixture([backing])
        changed_gen = re.search(r'generation=tracked size=\d+ mtime=[^ ]+ ctime=[^\n]+', changed)
        self.assertIsNotNone(changed_gen, changed[-2000:])
        self.assertNotEqual(first_gen.group(0), changed_gen.group(0))
        self.assertFalse(re.search(r'idroid-shared-tb prehit pc=1000000000\b', changed),
                         'changed backing generation hit at the mapped PC')
        self.wait_store_stable()
        self.assertGreater(self.generation_record_count(changed_generation), 0,
                           'changed generation should publish a new mapped-PC key')

    def test_lease_cap_fails_closed_after_descriptor_headroom_limit(self):
        self.start_writer()
        paths = []
        code = struct.pack('<II', 0x528000e0, 0xd65f03c0)
        for i in range(16):
            path = self.backing_path / f'backing-{i}.bin'
            path.write_bytes(code + bytes(4096 - len(code)))
            paths.append(path)
        trace_pc = hex(0x1000000000 + (len(paths) - 1) * 0x10000)
        stderr = self.run_fixture(paths, trace_pc=trace_pc, nofile=64)
        self.assertTrue(re.search(r'generation=unavailable', stderr),
                        'lease exhaustion did not make the mapped file private-only')

    def test_map_cache_overflow_fails_closed_instead_of_treating_file_as_anonymous(self):
        self.start_writer()
        backing = self.backing_path / 'overflow.bin'
        code = struct.pack('<II', 0x528000e0, 0xd65f03c0)
        backing.write_bytes(code + bytes(4096 - len(code)))
        count = 2100  # exceeds IDROID_MAP_CACHE_MAX=2048 file-backed VMAs
        trace_pc = hex(0x1000000000 + (count - 1) * 0x10000)
        stderr = self.run_repeat_fixture(backing, count, trace_pc)
        self.assertTrue(re.search(r'image=0 generation=anonymous private=1', stderr),
                        'a file VMA omitted by the bounded maps cache was not private')


if __name__ == '__main__':
    unittest.main()
