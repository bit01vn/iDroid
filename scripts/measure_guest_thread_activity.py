#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Sample host thread CPU and runnable wait for a running iDroid session.

Counters include both guest and translator work; they do not distinguish them.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import time


def start_ticks(stat):
    # After the final ')', the first item is field 3 (state); starttime is 22.
    return int(stat.rsplit(') ', 1)[1].split()[19])


def discover(session, proc=Path('/proc')):
    roles = {'SpringBoard': [], 'backboardd': []}
    errors = []
    try:
        ps = subprocess.run(['ps', '-u', str(os.getuid()), '-o', 'pid=,comm='],
                            capture_output=True, text=True, check=True, timeout=3)
        for line in ps.stdout.splitlines():
            parts = line.split(None, 1)
            if len(parts) == 2 and parts[1] in roles and parts[0].isdigit():
                roles[parts[1]].append(int(parts[0]))
    except (OSError, subprocess.SubprocessError) as error:
        errors.append({'source': 'ps', 'error': str(error)})
    try:
        metadata = json.loads((session / 'session.json').read_text())
        if not isinstance(metadata, dict):
            raise ValueError('session metadata is not an object')
    except (OSError, ValueError) as error:
        metadata = {}
        errors.append({'source': 'session.json', 'error': str(error)})
    try:
        boot_id = (proc / 'sys/kernel/random/boot_id').read_text().strip()
    except OSError as error:
        boot_id = None
        errors.append({'source': 'boot_id', 'error': str(error)})
    discovered = []
    for role in ('SpringBoard', 'backboardd', 'gpu-host', 'web-panel'):
        if role in roles:
            pids = roles[role]
            if len(pids) != 1:
                errors.append({'role': role, 'error': 'missing_or_ambiguous_process', 'pids': pids})
                continue
            pid, expected = pids[0], None
        else:
            item = metadata.get(role, {})
            if not isinstance(item, dict):
                item = {}
            pid, expected = item.get('pid'), item.get('start')
            if not isinstance(pid, int) or not isinstance(expected, str):
                errors.append({'role': role, 'error': 'missing_session_identity'})
                continue
        try:
            start = start_ticks((proc / str(pid) / 'stat').read_text())
            if expected is not None and (boot_id is None or expected != f'{boot_id}:{start}'):
                raise ValueError('session_identity_mismatch')
            discovered.append({'role': role, 'pid': pid, 'pid_start_ticks': start})
        except (OSError, ValueError, IndexError) as error:
            errors.append({'role': role, 'pid': pid, 'error': str(error)})
    return discovered, errors, boot_id


def sample(roles, proc=Path('/proc')):
    begin = time.monotonic_ns()
    records, errors = [], []
    for role in roles:
        pid = role['pid']
        base = proc / str(pid)
        try:
            if start_ticks((base / 'stat').read_text()) != role['pid_start_ticks']:
                raise ValueError('process_generation_changed')
            threads = list((base / 'task').iterdir())
        except (OSError, ValueError, IndexError) as error:
            errors.append({'role': role['role'], 'pid': pid, 'error': str(error)})
            continue
        for thread in threads:
            if not thread.name.isdigit():
                continue
            try:
                before = start_ticks((thread / 'stat').read_text())
                sched = (thread / 'schedstat').read_text().split()
                cpu, wait = int(sched[0]), int(sched[1])
                after = start_ticks((thread / 'stat').read_text())
                if before != after:
                    raise ValueError('thread_generation_changed')
                records.append({**role, 'tid': int(thread.name), 'tid_start_ticks': before,
                                'cpu_ns': cpu, 'run_wait_ns': wait})
            except (OSError, ValueError, IndexError) as error:
                errors.append({'role': role['role'], 'pid': pid, 'tid': int(thread.name),
                               'error': str(error)})
        try:
            if start_ticks((base / 'stat').read_text()) != role['pid_start_ticks']:
                raise ValueError('process_generation_changed')
        except (OSError, ValueError, IndexError) as error:
            records = [x for x in records if x['pid'] != pid]
            errors.append({'role': role['role'], 'pid': pid, 'error': str(error)})
    return {'start_ns': begin, 'end_ns': time.monotonic_ns(), 'threads': records, 'errors': errors}


def thread_deltas(previous, current):
    def key(x):
        return (x['role'], x['pid'], x['pid_start_ticks'], x['tid'], x['tid_start_ticks'])
    old = {key(x): x for x in previous['threads']}
    new = {key(x): x for x in current['threads']}
    deltas, missing = [], []
    for identity in sorted(old.keys() | new.keys()):
        a, b = old.get(identity), new.get(identity)
        ident = dict(zip(('role', 'pid', 'pid_start_ticks', 'tid', 'tid_start_ticks'), identity))
        if a is None or b is None:
            missing.append({**ident, 'reason': 'appeared' if a is None else 'disappeared'})
        elif b['cpu_ns'] < a['cpu_ns'] or b['run_wait_ns'] < a['run_wait_ns']:
            missing.append({**ident, 'reason': 'counter_reset'})
        else:
            deltas.append({**ident, 'cpu_ns': b['cpu_ns'] - a['cpu_ns'],
                           'run_wait_ns': b['run_wait_ns'] - a['run_wait_ns']})
    return {'from_start_ns': previous['start_ns'], 'to_end_ns': current['end_ns'],
            'threads': deltas, 'missing': missing}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--duration', type=float, required=True)
    parser.add_argument('--interval', type=float, default=.2)
    parser.add_argument('--session-dir', type=Path, default=Path('/tmp/idroid-x86-session'))
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--ready-file', type=Path, help='create exclusively after the first sample')
    args = parser.parse_args()
    if not (0 < args.duration <= 3600 and .05 <= args.interval <= args.duration):
        parser.error('duration must be at most 3600 s; interval must be between 0.05 s and duration')
    args.out.parent.mkdir(parents=True, exist_ok=True)
    output_file = args.out.open('x')
    wall_start, cpu_start = time.monotonic_ns(), time.process_time_ns()
    roles, errors, boot_id = discover(args.session_dir)
    samples = []
    deadline = time.monotonic_ns() + int(args.duration * 1e9)
    while time.monotonic_ns() < deadline:
        samples.append(sample(roles))
        if len(samples) == 1 and args.ready_file is not None:
            with args.ready_file.open('x') as ready:
                json.dump({'sample_start_ns': samples[0]['start_ns'],
                           'sample_end_ns': samples[0]['end_ns'], 'roles': roles,
                           'discovery_errors': errors, 'sample_errors': samples[0]['errors'],
                           'thread_count': len(samples[0]['threads'])}, ready)
        remaining = (deadline - time.monotonic_ns()) / 1e9
        if remaining > 0:
            time.sleep(min(args.interval, remaining))
    output = {'schema_version': 1, 'boot_id': boot_id, 'roles': roles, 'discovery_errors': errors,
              'duration_requested_s': args.duration, 'interval_requested_s': args.interval,
              'samples': samples, 'deltas': [thread_deltas(a, b) for a, b in zip(samples, samples[1:])],
              'sampler_process_cpu_ns': time.process_time_ns() - cpu_start,
              'sampler_wall_ns': time.monotonic_ns() - wall_start,
              'overhead_scope': 'sampler process only; excludes ps subprocess'}
    with output_file:
        json.dump(output, output_file, indent=2)
        output_file.write('\n')


if __name__ == '__main__':
    main()
