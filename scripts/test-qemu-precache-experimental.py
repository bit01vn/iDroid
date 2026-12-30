#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise opt-in pretranslation hits and rejection with original A64 code."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile
import time


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('qemu', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    qemu = args.qemu.resolve()
    source = Path(__file__).resolve().parents[1] / 'tests/host/linux_x86/translated_precache_fixture.S'
    with tempfile.TemporaryDirectory(prefix='idroid-precache-test-') as directory:
        tmp = Path(directory)
        original = tmp / 'original'
        modified = tmp / 'modified'
        variant = tmp / 'variant.S'
        variant.write_text(source.read_text().replace('mov x7, #31', 'mov x7, #32')
                           .replace('sub x7, x7, #5', 'sub x7, x7, #6'))
        for asm, output in ((source, original), (variant, modified)):
            subprocess.run(['aarch64-linux-gnu-gcc', '-nostdlib', '-static', str(asm),
                            '-o', str(output)], check=True)
        symbols = subprocess.check_output(['aarch64-linux-gnu-nm', '-n', str(original)], text=True)
        addresses = {name: int(address, 16) for address, _, name in
                     (line.split() for line in symbols.splitlines() if len(line.split()) == 3)}
        start, unsupported = addresses['_start'], addresses['unsupported_conditional']
        env = {k: v for k, v in os.environ.items() if not k.startswith('IDROID_QEMU_')}
        env.update(IDROID_QEMU_PORTABLE_TB='1', IDROID_QEMU_PRECACHE='1',
                   IDROID_QEMU_SHARED_TB_STORE=str(tmp / 'pool'), IDROID_QEMU_SHARED_TB_TRACE='1')

        def run(binary, guest, expected='OK\n', run_env=None):
            began = time.monotonic()
            p = subprocess.run([str(binary), str(guest)], env=env if run_env is None else run_env,
                               capture_output=True,
                               text=True, timeout=45, check=True)
            if p.stdout != expected:
                raise RuntimeError(f'incorrect result: {p.stdout!r}')
            return {'seconds': time.monotonic() - began,
                    'hits': [int(x, 16) for x in re.findall(r'prehit pc=([0-9a-f]+)', p.stderr)],
                    'translated': [int(x, 16) for x in re.findall(r'translate pc=([0-9a-f]+)', p.stderr)]}

        cold = run(qemu, original)
        warm = run(qemu, original)
        if start not in cold['translated'] or start not in warm['hits'] or start in warm['translated']:
            raise RuntimeError('expected actual translation skip did not occur')
        if unsupported not in warm['translated'] or unsupported in warm['hits']:
            raise RuntimeError('unsupported conditional branch did not fall back')
        changed = run(qemu, modified)
        if start in changed['hits'] or start not in changed['translated']:
            raise RuntimeError('changed source did not miss')
        other_binary = tmp / 'qemu-copy'
        shutil.copy2(qemu, other_binary)
        with other_binary.open('ab') as f:
            f.write(b'identity-difference')
        different_binary = run(other_binary, original)
        if different_binary['hits']:
            raise RuntimeError('different QEMU binary reused pretranslation record')
        pool = tmp / 'pool'
        with pool.open('r+b') as f:
            pos = 4096
            while True:
                f.seek(pos)
                header = f.read(1024)
                if not header:
                    raise RuntimeError('pretranslation record not found')
                n, key_len = struct.unpack_from('II', header)
                tag = header[16:24]
                pc_offset = {b'IDPRE003': 40, b'IDPRE004': 72, b'IDPRE005': 72}.get(tag)
                if n and pc_offset is not None and key_len >= pc_offset + 8:
                    pc = struct.unpack_from('Q', header, 16 + pc_offset)[0]
                    if pc == start:
                        f.seek(pos + 16 + key_len)
                        first = f.read(1)
                        f.seek(pos + 16 + key_len)
                        f.write(bytes([first[0] ^ 1]))
                        break
                pos += 1024
        corrupt = run(qemu, original)
        if start in corrupt['hits'] or start not in corrupt['translated']:
            raise RuntimeError('corrupt payload did not fall back')
        report = {'qemu_sha256': hashlib.sha256(qemu.read_bytes()).hexdigest(),
                  'cold': cold, 'warm': warm, 'modified': changed,
                  'different_binary': different_binary, 'corrupt': corrupt,
                  'unsupported_pc': unsupported}

        # Fork siblings keep the QEMU executable layout identical, permitting
        # helper-address keys to match. They have independent guest memory and
        # local TB metadata; the parent never executes the tested blocks.
        helpers = tmp / 'helpers'
        subprocess.run(['aarch64-linux-gnu-gcc', '-nostdlib', '-static',
                        str(source.with_name('translated_precache_helpers.S')),
                        '-o', str(helpers)], check=True)
        helper_symbols = subprocess.check_output(
            ['aarch64-linux-gnu-nm', '-n', str(helpers)], text=True)
        helper_addresses = {name: int(address, 16) for address, _, name in
                            (line.split() for line in helper_symbols.splitlines()
                             if len(line.split()) == 3)}
        clean_env = {k: v for k, v in os.environ.items() if not k.startswith('IDROID_QEMU_')}
        private = run(qemu, helpers, 'HELPERS_OK\n', clean_env)
        helper_env = dict(env, IDROID_QEMU_SHARED_TB_STORE=str(tmp / 'helper-pool'))
        shared = run(qemu, helpers, 'HELPERS_OK\n', helper_env)
        cases = ('fp_block', 'neon_helper_block', 'scalar_memory_block',
                 'simd_memory_block', 'simd_compute', 'simd_store_block', 'atomic_block')
        for name in cases:
            pc = helper_addresses[name]
            if shared['translated'].count(pc) != 1 or shared['hits'].count(pc) != 1:
                raise RuntimeError(f'{name}: expected translation followed by sibling prehit')
        invalid_env = dict(helper_env, IDROID_QEMU_SHARED_TB_STORE=str(tmp / 'missing' / 'pool'))
        fallback = run(qemu, helpers, 'HELPERS_OK\n', invalid_env)
        if fallback['hits']:
            raise RuntimeError('unavailable helper store did not use private fallback')
        report['helpers'] = {'private': private, 'shared': shared, 'fallback': fallback,
                            'blocks': {name: {'pc': helper_addresses[name],
                                             'translations': shared['translated'].count(helper_addresses[name]),
                                             'prehits': shared['hits'].count(helper_addresses[name])}
                                       for name in cases}}

        smc = tmp / 'smc'
        subprocess.run(['aarch64-linux-gnu-gcc', '-D_GNU_SOURCE', '-O2', '-static',
                        '-pthread', str(source.with_name('translated_shared_tb_fixture.c')),
                        '-o', str(smc)], check=True)
        smc_env = dict(env, IDROID_QEMU_SHARED_TB_STORE=str(tmp / 'smc-pool'))
        run(qemu, smc, 'SHARED_TB_SMC_FORK_OK\n', smc_env)
        report['precache_smc_fork_threads'] = 'pass'
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
