#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Real QEMU async-store diagnostics; set IDROID_ASYNC_QEMU to isolated binary."""
import fcntl
import os
from pathlib import Path
import re
import select
import signal
import socket
import subprocess
import tempfile
import threading
import time
import unittest

ROOT = Path(__file__).resolve().parents[3]
QEMU = os.environ.get('IDROID_ASYNC_QEMU')


@unittest.skipUnless(QEMU, 'set IDROID_ASYNC_QEMU to isolated experimental binary')
class AsyncQemuTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix='idroid-qemu-async-test-')
        cls.root = Path(cls.tmp.name)
        cls.daemon = cls.root / 'writer'
        subprocess.run([str(ROOT / 'scripts/build-shared-tb-writer.sh'), str(cls.daemon)], check=True)
        for name, source in [('fork', 'translated_async_fork_fixture.c'), ('smc', 'translated_shared_tb_fixture.c'), ('map', 'translated_async_map_fixture.c'), ('capacity', 'translated_tcg_capacity.c')]:
            subprocess.run(['aarch64-linux-gnu-gcc', '-D_GNU_SOURCE', '-O2', '-static', '-pthread',
                            str(ROOT / 'tests/host/linux_x86' / source), '-o', str(cls.root / name)], check=True)
        subprocess.run(['aarch64-linux-gnu-gcc', '-nostdlib', '-static',
                        str(ROOT / 'tests/host/linux_x86/translated_precache_fixture.S'),
                        '-o', str(cls.root / 'simple')], check=True)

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
            self.writer.communicate(timeout=5)
        self.directory.cleanup()

    def start_writer(self):
        self.writer = subprocess.Popen([str(self.daemon), str(self.path)], stderr=subprocess.PIPE, text=True)
        deadline = time.monotonic() + 5
        received = bytearray()
        while b'\n' not in received and time.monotonic() < deadline:
            ready, _, _ = select.select([self.writer.stderr], [], [], max(0, deadline - time.monotonic()))
            if not ready: break
            data = os.read(self.writer.stderr.fileno(), 4096)
            if not data: break
            received.extend(data)
        if received.split(b'\n', 1)[0] != b'ready':
            if self.writer.poll() is None: self.writer.kill()
            _, errors = self.writer.communicate(timeout=5)
            self.fail(f'writer not ready: {received!r} {errors}')

    def environment(self):
        env = {k: v for k, v in os.environ.items() if not k.startswith('IDROID_QEMU_')}
        env.update(IDROID_QEMU_ASYNC_TB='1', IDROID_QEMU_ASYNC_DIR=str(self.path),
                   IDROID_QEMU_ASYNC_CORE_STORE=str(self.path / 'shared_core.tb'),
                   IDROID_QEMU_SHARED_TB_MULTI='1', IDROID_QEMU_SHARED_TB_DIR=str(self.path),
                   IDROID_QEMU_PORTABLE_TB='1', IDROID_QEMU_PRECACHE='1', IDROID_QEMU_SHARED_TB_TRACE='1')
        fallback = os.environ.get('IDROID_TEST_PRIVATE_FALLBACK_CHAIN')
        if fallback in ('1', '2'):
            env['IDROID_QEMU_PRIVATE_FALLBACK_CHAIN'] = fallback
        return env

    def run_fixture(self, name, expected, trace=False, overrides=None, pass_fds=(), stderr_devnull=False):
        log = self.path / ('strace-' + name)
        cmd = [QEMU, str(self.root / name)]
        if trace:
            cmd = ['strace', '-f', '-e', 'trace=pwrite64,ftruncate', '-o', str(log)] + cmd
        env = self.environment()
        if overrides: env.update(overrides)
        process = subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE,
                                   stderr=subprocess.DEVNULL if stderr_devnull else subprocess.PIPE,
                                   text=True, start_new_session=True, pass_fds=pass_fds)
        try:
            stdout, stderr = process.communicate(timeout=30)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.communicate(timeout=5)
            raise
        result = subprocess.CompletedProcess(cmd, process.returncode, stdout, stderr)
        self.assertEqual(result.returncode, 0, (result.stderr or '')[-3000:])
        self.assertEqual(result.stdout.strip(), expected)
        if trace:
            self.assertNotRegex(log.read_text(), r'\b(?:pwrite64|ftruncate)\(')
        return result

    def test_mapping_identity_tracks_remaps_with_guest_base(self):
        self.start_writer()
        for base in ([], ['-B', '0x2000000000']):
            env = self.environment()
            env['IDROID_QEMU_MAP_TRACE_PC'] = '0x1000000000'
            process = subprocess.Popen([QEMU, *base, str(self.root / 'map')], env=env,
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                       text=True, start_new_session=True)
            try:
                stdout, stderr = process.communicate(timeout=30)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.communicate(timeout=5)
                raise
            self.assertEqual(process.returncode, 0, stderr[-3000:])
            ids = re.search(r'MAP_IDS (\d+) (\d+)', stdout)
            self.assertIsNotNone(ids, stdout)
            images = {1: int(ids[1]), 2: int(ids[2]), 3: 0}
            self.assertNotEqual(images[1], images[2])
            stages, observed = {}, set()
            for line in stderr.splitlines():
                stage = re.search(r'MAP_STAGE pid=(\d+) expected=(\d+)', line)
                if stage:
                    stages[stage[1]] = int(stage[2])
                trace = re.search(r'idroid-map pid=(\d+) pc=\S+ image=(\d+)', line)
                if trace:
                    self.assertIn(trace[1], stages, line)
                    expected = stages[trace[1]]
                    self.assertEqual(int(trace[2]), images[expected], line)
                    observed.add(expected)
            self.assertEqual(observed, {1, 2, 3}, stderr[-3000:])

    def test_probe_and_fork_threads_signals_and_smc(self):
        result = subprocess.run([QEMU, '-idroid-async-tb-probe'], capture_output=True, text=True, timeout=5)
        self.assertEqual((result.returncode, result.stdout.strip()), (0, 'idroid-async-tb-v1'))
        self.start_writer()
        result = self.run_fixture('fork', 'ASYNC_FORK_THREADS_OK')
        counters = re.findall(r'idroid-async-tb pid=(\d+) sent=(\d+) dropped=(\d+) full=(\d+)', result.stderr)
        self.assertGreaterEqual(len(counters), 2)
        self.assertEqual(len({x[0] for x in counters}), len(counters))
        self.assertGreater(int(counters[-1][1]), 0, 'parent must retain its producer')
        self.run_fixture('smc', 'SHARED_TB_SMC_FORK_OK')

    def test_profile_is_opt_in_and_emits_summary_without_trace_logs(self):
        self.start_writer()
        profile = self.environment()
        profile.update(IDROID_QEMU_SHARED_TB_TRACE='', IDROID_QEMU_SHARED_TB_PROFILE='1')
        result = self.run_fixture('simple', 'OK', overrides=profile)
        summaries = re.findall(r'idroid-shared-tb-profile pid=\d+ kind=exit .*', result.stderr)
        self.assertTrue(summaries, result.stderr[-3000:])
        self.assertRegex(summaries[-1], r'key_calls=[1-9]\d*')
        self.assertRegex(summaries[-1], r'lookup_calls=[1-9]\d*')
        self.assertRegex(summaries[-1], r'key_thread_samples=\d+')
        self.assertRegex(summaries[-1], r'lookup_thread_samples=\d+')
        self.assertRegex(summaries[-1], r'lookup_miss_thread_samples=\d+')
        self.assertNotRegex(result.stderr, r'idroid-shared-tb (?:translate|prehit) pc=')

        disabled = self.environment()
        disabled.update(IDROID_QEMU_SHARED_TB_TRACE='', IDROID_QEMU_SHARED_TB_PROFILE='')
        result = self.run_fixture('simple', 'OK', overrides=disabled)
        self.assertNotIn('idroid-shared-tb-profile', result.stderr)

    def test_profile_reports_usable_tcg_capacity_for_requested_size(self):
        self.start_writer()
        env = self.environment()
        env.update(IDROID_QEMU_SHARED_TB_TRACE='', IDROID_QEMU_SHARED_TB_PROFILE='1')
        capacities = []
        for mib in (16, 32):
            result = subprocess.run([QEMU, '-tb-size', str(mib), str(self.root / 'simple')],
                                    env=env, capture_output=True, text=True, timeout=15)
            self.assertEqual(result.returncode, 0, result.stderr[-3000:])
            summaries = re.findall(r'idroid-shared-tb-profile pid=\d+ kind=exit .*', result.stderr)
            self.assertTrue(summaries, result.stderr[-3000:])
            capacity = int(re.search(r'tcg_thread_capacity_bytes=(\d+)', summaries[-1])[1])
            self.assertGreater(capacity, (mib - 1) * 1024 * 1024)
            self.assertLessEqual(capacity, mib * 1024 * 1024)
            self.assertRegex(summaries[-1], r'tb_flush_count_inherited=\d+')
            capacities.append(capacity)
        self.assertGreater(capacities[1], capacities[0])

    def test_foreground_roles_keep_larger_region_and_background_cap_is_opt_in(self):
        self.start_writer()
        env = self.environment()
        env.update(IDROID_QEMU_SHARED_TB_TRACE='', IDROID_QEMU_SHARED_TB_PROFILE='1',
                   IDROID_QEMU_BG_TB_MIB='64', IDROID_QEMU_FG_APPS='')
        for role, cap, extra in [('launchd', 128, []), ('SpringBoard', 128, []),
                                 ('Preferences', 128, []), ('background-test', 64, []),
                                 ('SpringBoardX', 64, []), ('background-test', 64, ['threaded'])]:
            with self.subTest(role=role):
                result = subprocess.run([QEMU, '-tb-size', '128', str(self.root / 'capacity'), role, *extra],
                                        env=env, capture_output=True, text=True, timeout=15)
                self.assertEqual((result.returncode, result.stdout.strip()),
                                 (0, 'TCG_CAPACITY_OK'), result.stderr[-3000:])
                summaries = re.findall(r'idroid-shared-tb-profile pid=\d+ kind=exit .*', result.stderr)
                self.assertTrue(summaries, result.stderr[-3000:])
                capacity = int(re.search(r'tcg_thread_capacity_bytes=(\d+)', summaries[-1])[1])
                self.assertGreater(capacity, (cap - 1) * 1024 * 1024)
                self.assertLessEqual(capacity, cap * 1024 * 1024)
        env['IDROID_QEMU_BG_TB_MIB'] = ''
        result = subprocess.run([QEMU, '-tb-size', '128', str(self.root / 'capacity'), 'background-test'],
                                env=env, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr[-3000:])
        capacity = int(re.findall(r'tcg_thread_capacity_bytes=(\d+)', result.stderr)[-1])
        self.assertGreater(capacity, 127 * 1024 * 1024)

    def test_profile_fd_routes_summary_and_invalid_setting_uses_stderr(self):
        self.start_writer()
        summary_path = self.path / 'profile.log'
        fd = os.open(summary_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            routed = self.environment()
            routed.update(IDROID_QEMU_SHARED_TB_TRACE='', IDROID_QEMU_SHARED_TB_PROFILE='1',
                          IDROID_QEMU_SHARED_TB_PROFILE_FD=str(fd))
            result = self.run_fixture('simple', 'OK', overrides=routed,
                                      pass_fds=(fd,), stderr_devnull=True)
            self.assertIsNone(result.stderr)
            self.assertRegex(summary_path.read_text(), r'idroid-shared-tb-profile pid=\d+ kind=exit ')
        finally:
            os.close(fd)

        invalid = self.environment()
        invalid.update(IDROID_QEMU_SHARED_TB_TRACE='', IDROID_QEMU_SHARED_TB_PROFILE='1',
                       IDROID_QEMU_SHARED_TB_PROFILE_FD='not-an-integer')
        result = self.run_fixture('simple', 'OK', overrides=invalid)
        self.assertRegex(result.stderr, r'idroid-shared-tb-profile pid=\d+ kind=exit ')

        closed_fd = self.environment()
        closed_fd.update(IDROID_QEMU_SHARED_TB_TRACE='', IDROID_QEMU_SHARED_TB_PROFILE='1',
                         IDROID_QEMU_SHARED_TB_PROFILE_FD='500000')
        result = self.run_fixture('simple', 'OK', overrides=closed_fd)
        self.assertRegex(result.stderr, r'idroid-shared-tb-profile pid=\d+ kind=exit ')

    def test_profile_snapshots_and_fork_counters_are_process_local(self):
        self.start_writer()
        result = self.run_fixture('fork', 'ASYNC_FORK_THREADS_OK', overrides={
            'IDROID_QEMU_SHARED_TB_TRACE': '', 'IDROID_QEMU_SHARED_TB_PROFILE': '1'})
        rows = [dict(re.findall(r'(\w+)=([^ ]+)', line))
                for line in result.stderr.splitlines()
                if line.startswith('idroid-shared-tb-profile ')]
        exits = [row for row in rows if row['kind'] == 'exit']
        snapshots = [row for row in rows if row['kind'] == 'snapshot']
        self.assertGreaterEqual(len(exits), 21, result.stderr[-3000:])
        self.assertTrue(snapshots, result.stderr[-3000:])
        parent = exits[-1]
        self.assertGreaterEqual(int(parent['key_calls']), 1024)
        self.assertTrue(all(int(row['key_calls']) < 1024 for row in exits[:-1]),
                        'short-lived fork children must not inherit parent counters')
        counts = {}
        for row in snapshots:
            call = int(row['key_calls'])
            self.assertGreaterEqual(call, 1024)
            # Relaxed cumulative loads may advance after the trigger;
            # concurrent emitters can also write snapshots out of order.
            counts[row['pid']] = counts.get(row['pid'], 0) + 1
        self.assertTrue(all(count <= 20 for count in counts.values()))
        self.assertNotRegex(result.stderr, r'idroid-shared-tb (?:translate|prehit) pc=')

    def test_reader_reopen_observes_warm_async_records(self):
        self.start_writer()
        self.run_fixture('simple', 'OK')
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and (self.path / 'shared_core.tb').stat().st_size == 4096:
            time.sleep(.01)
        self.assertGreater((self.path / 'shared_core.tb').stat().st_size, 4096)
        result = self.run_fixture('simple', 'OK')
        hits = re.findall(r'idroid-shared-tb summary prehit=(\d+)', result.stderr)
        self.assertTrue(hits and max(map(int, hits)) > 0, 'expected reader hit on reopened cache')

    def test_writer_down_never_falls_back_to_synchronous_writes(self):
        self.start_writer()
        self.writer.terminate(); self.writer.communicate(timeout=5); self.writer = None
        before = (self.path / 'shared_core.tb').read_bytes()
        self.run_fixture('smc', 'SHARED_TB_SMC_FORK_OK', trace=True)
        self.assertEqual((self.path / 'shared_core.tb').read_bytes(), before)

    def test_requested_async_with_precache_off_never_writes_synchronously(self):
        self.start_writer()
        before = (self.path / 'shared_core.tb').read_bytes()
        self.run_fixture('smc', 'SHARED_TB_SMC_FORK_OK', trace=True,
                         overrides={'IDROID_QEMU_PRECACHE': '0'})
        self.assertEqual((self.path / 'shared_core.tb').read_bytes(), before)

    def test_busy_reader_still_enqueues_and_does_not_write_synchronously(self):
        self.start_writer()
        with (self.path / 'shared_core.tb').open('rb') as file:
            fcntl.flock(file, fcntl.LOCK_EX)
            result = self.run_fixture('smc', 'SHARED_TB_SMC_FORK_OK', trace=True)
            counters = re.findall(r'idroid-async-tb pid=\d+ sent=(\d+)', result.stderr)
            self.assertTrue(counters and max(map(int, counters)) > 0, 'healthy socket should accept records')
            self.assertEqual((self.path / 'shared_core.tb').stat().st_size, 4096)
            fcntl.flock(file, fcntl.LOCK_UN)

    def test_full_socket_drops_without_blocking_guest(self):
        listener = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        listener.bind(str(self.path / 'writer.sock')); os.chmod(self.path / 'writer.sock', 0o600); listener.listen(1)
        listener.settimeout(.2)
        ready = threading.Event(); release = threading.Event()
        def hold():
            while not release.is_set():
                try: conn, _ = listener.accept()
                except socket.timeout: continue
                except OSError: return
                ready.set(); release.wait(30); conn.close(); return
        thread = threading.Thread(target=hold); thread.start()
        try:
            result = self.run_fixture('smc', 'SHARED_TB_SMC_FORK_OK', trace=True)
            self.assertTrue(ready.is_set())
            full = re.findall(r'idroid-async-tb pid=\d+ sent=\d+ dropped=\d+ full=(\d+)', result.stderr)
            self.assertTrue(full and max(map(int, full)) > 0, 'expected queue saturation')
        finally:
            release.set(); listener.close(); thread.join(timeout=5)
            self.assertFalse(thread.is_alive(), 'listener thread failed to stop')

    def test_writer_killed_while_threads_and_forks_run(self):
        self.start_writer()
        log = self.path / 'strace-writer-killed'
        process = subprocess.Popen(['strace', '-f', '-e', 'trace=pwrite64,ftruncate', '-o', str(log),
                                    QEMU, str(self.root / 'fork')], env=self.environment(),
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                   start_new_session=True)
        try:
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline and process.poll() is None:
                if (self.path / 'shared_core.tb').stat().st_size > 4096:
                    break
                time.sleep(.002)
            self.assertIsNone(process.poll(), 'fixture ended before writer stop')
            self.assertGreater((self.path / 'shared_core.tb').stat().st_size, 4096,
                               'writer did not receive a record before termination')
            self.writer.kill(); self.writer.communicate(timeout=5); self.writer = None
            out, err = process.communicate(timeout=30)
            self.assertEqual(process.returncode, 0, err[-3000:])
            self.assertEqual(out.strip(), 'ASYNC_FORK_THREADS_OK')
            self.assertNotRegex(log.read_text(), r'\b(?:pwrite64|ftruncate)\(')
        finally:
            if process.poll() is None:
                try: os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError: pass
                process.communicate(timeout=5)


if __name__ == '__main__':
    unittest.main()
