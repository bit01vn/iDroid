# SPDX-License-Identifier: GPL-3.0-or-later
"""Summarize recorded SpringBoard TCG diagnostics through Home A; not total work."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from analyze_boot60_profile import integer, load_samples, nested, timeline


def analyze(run, phase):
    directory = run / phase
    try:
        markers = timeline(directory)
    except ValueError as error:
        return {'status': 'unknown', 'reason': str(error)}
    start, end = markers['start_ns'], markers['home_a_published_ns']
    samples = load_samples(directory / 'metrics.boot90-profile.jsonl')
    identities = set()
    for sample in samples:
        if not start <= sample['monotonic_ns'] <= end:
            continue
        proc = nested(sample, 'processes', 'SpringBoard')
        if (isinstance(proc, dict) and proc.get('status') == 'observed' and
                integer(proc.get('pid')) and proc['pid'] > 1 and integer(proc.get('starttime'))):
            identities.add((proc['pid'], proc['starttime']))
    if len(identities) != 1:
        return {'status': 'unknown', 'reason': 'missing or ambiguous sampled SpringBoard identity'}
    pid, identity = next(iter(identities))
    path = directory / 'session' / 'tcg-diagnostics' / str(pid)
    try:
        data = path.read_text(encoding='ascii')
    except (OSError, UnicodeError):
        return {'status': 'unknown', 'reason': 'diagnostics file unavailable', 'pid': pid}
    records = []
    try:
        if data and not data.endswith('\n'):
            raise ValueError('incomplete final record')
        for line in data.splitlines():
            fields = dict(part.split('=', 1) for part in line.split())
            if int(fields['pid']) != pid or int(fields['tid']) <= 0:
                raise ValueError('PID or TID mismatch')
            ts = int(fields['monotonic_ns'])
            count, elapsed = int(fields['translation_count']), int(fields['elapsed_us'])
            kind = fields['type']
            if ts < 0 or count < 0 or elapsed < 0 or kind not in (
                    'translation_batch', 'capacity_flush', 'capacity_flush_serial', 'capacity_flush_queued'):
                raise ValueError('invalid record fields')
            records.append((ts, kind, count, elapsed))
    except (ValueError, KeyError):
        return {'status': 'unknown', 'reason': 'malformed, truncated, or incompatible diagnostics file', 'pid': pid}
    selected = [r for r in records if start <= r[0] <= end]
    batches = [r for r in selected if r[1] == 'translation_batch']
    capacity = [r for r in selected if r[1].startswith('capacity_flush')]
    return {'status': 'observed', 'pid': pid, 'sampled_process_starttime': identity,
            'record_file': str(path.resolve()), 'total_file_records': len(records),
            'through_a_records': len(selected), 'translation_batch_records': len(batches),
            'recorded_translation_count': sum(r[2] for r in batches),
            'recorded_elapsed_us': sum(r[3] for r in batches),
            'capacity_flush_records': len(capacity),
            'first_record_ns': min((r[0] for r in selected), default=None),
            'last_record_ns': max((r[0] for r in selected), default=None),
            'limitations': 'Recorded batches are bounded and incomplete; PID correlation uses sampled process identity, not continuous lifetime proof. Absence of capacity records does not prove no flush; elapsed times can overlap across threads and are not wall time.'}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run', type=Path)
    args = parser.parse_args(argv)
    result = {'schema': 'boot60_tcg_summary.v1', 'run_id': str(args.run.resolve()),
              'phases': {phase: analyze(args.run, phase) for phase in ('cold', 'warm')}}
    json.dump(result, sys.stdout, indent=2)
    print()
    return 0 if all(x['status'] == 'observed' for x in result['phases'].values()) else 1


if __name__ == '__main__':
    raise SystemExit(main())
