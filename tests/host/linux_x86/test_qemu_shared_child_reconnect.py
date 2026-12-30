# SPDX-License-Identifier: GPL-3.0-or-later
"""Fork descendants publish fresh code with independent async connections."""
import importlib.util
import os
from pathlib import Path
import re
import socket
import signal
import subprocess
import unittest

spec = importlib.util.spec_from_file_location('async_support', Path(__file__).with_name('test_qemu_shared_async.py'))
support = importlib.util.module_from_spec(spec)
spec.loader.exec_module(support)


@unittest.skipUnless(os.environ.get('IDROID_ASYNC_QEMU'), 'set IDROID_ASYNC_QEMU')
class ChildReconnectTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture = support.AsyncQemuTest('test_reader_reopen_observes_warm_async_records')
        cls.fixture.setUpClass()
        subprocess.run(['aarch64-linux-gnu-gcc', '-O2', '-static',
                        str(support.ROOT / 'tests/host/linux_x86/translated_async_child_reconnect.c'),
                        '-o', str(cls.fixture.root / 'child-reconnect')], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.fixture.tearDownClass()

    def setUp(self):
        self.fixture.setUp()

    def tearDown(self):
        self.fixture.tearDown()

    def run_child(self, trace=False):
        command = [support.QEMU, str(self.fixture.root / 'child-reconnect')]
        tracefile = self.fixture.path / 'writes.trace'
        if trace:
            command = ['strace', '-f', '-e', 'trace=pwrite64,ftruncate', '-o', str(tracefile)] + command
        process = subprocess.Popen(command, env=self.fixture.environment(),
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   text=True, start_new_session=True)
        try:
            stdout, stderr = process.communicate(timeout=30)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.communicate(timeout=5)
            raise
        result = subprocess.CompletedProcess(command, process.returncode, stdout, stderr)
        self.assertEqual(result.returncode, 0, result.stderr[-3000:])
        self.assertIn('CHILD_RECONNECT_OK', result.stdout)
        pids = {kind: pid for kind, pid in re.findall(r'(PARENT|CHILD|GRANDCHILD) (\d+)', result.stdout)}
        self.assertEqual(set(pids), {'PARENT', 'CHILD', 'GRANDCHILD'})
        attempts = re.findall(r'idroid-async-reconnect pid=(\d+) connected=(\d+)', result.stderr)
        self.assertEqual({pid for pid, _ in attempts}, {pids['CHILD'], pids['GRANDCHILD']}, result.stderr)
        self.assertEqual(len(attempts), 2, result.stderr)
        counters = {pid: int(sent) for pid, sent in
                    re.findall(r'idroid-async-tb pid=(\d+) sent=(\d+)', result.stderr)}
        if trace:
            self.assertNotRegex(tracefile.read_text(), r'\b(?:pwrite64|ftruncate)\(')
        return pids, attempts, counters

    def test_independent_child_and_parent_publish(self):
        self.fixture.start_writer()
        pids, attempts, counters = self.run_child()
        self.assertTrue(all(connected == '1' for _, connected in attempts))
        for pid in pids.values():
            self.assertGreater(counters.get(pid, 0), 0, (pids, counters))

    def test_saturated_listener_one_attempt_no_fallback(self):
        listener = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        sockpath = str(self.fixture.path / 'writer.sock')
        listener.bind(sockpath)
        os.chmod(sockpath, 0o600)
        listener.listen(0)
        blocker = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        try:
            blocker.connect(sockpath)  # Occupy the only pending accept slot.
            pids, attempts, counters = self.run_child(trace=True)
            self.assertTrue(all(connected == '0' for _, connected in attempts))
            self.assertFalse(any(counters.values()))
        finally:
            blocker.close()
            listener.close()

    def test_missing_writer_one_attempt_no_fallback(self):
        pids, attempts, counters = self.run_child(trace=True)
        self.assertTrue(all(connected == '0' for _, connected in attempts))
        self.assertFalse(any(counters.values()))
        self.assertFalse((self.fixture.path / 'shared_core.tb').exists())


if __name__ == '__main__':
    unittest.main()
