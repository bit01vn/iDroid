# SPDX-License-Identifier: GPL-3.0-or-later
"""Reconstruct sourced post-run milestones without modifying collected artifacts.

Sampler discovery timestamps indicate observations, not process spawn times.
Write the JSON output to a separate file if it should be retained.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from analyze_boot60_profile import integer, load_samples, nested, read_json
from collect_linux_x86_ui_soak import _scan_log_milestones, _IKERNEL_LOG_PATTERNS, _GPU_HOST_LOG_PATTERNS


def observed(ts, source, t0, *, sampled=False, resolution_ns=None, **extra):
    return {'status': 'observed', 'monotonic_ns': ts, 'relative_ns': ts - t0,
            'source': source, 'sampled': sampled, 'resolution_ns': resolution_ns, **extra}


def unknown(reason):
    return {'status': 'unknown', 'reason': reason}


def enrich(directory):
    result = read_json(directory / 'result.json')
    observation = read_json(directory / 'observation.json')
    summary = read_json(directory / 'metrics.jsonl.summary.json')
    t0, end = result.get('start_ns'), result.get('end_ns')
    if (not integer(t0) or not integer(end) or end < t0 or observation.get('start_ns') != t0
            or nested(summary, 'window_monotonic_ns', 'start') != t0):
        raise ValueError('missing or mismatched phase window')

    def event(ts, source):
        return (observed(ts, source, t0) if integer(ts) and t0 <= ts <= end
                else unknown(f'{source} timestamp unavailable or outside phase'))

    milestones = {
        'session_start_command': event(result.get('session_start_command_ns'), 'result.session_start_command_ns'),
        'home_a_published': event(nested(observation, 'a', 'confirmed', 'published_ns'), 'observation.a.confirmed.published_ns'),
        'home_a_confirmation_observed': event(nested(observation, 'a', 'confirmation_observed_ns'), 'observation.a.confirmation_observed_ns'),
        'input_dispatch': event(nested(observation, 'swipe', 'dispatch_ns'), 'observation.swipe.dispatch_ns'),
        'home_b_published': event(nested(observation, 'b', 'confirmed', 'published_ns'), 'observation.b.confirmed.published_ns'),
        'home_b_readiness_upper_bound': event(nested(observation, 'b', 'readiness_upper_bound_ns'), 'observation.b.readiness_upper_bound_ns'),
    }
    for log_name, patterns in (('ikernel.log', _IKERNEL_LOG_PATTERNS), ('gpu-host.log', _GPU_HOST_LOG_PATTERNS)):
        available, found = _scan_log_milestones(directory / log_name, patterns)
        for name, _, _ in patterns:
            value = found.get(name)
            if integer(value) and t0 <= value <= end:
                if name not in milestones or milestones[name]['status'] != 'observed':
                    milestones[name] = observed(value, log_name + ' explicit ns=', t0)
            elif name not in milestones:
                milestones[name] = unknown(f'{name} timestamp not found in {log_name}' if available else f'{log_name} unavailable')

    samples = load_samples(directory / 'metrics.boot90-profile.jsonl')
    for role in ('SpringBoard', 'backboardd', 'asd', 'gpu-host'):
        key = 'first_observed_' + role
        milestones[key] = unknown('no valid sampled process identity')
        previous_ns = None
        for sample in samples:
            ts = sample['monotonic_ns']
            process = nested(sample, 'processes', role)
            if (t0 <= ts <= end and isinstance(process, dict) and process.get('status') == 'observed'
                    and integer(process.get('pid')) and process['pid'] > 1 and integer(process.get('starttime'))):
                gap = ts - previous_ns if previous_ns is not None and previous_ns < ts else None
                milestones[key] = observed(ts, 'boot90 profile process observation', t0,
                    sampled=True, resolution_ns=gap, pid=process['pid'], process_starttime=process['starttime'],
                    mapping=process.get('mapping'), note='observation time; not spawn time; sampling gap does not bound discovery delay')
                break
            previous_ns = ts
    return {'schema': 'boot60_enriched_milestones.v1', 'phase_directory': str(directory.resolve()),
            'start_ns': t0, 'end_ns': end, 'milestones': milestones,
            'collector_milestones': summary.get('boot_milestones')}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('phase_dir', type=Path, help='cold or warm artifact directory')
    args = parser.parse_args(argv)
    try:
        result = enrich(args.phase_dir)
    except ValueError as error:
        parser.error(str(error))
    json.dump(result, sys.stdout, indent=2)
    print()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
