#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Interleaved synthetic overhead screen; does not establish live guest overhead."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import statistics
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parent.parent


def stats(values):
    return dict(samples=values, median=statistics.median(values), min=min(values),
                max=max(values), sample_variance=statistics.variance(values) if len(values)>1 else None)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--qemu',type=Path,default=ROOT/'build/phase-f1.6-fork/qemu-plugin-build/qemu-aarch64')
    parser.add_argument('--plugin',type=Path,default=ROOT/'build/phase-f-followup/f1_6_sampled_profile.so')
    parser.add_argument('--exact-plugin',type=Path,default=ROOT/'build/phase-f1.6/f1_6_tb_profile.so')
    parser.add_argument('--guest',type=Path,default=ROOT/'build/phase-f1.6/profile-smoke/bench-a64')
    parser.add_argument('--out-dir',type=Path,default=ROOT/'build/phase-f-followup/sampler-bench')
    parser.add_argument('--repeats',type=int,default=3)
    args=parser.parse_args()
    if args.repeats<2:parser.error('at least two paired repeats required')
    args.out_dir.mkdir(parents=True,exist_ok=True)
    out=Path(tempfile.mkdtemp(prefix='run-',dir=args.out_dir))
    records=[];checksum=None
    start_ns=time.monotonic_ns();started=datetime.now(timezone.utc).isoformat()
    modes=['disabled','exact','sampled8192','sampled32768']
    for repeat in range(args.repeats):
        order=modes[repeat%len(modes):]+modes[:repeat%len(modes)]
        if repeat%2:order=list(reversed(order))
        for mode in order:
            command=[str(args.qemu.resolve())]
            prefix=out/f'{repeat}-{mode}'
            if mode=='exact':command+=['-plugin',f'{args.exact_plugin.resolve()},out={prefix}']
            elif mode.startswith('sampled'):
                period=int(mode[7:])
                command+=['-plugin',f'{args.plugin.resolve()},out={prefix},period={period},seed={repeat+1}']
            command += [str(args.guest.resolve()),'1']
            before=time.monotonic_ns()
            result=subprocess.run(command,capture_output=True,text=True,timeout=30,check=True)
            after=time.monotonic_ns()
            match=re.search(r'^TOTAL\s+wall=([0-9.]+)s',result.stdout,re.M)
            if not match or float(match.group(1))<=0:raise ValueError('missing workload time')
            sinks=re.findall(r'sink=([0-9a-fx]+)',result.stdout)
            if not sinks:raise ValueError('no guest checksum observations')
            if checksum is None:checksum=sinks
            if checksum!=sinks:raise ValueError('guest checksum mismatch')
            profiles=list(out.glob(prefix.name+'.*'))
            if mode!='disabled' and not profiles:raise ValueError('plugin output missing; activation unproven')
            record=dict(repeat=repeat,mode=mode,command=command,started_ns=before,finished_ns=after,
                        process_wall_s=(after-before)/1e9,workload_s=float(match.group(1)),
                        stdout=result.stdout,stderr=result.stderr,profile_files=[str(p) for p in profiles])
            records.append(record)
            print(mode,record['process_wall_s'],flush=True)
    summaries={}
    for mode in modes:
        rows=[r for r in records if r['mode']==mode]
        paired=[]
        for r in rows:
            control=next(x for x in records if x['mode']=='disabled' and x['repeat']==r['repeat'])
            paired.append(100*(r['process_wall_s']/control['process_wall_s']-1))
        summaries[mode]=dict(process_wall_s=stats([r['process_wall_s'] for r in rows]),
            workload_s=stats([r['workload_s'] for r in rows]),paired_process_delta_percent=paired,
            absolute_3_percent_screen='PASS' if all(abs(p)<=3 for p in paired) else 'FAIL')
    report=dict(schema='f1_6_sampler_overhead.v1',started_utc=started,
        finished_utc=datetime.now(timezone.utc).isoformat(),started_ns=start_ns,finished_ns=time.monotonic_ns(),
        note='Synthetic, one process, no reference boot scope; process wall includes profile export. Workload clock excludes final export. No live acceptance.',
        binary_sha256={str(p):sha(p) for p in (args.qemu,args.plugin,args.exact_plugin,args.guest)},
        source_sha256={str(p.relative_to(ROOT)):sha(p) for p in (
            ROOT/'tools/linux_x86/profiling/f1_6_sampled_profile.c',
            ROOT/'tools/linux_x86/profiling/f1_6_a64_classify.h',Path(__file__).resolve())},
        records=records,summary=summaries)
    destination=out/'report.json';destination.write_text(json.dumps(report,indent=2)+'\n')
    print(destination)


if __name__=='__main__':
    main()
