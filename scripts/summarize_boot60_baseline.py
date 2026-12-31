# SPDX-License-Identifier: GPL-3.0-or-later
"""Compare three independent cold/warm baseline runs with historical Y medians."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import statistics
import sys

import report_boot60
import report_boot90

HISTORICAL = {'cold': {'F': 19.373, 'A': 86.156, 'U': 95.292},
              'warm': {'F': 19.501, 'A': 74.199, 'U': 78.632}}
FIELDS = {'F': 'frame_encode', 'A': 'A_confirmed', 'B': 'B_confirmed', 'U': 'B_upper'}
HASH = re.compile(r'^[0-9a-f]{64}$')


def registry(run):
    try:
        data = json.loads((run / 'registry-refresh.json').read_text())
        before, after, merged = (data[k] for k in ('source_before', 'source_after', 'merged_after'))
        names = ('registry.version', 'registry.bin', 'DeviceTree')
        for snap in (before, after, merged):
            for name in names:
                digest = snap[name]['sha256']
                if not isinstance(digest, str) or not HASH.fullmatch(digest):
                    raise ValueError('missing or malformed sha256')
        source_stamp = before['registry.version']['stamp'].strip()
        merged_stamp = merged['registry.version']['stamp'].strip()
        exit_code = data['return_code']
        if not isinstance(exit_code, int) or isinstance(exit_code, bool):
            raise ValueError('invalid return code')
    except (OSError, ValueError, TypeError, AttributeError, KeyError):
        return {'status': 'unknown', 'reason': 'registry refresh evidence missing or malformed'}
    same = all(before[name]['sha256'] == after[name]['sha256'] for name in names)
    ok = same and source_stamp == 'pad-12' and merged_stamp == 'pad-13' and exit_code == 0
    return {'status': 'verified' if ok else 'mismatch', 'source_hashes_unchanged': same,
            'source_stamp': source_stamp, 'merged_stamp': merged_stamp, 'return_code': exit_code,
            'scope': 'recorded snapshots; not an independent rehash'}


def summarize(runs):
    paths = [p.resolve() for p in runs]
    if len(paths) != 3 or len(set(paths)) != 3:
        raise ValueError('exactly three distinct resolved run paths are required')
    records = []
    valid = True
    for run in paths:
        entry = {'run_id': str(run), 'registry': registry(run), 'phases': {}}
        for phase in report_boot90.PHASES:
            validation = report_boot60.phase_row(run, phase)
            timing = report_boot90.phase_row(run, phase)
            ok = validation['valid'] == 'yes' and timing['valid'] == 'yes'
            values = {k: timing.get(field) for k, field in FIELDS.items()}
            ok = ok and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in values.values())
            entry['phases'][phase] = {'valid': ok, 'timing_s': values if ok else None,
                                      'reason': '' if ok else validation.get('reason') or timing.get('reason') or 'missing timing'}
            valid &= ok
        records.append(entry)
    aggregates = {}
    for phase in report_boot90.PHASES:
        aggregates[phase] = {}
        for field in FIELDS:
            # Do not compute a group statistic from an incomplete phase.
            values = [r['phases'][phase]['timing_s'][field] for r in records if r['phases'][phase]['valid']]
            historical = HISTORICAL[phase].get(field)
            median = statistics.median(values) if len(values) == 3 else None
            delta = (median / historical - 1) if median is not None and historical is not None else None
            aggregates[phase][field] = {'median_s': median, 'max_s': max(values) if len(values) == 3 else None,
                                        'historical_y_median_s': historical, 'relative_drift': delta,
                                        'drift_over_5_percent': abs(delta) > 0.05 if delta is not None else None}
    return {'schema': 'boot60_baseline_summary.v1', 'valid_timing': valid,
            'independence_scope': 'resolved paths differ; overlay independence requires separate verification',
            'runs': records, 'phases': aggregates}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('runs', nargs=3, type=Path)
    args = parser.parse_args(argv)
    try:
        result = summarize(args.runs)
    except ValueError as error:
        parser.error(str(error))
    json.dump(result, sys.stdout, indent=2, allow_nan=False)
    print()
    return 0 if result['valid_timing'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
