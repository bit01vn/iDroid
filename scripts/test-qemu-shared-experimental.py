#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check the experimental shared RX prototype with original ARM64 fixtures."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import select
import subprocess
import tempfile

from probe_translation_cache import TranslationCacheProbe


def ready(process, count=1):
    for _ in range(count):
        if not select.select([process.stdout], [], [], 45)[0]:
            raise RuntimeError('fixture timed out')
        if process.stdout.readline() != b'READY\n':
            raise RuntimeError('fixture failed before READY')


def mappings(pid, pool):
    import re
    sections = re.split(r'(?=^[0-9a-f]+-[0-9a-f]+ )',
                        Path(f'/proc/{pid}/smaps').read_text(), flags=re.M)
    result = {}
    for section in sections:
        lines = section.splitlines()
        if not lines or str(pool) not in lines[0]:
            continue
        fields = lines[0].split()
        if len(fields) < 6 or fields[1] != 'r-xs':
            continue
        numbers = {line.split(':', 1)[0]: int(line.split()[1]) for line in lines[1:]
                   if line.startswith(('Pss:', 'Shared_Clean:', 'Shared_Dirty:'))}
        result[(fields[2], fields[3], fields[4])] = numbers
    return result


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def ticks(pid):
    fields = Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()
    return int(fields[11]) + int(fields[12])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('qemu', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    qemu = args.qemu.resolve()
    root = Path(__file__).resolve().parents[1]
    report = {'qemu_sha256': sha(qemu), 'tests': {}}
    with tempfile.TemporaryDirectory(prefix='idroid-shared-tb-') as tmp:
        tmp = Path(tmp)
        fixture = tmp / 'fixture'
        fixture.write_bytes(TranslationCacheProbe(qemu, 10, 1, 45).executable_image())
        fixture.chmod(0o755)
        report['fixture_sha256'] = sha(fixture)
        pool = tmp / 'pool'
        env = dict(os.environ, IDROID_QEMU_PORTABLE_TB='1',
                   IDROID_QEMU_SHARED_TB_STORE=str(pool), IDROID_QEMU_SHARED_TB_TRACE='1')
        children = []
        try:
            for _ in range(2):
                p = subprocess.Popen([str(qemu), str(fixture)], env=env,
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0)
                children.append(p)
                ready(p)
            maps = [mappings(p.pid, pool) for p in children]
            common = set(maps[0]) & set(maps[1])
            shared = [k for k in common if all(m[k].get('Shared_Clean', 0) +
                      m[k].get('Shared_Dirty', 0) >= 4 for m in maps)]
            if not shared:
                raise RuntimeError('no shared executable physical pages observed')
            report['tests']['shared_pages'] = {'mappings': [len(m) for m in maps],
                'shared_count': len(shared), 'keys': sorted(shared),
                'sample': [maps[0][shared[0]], maps[1][shared[0]]]}
            smc = tmp / 'smc'
            subprocess.run(['aarch64-linux-gnu-gcc', '-D_GNU_SOURCE', '-O2', '-static', '-pthread',
                            str(root / 'tests/host/linux_x86/translated_shared_tb_fixture.c'),
                            '-o', str(smc)], check=True)
            result = subprocess.run([str(qemu), str(smc)], env=env, capture_output=True,
                                    text=True, timeout=45, check=True)
            if 'SHARED_TB_SMC_FORK_OK' not in result.stdout:
                raise RuntimeError('SMC/fork fixture did not confirm success')
            report['tests']['smc_fork'] = 'pass'
            # A smaller cache and many distinct TBs exercise local flush while
            # both original processes continue executing their shared page.
            stress = tmp / 'stress'
            stress.write_bytes(TranslationCacheProbe(qemu, 1200, 3, 45).executable_image())
            stress.chmod(0o755)
            before_ticks = [ticks(p.pid) for p in children]
            stress_process = subprocess.Popen([str(qemu), '-trace', 'idroid_capacity_flush',
                                              '-tb-size', '4', str(stress)], env=env,
                                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0)
            try:
                ready(stress_process, 3)
                if any(p.poll() is not None for p in children):
                    raise RuntimeError('sibling exited during flush stress')
                if any(ticks(p.pid) <= before for p, before in zip(children, before_ticks)):
                    raise RuntimeError('sibling made no CPU progress during flush stress')
            finally:
                stress_process.terminate()
                _, trace = stress_process.communicate(timeout=5)
            if b'idroid_capacity_flush' not in trace:
                raise RuntimeError('stress run did not demonstrate capacity flush')
            report['tests']['sibling_flush'] = {'events': trace.count(b'idroid_capacity_flush'),
                                                'siblings_progressed': True}
            clean_env = {k: v for k, v in os.environ.items() if not k.startswith('IDROID_QEMU_')}
            normal = subprocess.run([str(qemu), str(smc)], env=clean_env, capture_output=True,
                                    text=True, timeout=45, check=True)
            if 'SHARED_TB_SMC_FORK_OK' not in normal.stdout:
                raise RuntimeError('default mode failed')
            report['tests']['default_private'] = 'pass'
            for mode in ('0', ''):
                check_env = dict(clean_env, IDROID_QEMU_PORTABLE_TB=mode)
                check = subprocess.run([str(qemu), str(smc)], env=check_env,
                                       capture_output=True, text=True, timeout=45, check=True)
                if 'SHARED_TB_SMC_FORK_OK' not in check.stdout:
                    raise RuntimeError(f'portable mode {mode!r} failed')
            report['tests']['zero_empty_private'] = 'pass'
            invalid_env = dict(clean_env, IDROID_QEMU_PORTABLE_TB='1',
                               IDROID_QEMU_SHARED_TB_STORE=str(tmp / 'missing' / 'pool'))
            check = subprocess.run([str(qemu), str(smc)], env=invalid_env,
                                   capture_output=True, text=True, timeout=45, check=True)
            if 'SHARED_TB_SMC_FORK_OK' not in check.stdout:
                raise RuntimeError('invalid store fallback failed')
            report['tests']['invalid_store_fallback'] = 'pass'
        finally:
            for p in children:
                if p.poll() is None:
                    p.terminate()
                p.communicate(timeout=5)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
