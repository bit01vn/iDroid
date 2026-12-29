#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Real exec/socket lifecycle checks for the standalone writer."""
import ctypes
import array
import os
from pathlib import Path
import select
import signal
import socket
import subprocess
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[3]


class WriterDaemonTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.base = Path(cls.temp.name)
        cls.binary = cls.base / 'writer'
        cls.lib = cls.base / 'client.so'
        subprocess.run([str(ROOT / 'scripts/build-shared-tb-writer.sh'), str(cls.binary)], check=True)
        subprocess.run(['cc', '-shared', '-fPIC', '-O2', '-pthread',
                        str(ROOT / 'tools/linux_x86/shared_tb/async_writer.c'),
                        str(ROOT / 'tools/linux_x86/shared_tb/store.c'), '-o', str(cls.lib)], check=True)
        cls.api = ctypes.CDLL(str(cls.lib), use_errno=True)
        cls.api.tb_async_connect.argtypes = [ctypes.c_char_p]
        cls.api.tb_async_stop.argtypes = [ctypes.c_int, ctypes.c_uint, ctypes.POINTER(ctypes.c_int)]
        cls.api.tb_async_submit.argtypes = [ctypes.c_int, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_size_t,
                                            ctypes.c_void_p, ctypes.c_size_t]

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def directory(self):
        return tempfile.TemporaryDirectory(dir=self.base)

    def start(self, directory, store=None):
        command = [str(self.binary), directory]
        if store is not None:
            command.append(str(store))
        p = subprocess.Popen(command, stderr=subprocess.PIPE, text=True)
        ready, _, _ = select.select([p.stderr], [], [], 5)
        self.assertTrue(ready, 'writer did not start')
        self.assertEqual(p.stderr.readline().strip(), 'ready')
        return p

    def test_real_exec_multi_client_fork_close_and_shutdown(self):
        with self.directory() as directory:
            process = self.start(directory)
            try:
                fd = self.api.tb_async_connect(os.fsencode(directory))
                self.assertGreaterEqual(fd, 0)
                self.assertFalse(os.get_inheritable(fd))
                self.assertTrue(os.get_blocking(fd) is False)
                child = os.fork()
                if not child:
                    os.close(fd)
                    os._exit(0)
                self.assertEqual(os.waitpid(child, 0)[1], 0)
                self.assertEqual(self.api.tb_async_submit(fd, 0, b'a', 1, b'one', 3), 0)
                fd2 = self.api.tb_async_connect(os.fsencode(directory))
                self.assertGreaterEqual(fd2, 0)
                self.assertEqual(self.api.tb_async_submit(fd2, 0, b'b', 1, b'two', 3), 0)
                os.close(fd2)
                os.close(fd)
                time.sleep(.1)
                process.send_signal(signal.SIGTERM)
                _, errors = process.communicate(timeout=3)
                self.assertEqual(process.returncode, 0, errors)
                self.assertIn('stored=2', errors)
                self.assertIn('loss_possible=1', errors)
                self.assertEqual((Path(directory) / 'shared_core.tb').stat().st_size, 4096 * 3)
                self.assertFalse((Path(directory) / 'writer.sock').exists())
            finally:
                if process.poll() is None:
                    process.kill(); process.wait(timeout=3)

    def test_restart_recovers_only_uncommitted_tail(self):
        with self.directory() as directory:
            process = self.start(directory)
            fd = self.api.tb_async_connect(os.fsencode(directory))
            self.assertGreaterEqual(fd, 0)
            self.assertEqual(self.api.tb_async_submit(fd, 0, b'a', 1, b'b', 1), 0)
            os.close(fd)
            time.sleep(.1)
            process.send_signal(signal.SIGTERM)
            process.communicate(timeout=3)
            self.assertEqual(process.returncode, 0)
            path = Path(directory) / 'shared_core.tb'
            before = path.read_bytes()
            with path.open('ab') as file:
                file.write(bytes(33))
            process = self.start(directory)
            try:
                self.assertEqual(path.read_bytes(), before)
                process.send_signal(signal.SIGTERM)
                process.communicate(timeout=3)
                self.assertEqual(process.returncode, 0)
            finally:
                if process.poll() is None:
                    process.kill(); process.wait(timeout=3)

    def test_separate_socket_directories_recover_same_persistent_store(self):
        with self.directory() as first, self.directory() as second, self.directory() as parent:
            store = Path(parent) / 'cache.tb'
            process = self.start(first, store)
            fd = self.api.tb_async_connect(os.fsencode(first))
            self.assertGreaterEqual(fd, 0)
            self.assertEqual(self.api.tb_async_submit(fd, 0, b'a', 1, b'one', 3), 0)
            os.close(fd); time.sleep(.1)
            process.send_signal(signal.SIGTERM); process.communicate(timeout=3)
            self.assertEqual(process.returncode, 0)
            original = store.read_bytes()
            with store.open('ab') as file:
                file.write(bytes(33))
            process = self.start(second, store)
            try:
                self.assertEqual(store.read_bytes(), original)
                fd = self.api.tb_async_connect(os.fsencode(second))
                self.assertGreaterEqual(fd, 0)
                self.assertEqual(self.api.tb_async_submit(fd, 0, b'b', 1, b'two', 3), 0)
                os.close(fd); time.sleep(.1)
                process.send_signal(signal.SIGTERM); process.communicate(timeout=3)
                self.assertEqual(process.returncode, 0)
                self.assertEqual(store.stat().st_size, len(original) + 4096)
                self.assertEqual(store.read_bytes()[:len(original)], original)
            finally:
                if process.poll() is None:
                    process.kill(); process.wait(timeout=3)

    def test_corrupt_persistent_store_is_preserved_on_open_failure(self):
        with self.directory() as socket_dir, self.directory() as parent:
            store = Path(parent) / 'cache.tb'
            store.write_bytes(b'corrupt-store')
            os.chmod(store, 0o600)
            result = subprocess.run([str(self.binary), socket_dir, str(store)], capture_output=True, timeout=3)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(store.read_bytes(), b'corrupt-store')
            self.assertFalse((Path(socket_dir) / 'writer.sock').exists())

    def test_persistent_store_rejects_unsafe_parent_and_symlinks(self):
        with self.directory() as socket_dir, self.directory() as parent:
            path = Path(parent) / 'cache.tb'
            os.chmod(parent, 0o770)
            result = subprocess.run([str(self.binary), socket_dir, str(path)], capture_output=True, timeout=3)
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(path.exists())
            os.chmod(parent, 0o700)
            alias = self.base / 'unsafe-parent-link'
            alias.symlink_to(parent)
            try:
                result = subprocess.run([str(self.binary), socket_dir, str(alias / 'cache.tb')], capture_output=True, timeout=3)
                self.assertNotEqual(result.returncode, 0)
            finally:
                alias.unlink()
            target = Path(parent) / 'target'
            target.write_bytes(b'unchanged')
            path.symlink_to(target)
            result = subprocess.run([str(self.binary), socket_dir, str(path)], capture_output=True, timeout=3)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(target.read_bytes(), b'unchanged')

    def test_malformed_packets_and_normal_parent_stop(self):
        with self.directory() as directory:
            process = self.start(directory)
            try:
                client = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
                client.connect(str(Path(directory) / 'writer.sock'))
                client.send(b'x' * 5000)
                client.sendmsg([b'x'], [(socket.SOL_SOCKET, socket.SCM_RIGHTS,
                                         array.array('i', [client.fileno()]))])
                self.assertEqual(self.api.tb_async_submit(client.fileno(), 1, b'k', 1, b'v', 1), 0)
                client.close()
                time.sleep(.1)
                status = ctypes.c_int(-1)
                pidfd = os.pidfd_open(process.pid)
                self.assertEqual(self.api.tb_async_stop(pidfd, 2000, ctypes.byref(status)), 0)
                os.close(pidfd)
                self.assertTrue(os.WIFEXITED(status.value))
                self.assertEqual(os.WEXITSTATUS(status.value), 0)
                process.returncode = 0
                errors = process.stderr.read(); process.stderr.close()
                self.assertIn('rejected=3', errors)
            finally:
                if process.poll() is None:
                    process.kill(); process.wait(timeout=3)

    def test_stop_rejects_nonchild_without_signalling(self):
        status = ctypes.c_int(-1)
        pidfd = os.pidfd_open(os.getpid())
        self.assertEqual(self.api.tb_async_stop(pidfd, 10, ctypes.byref(status)), -1)
        os.close(pidfd)
        self.assertEqual(ctypes.get_errno(), 10)  # ECHILD

    def test_stale_reaped_pidfd_does_not_signal_another_child(self):
        old = os.fork()
        if old == 0:
            os._exit(0)
        pidfd = os.pidfd_open(old)
        os.waitpid(old, 0)
        other = os.fork()
        if other == 0:
            time.sleep(10)
            os._exit(0)
        try:
            status = ctypes.c_int(-1)
            self.assertEqual(self.api.tb_async_stop(pidfd, 10, ctypes.byref(status)), -1)
            self.assertEqual(ctypes.get_errno(), 10)  # ECHILD: already reaped
            os.kill(other, 0)
        finally:
            os.close(pidfd)
            os.kill(other, signal.SIGKILL)
            os.waitpid(other, 0)

    def test_parent_deadline_kills_stalled_child(self):
        with self.directory() as directory:
            process = self.start(directory)
            try:
                os.kill(process.pid, signal.SIGSTOP)
                status = ctypes.c_int(-1)
                before = time.monotonic()
                pidfd = os.pidfd_open(process.pid)
                self.assertEqual(self.api.tb_async_stop(pidfd, 100, ctypes.byref(status)), 1)
                os.close(pidfd)
                self.assertLess(time.monotonic() - before, 1)
                _, status_value = os.waitpid(process.pid, 0)
                self.assertTrue(os.WIFSIGNALED(status_value))
                self.assertEqual(os.WTERMSIG(status_value), signal.SIGKILL)
                process.returncode = -signal.SIGKILL
                process.stderr.close()
            finally:
                if process.poll() is None:
                    process.kill(); process.wait(timeout=3)

    def test_replacement_socket_path_is_never_unlinked(self):
        with self.directory() as directory:
            process = self.start(directory)
            try:
                path = Path(directory) / 'writer.sock'
                path.rename(Path(directory) / 'old.sock')
                path.write_text('replacement')
                process.send_signal(signal.SIGTERM)
                _, errors = process.communicate(timeout=3)
                self.assertEqual(process.returncode, 0, errors)
                self.assertEqual(path.read_text(), 'replacement')
            finally:
                if process.poll() is None:
                    process.kill(); process.wait(timeout=3)

    def test_refuses_nonprivate_store_and_directory_symlink(self):
        with self.directory() as directory:
            link = self.base / 'directory-link'
            link.symlink_to(directory)
            try:
                self.assertNotEqual(subprocess.run([str(self.binary), str(link)], capture_output=True, timeout=3).returncode, 0)
            finally:
                link.unlink()
            path = Path(directory) / 'shared_core.tb'
            path.write_bytes(b'unchanged')
            os.chmod(path, 0o644)
            self.assertNotEqual(subprocess.run([str(self.binary), directory], capture_output=True, timeout=3).returncode, 0)
            self.assertEqual(path.read_bytes(), b'unchanged')
            self.assertFalse((Path(directory) / 'writer.sock').exists())

    def test_refuses_untrusted_directory_and_existing_socket_path(self):
        with self.directory() as directory:
            os.chmod(directory, 0o755)
            p = subprocess.run([str(self.binary), directory], capture_output=True, timeout=3)
            self.assertNotEqual(p.returncode, 0)
            os.chmod(directory, 0o700)
            path = Path(directory) / 'writer.sock'
            path.write_text('foreign')
            p = subprocess.run([str(self.binary), directory], capture_output=True, timeout=3)
            self.assertNotEqual(p.returncode, 0)
            self.assertEqual(path.read_text(), 'foreign')


if __name__ == '__main__':
    unittest.main()
