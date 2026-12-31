# SPDX-License-Identifier: GPL-3.0-or-later
"""Emit conservative 5-second F-to-A SpringBoard main-thread profile windows.

Only complete sampling intervals contained in a window are summed. Boundary gaps
and missing samples are not interpolated. Output is observational, not causal.
"""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
import sys

WINDOW_NS = 5_000_000_000
FIELDS = ("run_id", "phase", "window_start_ns", "window_end_ns", "window_duration_ns",
          "covered_ns", "runtime_ns", "runqueue_ns", "residual_ns", "max_interval_ns",
          "wchan_snapshot_counts", "ctxt_switches", "faults", "worker_threads_summary", "evidence")


def read_json(path):
    try:
        value = json.loads(path.read_text())
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError, UnicodeError):
        return {}


def nested(obj, *keys):
    for key in keys:
        if not isinstance(obj, dict):
            return None
        obj = obj.get(key)
    return obj


def integer(value):
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def timeline(directory):
    result = read_json(directory / 'result.json')
    obs = read_json(directory / 'observation.json')
    summary = read_json(directory / 'metrics.jsonl.summary.json')
    t0 = result.get('start_ns')
    if not integer(t0) or obs.get('start_ns') != t0 or nested(summary, 'window_monotonic_ns', 'start') != t0:
        raise ValueError('missing or mismatched start timestamps')
    frame = nested(summary, 'frames', 'first_fresh_frame_monotonic_ns')
    a = nested(obs, 'a', 'confirmed', 'published_ns')
    if not integer(frame) or not integer(a) or not t0 <= frame <= a:
        raise ValueError('missing or invalid frame 1 / Home A timestamps')
    milestones = summary.get('boot_milestones')
    return {'start_ns': t0, 'session_start_command_ns': result.get('session_start_command_ns'),
            'frame_1_encode_ns': frame, 'home_a_published_ns': a,
            'home_a_confirmation_observed_ns': nested(obs, 'a', 'confirmation_observed_ns'),
            'swipe_dispatch_ns': nested(obs, 'swipe', 'dispatch_ns'),
            'home_b_published_ns': nested(obs, 'b', 'confirmed', 'published_ns'),
            'home_b_readiness_upper_bound_ns': nested(obs, 'b', 'readiness_upper_bound_ns'),
            'end_ns': result.get('end_ns'),
            'collector_milestones': milestones if isinstance(milestones, dict) else None}


def load_samples(path):
    try:
        with path.open() as source:
            samples = [json.loads(line) for line in source if line.strip()]
    except (OSError, UnicodeError, ValueError):
        return []
    if any(not isinstance(s, dict) or not integer(s.get('monotonic_ns')) for s in samples):
        return []
    if any(a['monotonic_ns'] >= b['monotonic_ns'] for a, b in zip(samples, samples[1:])):
        return []
    return samples


def main_thread(sample):
    proc = nested(sample, 'processes', 'SpringBoard')
    if not isinstance(proc, dict) or proc.get('status') != 'observed':
        return None
    pid = proc.get('pid')
    threads = proc.get('threads')
    if not integer(pid) or not integer(proc.get('starttime')) or not isinstance(threads, list):
        return None
    match = [t for t in threads if isinstance(t, dict) and t.get('tid') == pid]
    if len(match) != 1 or not integer(match[0].get('thread_starttime')):
        return None
    return proc, match[0]


def contained_intervals(samples, start, stop):
    intervals = []
    for previous, sample in zip(samples, samples[1:]):
        left, right = previous['monotonic_ns'], sample['monotonic_ns']
        if left < start or right > stop:
            continue
        thread, prior = main_thread(sample), main_thread(previous)
        if not thread or not prior:
            continue
        proc, item = thread
        old_proc, old_item = prior
        if (proc['pid'], proc['starttime'], item['thread_starttime']) != (old_proc['pid'], old_proc['starttime'], old_item['thread_starttime']):
            continue
        runtime, wait = item.get('sched_runtime_ns_delta'), item.get('runqueue_wait_ns_delta')
        if item.get('baseline') is not False or not integer(runtime) or not integer(wait):
            continue
        intervals.append((right - left, runtime, wait))
    return intervals


def main_thread_counters(samples, start, stop):
    vol = nonvol = minflt = majflt = 0
    has_vol = has_nonvol = has_minflt = has_majflt = False
    for previous, sample in zip(samples, samples[1:]):
        left, right = previous['monotonic_ns'], sample['monotonic_ns']
        if left < start or right > stop:
            continue
        thread, prior = main_thread(sample), main_thread(previous)
        if not thread or not prior:
            continue
        proc, item = thread
        old_proc, old_item = prior
        if (proc['pid'], proc['starttime'], item['thread_starttime']) != (old_proc['pid'], old_proc['starttime'], old_item['thread_starttime']):
            continue
        runtime, wait = item.get('sched_runtime_ns_delta'), item.get('runqueue_wait_ns_delta')
        if item.get('baseline') is not False or not integer(runtime) or not integer(wait):
            continue
        val = item.get('voluntary_ctxt_switches_delta')
        if integer(val):
            vol += val
            has_vol = True
        val = item.get('nonvoluntary_ctxt_switches_delta')
        if integer(val):
            nonvol += val
            has_nonvol = True
        val = item.get('minflt_delta')
        if integer(val):
            minflt += val
            has_minflt = True
        val = item.get('majflt_delta')
        if integer(val):
            majflt += val
            has_majflt = True
    ctxt = {'voluntary': vol if has_vol else None,
            'nonvoluntary': nonvol if has_nonvol else None} if (has_vol or has_nonvol) else None
    faults = {'minflt': minflt if has_minflt else None,
              'majflt': majflt if has_majflt else None} if (has_minflt or has_majflt) else None
    return ctxt, faults


def worker_threads_summary(samples, start, stop):
    runtime_total = 0
    runqueue_total = 0
    counts = {'R': 0, 'futex_do_wait': 0, 'other': 0}
    for previous, sample in zip(samples, samples[1:]):
        left, right = previous['monotonic_ns'], sample['monotonic_ns']
        proc = nested(sample, 'processes', 'SpringBoard')
        if not isinstance(proc, dict) or proc.get('status') != 'observed':
            continue
        pid = proc.get('pid')
        threads = proc.get('threads')
        if not integer(pid) or not integer(proc.get('starttime')) or not isinstance(threads, list):
            continue
        if start <= right < stop:
            for thread in threads:
                if not isinstance(thread, dict) or thread.get('tid') == pid:
                    continue
                if thread.get('state') == 'R':
                    counts['R'] += 1
                elif thread.get('wchan_status') == 'observed' and thread.get('wchan') == 'futex_do_wait':
                    counts['futex_do_wait'] += 1
                else:
                    counts['other'] += 1
        if left < start or right > stop:
            continue
        old_proc = nested(previous, 'processes', 'SpringBoard')
        if not isinstance(old_proc, dict) or old_proc.get('status') != 'observed':
            continue
        if (old_proc.get('pid'), old_proc.get('starttime')) != (pid, proc['starttime']):
            continue
        old_threads = old_proc.get('threads')
        if not isinstance(old_threads, list):
            continue
        old_index = {
            (t['tid'], t['thread_starttime']): t
            for t in old_threads
            if isinstance(t, dict) and integer(t.get('tid')) and integer(t.get('thread_starttime'))
        }
        for thread in threads:
            if not isinstance(thread, dict) or thread.get('tid') == pid:
                continue
            tid, tstart = thread.get('tid'), thread.get('thread_starttime')
            if not integer(tid) or not integer(tstart) or (tid, tstart) not in old_index:
                continue
            runtime, wait = thread.get('sched_runtime_ns_delta'), thread.get('runqueue_wait_ns_delta')
            if thread.get('baseline') is not False or not integer(runtime) or not integer(wait):
                continue
            runtime_total += runtime
            runqueue_total += wait
    return {'runtime_ns': runtime_total, 'runqueue_ns': runqueue_total, 'wchan_snapshot_counts': counts}


def whole_window(run, phase):
    directory = run / phase
    markers = timeline(directory)
    start, end = markers['frame_1_encode_ns'], markers['home_a_published_ns']
    samples = load_samples(directory / 'metrics.boot90-profile.jsonl')
    intervals = contained_intervals(samples, start, end)
    if not intervals or start == end:
        return {'status': 'unknown', 'reason': 'no complete sampled intervals in F-to-A window'}
    covered = sum(x[0] for x in intervals)
    runtime = sum(x[1] for x in intervals)
    wait = sum(x[2] for x in intervals)
    residual = covered - runtime - wait
    ctxt, faults = main_thread_counters(samples, start, end)
    workers = worker_threads_summary(samples, start, end)
    return {'status': 'observed', 'window_ns': end - start, 'covered_ns': covered,
            'coverage_ratio': covered / (end - start), 'runtime_ns': runtime,
            'runqueue_ns': wait, 'residual_ns': residual if residual >= 0 else None,
            'ctxt_switches': ctxt, 'faults': faults, 'worker_threads_summary': workers,
            'scope': 'complete sample intervals inside whole F-to-A window only; no extrapolation'}


def windows(run, phase):
    directory = run / phase
    markers = timeline(directory)
    samples = load_samples(directory / 'metrics.boot90-profile.jsonl')
    start, end = markers['frame_1_encode_ns'], markers['home_a_published_ns']
    rows = []
    while start < end:
        stop = min(start + WINDOW_NS, end)
        intervals = contained_intervals(samples, start, stop)
        ctxt, faults = main_thread_counters(samples, start, stop)
        workers = worker_threads_summary(samples, start, stop)
        snapshots = {}
        for previous, sample in zip(samples, samples[1:]):
            right = sample['monotonic_ns']
            thread = main_thread(sample)
            if start <= right < stop and thread:
                wchan = thread[1].get('wchan') if thread[1].get('wchan_status') == 'observed' else None
                if wchan:
                    snapshots[wchan] = snapshots.get(wchan, 0) + 1
        covered = sum(x[0] for x in intervals)
        runtime = sum(x[1] for x in intervals)
        wait = sum(x[2] for x in intervals)
        residual = covered - runtime - wait
        rows.append({'run_id': str(run.resolve()), 'phase': phase, 'window_start_ns': start,
                     'window_end_ns': stop, 'window_duration_ns': stop - start,
                     'covered_ns': covered if intervals else None,
                     'runtime_ns': runtime if intervals else None,
                     'runqueue_ns': wait if intervals else None,
                     'residual_ns': residual if intervals and residual >= 0 else None,
                     'max_interval_ns': max((x[0] for x in intervals), default=None),
                     'wchan_snapshot_counts': json.dumps(snapshots, sort_keys=True) if snapshots else None,
                     'ctxt_switches': json.dumps(ctxt, sort_keys=True) if ctxt else None,
                     'faults': json.dumps(faults, sort_keys=True) if faults else None,
                     'worker_threads_summary': json.dumps(workers, sort_keys=True),
                     'evidence': 'contained sample intervals only; residual covers sampled intervals only; wchan is instantaneous'})
        start = stop
    return markers, rows


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run', type=Path, help='run directory containing cold and warm')
    parser.add_argument('--phase', choices=('cold', 'warm'), required=True)
    parser.add_argument('--timeline', type=Path, help='write timeline JSON separately')
    args = parser.parse_args(argv)
    try:
        markers, rows = windows(args.run, args.phase)
    except ValueError as error:
        parser.error(str(error))
    if args.timeline:
        args.timeline.write_text(json.dumps(markers, indent=2) + '\n')
    writer = csv.DictWriter(sys.stdout, fieldnames=FIELDS)
    writer.writeheader()
    writer.writerows(rows)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
