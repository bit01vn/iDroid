#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Firmware-free checks for host thread identity and missing counters."""
import tempfile
import json
from types import SimpleNamespace
from unittest.mock import patch
import unittest
from pathlib import Path
import measure_guest_thread_activity as activity


def thread(pid=10, pid_start=100, tid=11, tid_start=101, cpu=20, wait=5):
    return {'role': 'SpringBoard', 'pid': pid, 'pid_start_ticks': pid_start,
            'tid': tid, 'tid_start_ticks': tid_start, 'cpu_ns': cpu, 'run_wait_ns': wait}


def snapshot(items):
    return {'start_ns': 1, 'end_ns': 2, 'threads': items}


def stat(start):
    return '11 (name with spaces) ' + ' '.join(['S'] + ['0'] * 18 + [str(start)]) + '\n'


class ThreadActivityTest(unittest.TestCase):
    def test_matching_generation_produces_real_deltas(self):
        result = activity.thread_deltas(snapshot([thread()]), snapshot([thread(cpu=28, wait=8)]))
        self.assertEqual(result['threads'][0]['cpu_ns'], 8)
        self.assertEqual(result['threads'][0]['run_wait_ns'], 3)
        self.assertEqual(result['missing'], [])

    def test_thread_reuse_and_disappearance_are_not_deltas(self):
        old = snapshot([thread(), thread(tid=12, tid_start=102)])
        new = snapshot([thread(tid_start=999)])
        result = activity.thread_deltas(old, new)
        self.assertEqual(result['threads'], [])
        self.assertEqual(sorted(x['reason'] for x in result['missing']),
                         ['appeared', 'disappeared', 'disappeared'])

    def test_pid_reuse_does_not_match_threads(self):
        result = activity.thread_deltas(snapshot([thread()]), snapshot([thread(pid_start=999, cpu=99)]))
        self.assertEqual(result['threads'], [])
        self.assertEqual({x['reason'] for x in result['missing']}, {'appeared', 'disappeared'})

    def test_counter_reset_is_missing_not_zero(self):
        result = activity.thread_deltas(snapshot([thread()]), snapshot([thread(cpu=19, wait=7)]))
        self.assertEqual(result['threads'], [])
        self.assertEqual(result['missing'][0]['reason'], 'counter_reset')

    def test_discovery_checks_session_generation_and_exact_roles(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            proc = root / 'proc'
            (proc / 'sys/kernel/random').mkdir(parents=True)
            (proc / 'sys/kernel/random/boot_id').write_text('boot')
            for pid, start in ((10, 100), (20, 200), (30, 300), (40, 400)):
                (proc / str(pid)).mkdir()
                (proc / str(pid) / 'stat').write_text(stat(start))
            (root / 'session.json').write_text(json.dumps({
                'gpu-host': {'pid': 30, 'start': 'boot:300'},
                'web-panel': {'pid': 40, 'start': 'other:400'}}))
            with patch.object(activity.subprocess, 'run', return_value=SimpleNamespace(
                    stdout='10 SpringBoard\n20 backboardd\n21 SpringBoard-helper\n')):
                roles, errors, boot = activity.discover(root, proc)
            self.assertEqual(boot, 'boot')
            self.assertEqual([x['role'] for x in roles], ['SpringBoard', 'backboardd', 'gpu-host'])
            self.assertEqual(errors[0]['error'], 'session_identity_mismatch')

    def test_process_and_thread_disappearance_are_explicit(self):
        with tempfile.TemporaryDirectory() as root:
            proc = Path(root)
            process = proc / '10'
            task = process / 'task' / '11'
            task.mkdir(parents=True)
            (process / 'stat').write_text(stat(100))
            (task / 'stat').write_text(stat(101))
            role = {'role': 'SpringBoard', 'pid': 10, 'pid_start_ticks': 100}
            result = activity.sample([role], proc)
            self.assertEqual(result['threads'], [])
            self.assertEqual(result['errors'][0]['tid'], 11)
            (process / 'stat').write_text(stat(999))
            result = activity.sample([role], proc)
            self.assertEqual(result['threads'], [])
            self.assertIn('process_generation_changed', result['errors'][0]['error'])


if __name__ == '__main__':
    unittest.main()
