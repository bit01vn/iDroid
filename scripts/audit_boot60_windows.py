#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Replay cgroup CPU using separate covered and full-window denominators."""
import argparse
import json
from pathlib import Path


def summarize_window(samples, lo, hi):
    if any(type(x) is not int or x < 0 for x in (lo, hi)) or hi <= lo:
        raise ValueError('invalid window')
    if not isinstance(samples, (list, tuple)):
        raise ValueError('samples must be a sequence')
    stamps = []
    for sample in samples:
        if not isinstance(sample, dict):
            raise ValueError('sample must be an object')
        stamp = sample.get('sample_start_monotonic_ns')
        if type(stamp) is not int or stamp < 0:
            raise ValueError('sample timestamp must be a nonnegative integer')
        sample_end = sample.get('sample_end_monotonic_ns')
        if sample_end is not None and (type(sample_end) is not int or sample_end <= stamp):
            raise ValueError('sample end timestamp must follow sample start')
        stamps.append(stamp)
    if any(right <= left for left, right in zip(stamps, stamps[1:])):
        raise ValueError('sample timestamps must increase strictly')
    output = {'window_ns': hi-lo}
    for counter in ('cpu_usage_usec', 'cpu_throttled_usec'):
        covered = delta = accepted = skipped = 0
        for left, right in zip(samples, samples[1:]):
            a, b = (x['sample_start_monotonic_ns'] for x in (left, right))
            if not lo <= a < b <= hi:
                continue
            lc, rc = (x.get('whole_run_cgroup') for x in (left, right))
            if not isinstance(lc, dict) or not isinstance(rc, dict):
                skipped += 1
                continue
            lv, rv = lc.get(counter), rc.get(counter)
            if (not isinstance(lc.get('path'), str) or not lc.get('path') or lc.get('path') != rc.get('path') or
                    type(lv) is not int or type(rv) is not int or lv < 0 or rv < lv):
                skipped += 1
                continue
            covered += b-a
            delta += rv-lv
            accepted += 1
        seconds = delta/1e6 if accepted else None
        output[counter] = dict(delta_s=seconds, covered_ns=covered,
            coverage_ratio=covered/(hi-lo), accepted_intervals=accepted, skipped_intervals=skipped,
            per_covered_wall_second=seconds/(covered/1e9) if covered else None,
            per_full_window_second=seconds/((hi-lo)/1e9) if accepted else None)
    return output


def audit(directory):
    r, o, s = (json.loads((directory/name).read_text()) for name in
               ('result.json', 'observation.json', 'metrics.jsonl.summary.json'))
    t0 = r.get('start_ns')
    if type(t0) is not int or t0 < 0:
        raise ValueError('invalid result start timestamp')
    obs_t0 = o.get('start_ns')
    window = s.get('window_monotonic_ns')
    if (type(obs_t0) is not int or type(window) is not dict or
            type(window.get('start')) is not int or t0 != obs_t0 or t0 != window['start']):
        raise ValueError('artifact timing references differ')
    frames, obs_a = s.get('frames'), o.get('a')
    confirmed = obs_a.get('confirmed') if isinstance(obs_a, dict) else None
    if not isinstance(frames, dict) or not isinstance(confirmed, dict):
        raise ValueError('frame or Home A evidence is missing')
    f, a = frames.get('first_fresh_frame_monotonic_ns'), confirmed.get('published_ns')
    if any(type(x) is not int or x < 0 for x in (f, a)):
        raise ValueError('invalid frame or Home A timestamp')
    if not t0 < t0+14_000_000_000 < f < a:
        raise ValueError('expected t0 < 14s < F < A')
    samples = [json.loads(x) for x in (directory/'metrics.jsonl').read_text().splitlines() if x.strip()]
    return dict(schema='boot60_window_audit.v1', source=str(directory.resolve()),
        semantics='Consecutive contained same-cgroup intervals; no interpolation. Aggregate CPU-seconds are not recoverable wall time.',
        windows={n:summarize_window(samples,lo,hi) for n,lo,hi in
                 (('t0_to_14s',t0,t0+14_000_000_000), ('14s_to_f',t0+14_000_000_000,f), ('f_to_a',f,a))})


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('phase', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    text = json.dumps(audit(args.phase), indent=2)+'\n'
    if args.output:
        args.output.write_text(text)
    else:
        print(text, end='')
