# SPDX-License-Identifier: GPL-3.0-or-later
"""Compare interleaved profile/control boot runs without extrapolating samples."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

import analyze_boot60_profile
import report_boot90


def timings(run, phase):
    row = report_boot90.phase_row(run, phase)
    keys = {'F': 'frame_encode', 'A': 'A_confirmed', 'U': 'B_upper'}
    values = {name: row.get(key) for name, key in keys.items()}
    try:
        observation = report_boot90.read_json(run / phase / 'observation.json')
        upper = observation.get('b', {}).get('readiness_upper_bound_ns')
        has_upper = isinstance(upper, int) and not isinstance(upper, bool)
    except (OSError, ValueError, AttributeError):
        has_upper = False
    valid = has_upper and row.get('valid') == 'yes' and all(
        isinstance(v, (int, float)) and not isinstance(v, bool) for v in values.values())
    return {'valid': valid, 'seconds': values if valid else None,
            'reason': '' if valid else row.get('reason') or 'missing timing or readiness upper bound'}


def profile(run, phase):
    try:
        _, rows = analyze_boot60_profile.windows(run, phase)
        whole = analyze_boot60_profile.whole_window(run, phase)
    except ValueError as error:
        return {'status': 'unknown', 'reason': str(error)}
    if not rows or any(row['covered_ns'] is None for row in rows):
        return {'per_bin_aggregate': {'status': 'unknown', 'reason': 'one or more windows lack sampled main-thread intervals'}, 'whole_window': whole}
    duration = sum(row['window_duration_ns'] for row in rows)
    covered = sum(row['covered_ns'] for row in rows)
    bins = {'status': 'observed', 'window_ns': duration, 'covered_ns': covered,
            'coverage_ratio': covered / duration if duration else None,
            'runtime_ns': sum(row['runtime_ns'] for row in rows),
            'runqueue_ns': sum(row['runqueue_ns'] for row in rows),
            'residual_ns': (sum(row['residual_ns'] for row in rows)
                            if all(row['residual_ns'] is not None for row in rows) else None),
            'scope': 'complete sample intervals inside F-to-A bins only; no extrapolation'}
    return {'per_bin_aggregate': bins, 'whole_window': whole}


def compare(runs):
    paths = [path.resolve() for path in runs]
    if len(paths) != 4 or len(set(paths)) != 4:
        raise ValueError('four distinct run paths in P01 C01 P02 C02 order are required')
    names = ('P01', 'C01', 'P02', 'C02')
    records = {}
    for name, run in zip(names, paths):
        phases = {}
        for phase in report_boot90.PHASES:
            phases[phase] = timings(run, phase)
            if name.startswith('P'):
                phases[phase]['profile'] = profile(run, phase)
        records[name] = {'run_id': str(run), 'phases': phases}
    comparisons = []
    for profiled, control in (('P01', 'C01'), ('P02', 'C02')):
        phases = {}
        for phase in report_boot90.PHASES:
            p = records[profiled]['phases'][phase]['seconds']
            c = records[control]['phases'][phase]['seconds']
            delta = ((p['A'] - c['A']) / c['A']) if p and c and c['A'] > 0 else None
            phases[phase] = {'A_relative_overhead': delta,
                             'overhead_above_3_percent': delta > 0.03 if delta is not None else None,
                             'absolute_deviation_above_3_percent': abs(delta) > 0.03 if delta is not None else None}
        comparisons.append({'profile': profiled, 'control': control, 'phases': phases})
    valid = all(records[n]['phases'][phase]['valid'] for n in names for phase in report_boot90.PHASES)
    return {'schema': 'boot60_profile_comparison.v1', 'valid_timing': valid,
            'order': list(names), 'scope': 'paired observations; differences do not establish causality',
            'runs': records, 'pairs': comparisons}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('runs', nargs=4, type=Path, metavar='RUN', help='P01 C01 P02 C02')
    args = parser.parse_args(argv)
    try:
        result = compare(args.runs)
    except ValueError as error:
        parser.error(str(error))
    json.dump(result, sys.stdout, indent=2, allow_nan=False)
    print()
    return 0 if result['valid_timing'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
