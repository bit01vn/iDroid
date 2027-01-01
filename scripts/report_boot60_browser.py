# SPDX-License-Identifier: GPL-3.0-or-later
"""Report full-start to browser receipt timings; not compositor or acceptance proof."""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
import sys

from validate_async_ui import read_browser_observation
from report_boot60 import health_status

LIMIT_NS = 60_000_000_000
FIELDS = ('run_id', 'phase', 'valid', 'services_alive', 'start_to_a_s', 'start_to_click_s',
          'start_to_b_s', 'operator_wait_s', 'click_to_b_s', 'prep_overhead_s', 'within_60s', 'reason', 'home_a_within_60s', 'a_to_b_s',
          'a_to_b_within_3s', 'health', 'overall_pass')


def stamp(value, name):
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise ValueError('missing or invalid ' + name)
    return value


def phase_row(run, phase):
    run = run.resolve()
    row = dict.fromkeys(FIELDS, '')
    row.update(run_id=str(run), phase=phase, valid='no', services_alive='unknown', within_60s='unknown',
               home_a_within_60s='unknown', a_to_b_within_3s='unknown', health='unknown', overall_pass='no')
    try:
        result = json.loads((run / phase / 'result.json').read_text())
        if not isinstance(result, dict) or result.get('phase') != phase:
            raise ValueError('phase mismatch or malformed result')
        if result.get('run_id', run.name) != run.name:
            raise ValueError('run_id mismatch')
        kind = 'full_run_start_ns' if phase == 'cold' else 'phase_setup_start_ns'
        ref = result.get('readiness_start_reference')
        start = stamp(result.get(kind), kind)
        if (not isinstance(ref, dict) or ref.get('kind') != kind or
                stamp(ref.get('monotonic_ns'), 'readiness start reference') != start):
            raise ValueError('readiness start reference mismatch')
        t0 = stamp(result.get('start_ns'), 'start_ns')
        end = stamp(result.get('end_ns'), 'end_ns')
        if not start <= t0 <= end:
            raise ValueError('start timestamps out of order')
        record = read_browser_observation(run / phase, run.name, phase, start_ns=t0, now_ns=end)
        if record is None or result.get('browser_observation') != record:
            raise ValueError('browser receipt evidence missing, invalid, or inconsistent')
        a, click, b = (e['host_received_monotonic_ns'] for e in record['events'])
        if result.get('browser_home_response_ns') != b:
            raise ValueError('browser response timestamp mismatch')
        soak = [stamp(result.get(k), k) for k in ('soak_started_ns', 'soak_ends_at_ns', 'soak_ended_ns')]
        if not (start <= t0 <= a < click < b <= soak[0] <= soak[1] <= soak[2] <= end):
            raise ValueError('receipt or soak timing out of order')
        if soak[1] - soak[0] < 30_000_000_000 or result.get('soak_completed') is not True:
            raise ValueError('post-B soak incomplete or shorter than 30 seconds')
        if any(result.get(k) != 0 or isinstance(result.get(k), bool) for k in ('start_exit', 'stop_exit', 'collector_exit')):
            raise ValueError('nonzero or missing exit status')
        if result.get('error') or result.get('cleanup_error'):
            raise ValueError('run reports error or cleanup error')
        evidence = result.get('host_service_evidence')
        if result.get('host_services_enabled') is False:
            service_state = 'no'
        elif result.get('host_services_enabled') is not True or not isinstance(evidence, dict):
            service_state = 'unknown'
        else:
            service_state = ('yes' if all(isinstance(evidence.get(role), dict) and all(
                evidence[role].get(k) is True for k in
                ('requested', 'in_snapshot', 'alive_before_stop'))
                for role in ('host-network', 'host-audio')) else 'no')
        alive = service_state == 'yes'
        row['services_alive'] = service_state
        row.update(valid='yes', start_to_a_s=(a-start)/1e9, start_to_click_s=(click-start)/1e9,
                   start_to_b_s=(b-start)/1e9, operator_wait_s=(click-a)/1e9,
                   click_to_b_s=(b-click)/1e9, prep_overhead_s=(t0-start)/1e9,
                   within_60s='yes' if b-start <= LIMIT_NS else 'no',
                   home_a_within_60s='yes' if a-start <= LIMIT_NS else 'no',
                   a_to_b_s=(b-a)/1e9,
                   a_to_b_within_3s='yes' if b-a <= 3_000_000_000 else 'no')
        if not alive:
            row.update(valid='no', reason='required host service liveness evidence missing')
        summary_path = run / phase / 'metrics.jsonl.summary.json'
        if summary_path.is_file():
            summary = json.loads(summary_path.read_text())
            window = summary.get('window_monotonic_ns') if isinstance(summary, dict) else None
            if (isinstance(summary, dict) and summary.get('run_id', run.name) == run.name and
                    summary.get('phase', phase) == phase and isinstance(window, dict) and
                    type(window.get('start')) is int and window['start'] == t0):
                row['health'] = health_status(run / phase, summary)['healthy']
        row['overall_pass'] = ('yes' if row['valid'] == 'yes' and
            row['within_60s'] == 'yes' and row['health'] == 'yes' else 'no')
        if row['valid'] == 'yes':
            if row['within_60s'] != 'yes':
                row['reason'] = 'browser Home B receipt exceeds 60 s'
            elif row['health'] != 'yes':
                row['reason'] = 'health is ' + row['health']
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as error:
        row['reason'] = str(error)
    return row


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run', type=Path)
    parser.add_argument('--phase', choices=('cold', 'warm'), help='report one phase; default requires both')
    args = parser.parse_args(argv)
    writer = csv.DictWriter(sys.stdout, fieldnames=FIELDS, lineterminator='\n')
    writer.writeheader()
    rows = [phase_row(args.run, phase) for phase in ((args.phase,) if args.phase else ('cold', 'warm'))]
    writer.writerows(rows)
    return 0 if all(r['overall_pass'] == 'yes' for r in rows) else 1


if __name__ == '__main__':
    raise SystemExit(main())
