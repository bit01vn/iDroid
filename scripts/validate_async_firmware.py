#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Opt-in disposable-overlay firmware probe; never modifies the source root."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import resource
import re
import select
import signal
import subprocess
import sys
import time

REPO = Path(__file__).resolve().parents[1]


def terminate(process):
    if process.returncode is not None:
        return
    # WNOWAIT keeps the process-group leader's PID reserved until cleanup ends.
    try:
        state = os.waitid(os.P_PID, process.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)
    except ChildProcessError:
        return
    if state is None:
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            state = os.waitid(os.P_PID, process.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)
            if state is not None:
                break
            time.sleep(.02)
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    process.wait(timeout=3)


def check_proc_identity():
    proc_pid = int(Path('/proc/self/stat').read_text().split(' ', 1)[0])
    if proc_pid != os.getpid():
        raise RuntimeError('procfs does not belong to the current PID namespace')


def check_readonly_mounts(mountinfo, roots):
    roots = [Path(root) for root in roots]
    found = set()
    for line in mountinfo.splitlines():
        fields = line.split(' - ', 1)[0].split()
        if len(fields) < 6:
            raise RuntimeError('invalid mountinfo')
        mount = Path(re.sub(r'\\([0-7]{3})', lambda m: chr(int(m[1], 8)), fields[4]))
        options = set(fields[5].split(','))
        for root in roots:
            if mount == root:
                found.add(root)
            if (mount == root or root in mount.parents) and ('ro' not in options or 'rw' in options):
                raise RuntimeError(f'writable mount under protected root: {mount}')
    if found != set(roots):
        raise RuntimeError('read-only root mount missing from mountinfo')


def checked(command):
    subprocess.run(command, check=True, timeout=15, stdin=subprocess.DEVNULL)


def validate_paths(source, output):
    source = source.resolve(strict=True)
    output = output.absolute()
    if not source.is_dir() or source == Path('/'):
        raise ValueError('source must be an existing non-root directory')
    if output.exists() or output.is_symlink():
        raise ValueError('output must be a new path')
    parent = output.parent.resolve(strict=True)
    output = parent / output.name
    if output == source or source in output.parents or output in source.parents:
        raise ValueError('output and source must not contain one another')
    if any(c in str(path) for path in (source, output) for c in ',:\n'):
        raise ValueError('overlay paths cannot contain comma, colon or newline')
    return source, output


def hash_file(path):
    digest = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def run_program(command, env, output, timeout, file_limit):
    def limit():
        resource.setrlimit(resource.RLIMIT_FSIZE, (file_limit, file_limit))
    with output.open('wb') as log:
        process = subprocess.Popen(command, env=env, stdout=log, stderr=subprocess.STDOUT,
                                   stdin=subprocess.DEVNULL, start_new_session=True,
                                   preexec_fn=limit)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            # Keep the exited leader unreaped while killing its process group;
            # its PID cannot be recycled before wait(), avoiding PID reuse.
            state = os.waitid(os.P_PID, process.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)
            if state is not None:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                return process.wait(timeout=3)
            time.sleep(.02)
        terminate(process)
        raise TimeoutError(f'program exceeded {timeout}s; see {output}')



def inner(args):
    check_proc_identity()
    base = args.output
    for name in ('lower', 'overlay', 'merged', 'runtime', 'cache'):
        (base / name).mkdir(mode=0o700)
    checked(['mount', '--make-rprivate', '/'])
    # The original pathname itself and its independent lower bind are read-only.
    checked(['mount', '--bind', str(args.source), str(args.source)])
    checked(['mount', '-o', 'remount,bind,ro', str(args.source)])
    checked(['mount', '--bind', str(args.source), str(base / 'lower')])
    check_readonly_mounts(Path('/proc/self/mountinfo').read_text(), (args.source, base / 'lower'))
    checked(['mount', '-t', 'tmpfs', '-o', f'size={args.overlay_mib}m,mode=0700', 'tmpfs', str(base / 'overlay')])
    upper, work = base / 'overlay/upper', base / 'overlay/work'
    upper.mkdir(mode=0o700)
    work.mkdir(mode=0o700)
    options = f'lowerdir={base}/lower,upperdir={upper},workdir={work},userxattr'
    checked(['mount', '-t', 'overlay', 'overlay', '-o', options, str(base / 'merged')])
    probe = subprocess.run([str(args.qemu), '-idroid-async-tb-probe'], capture_output=True, text=True, timeout=5)
    if (probe.returncode, probe.stdout.strip()) != (0, 'idroid-async-tb-v1'):
        raise RuntimeError('translator does not support the requested async protocol')
    writer = subprocess.Popen([str(args.writer), str(base / 'runtime'), str(base / 'cache/shared_core.tb')],
                              stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, start_new_session=True,
                              preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_FSIZE, (args.file_limit_mib * 1048576,) * 2))
    try:
        ready, _, _ = select.select([writer.stderr], [], [], 5)
        if not ready or os.read(writer.stderr.fileno(), 64).split(b'\n', 1)[0] != b'ready':
            raise RuntimeError('writer did not become ready')
        env = {k: v for k, v in os.environ.items() if not k.startswith('IDROID_QEMU_')}
        env.update(IDROID_QEMU_ASYNC_TB='1', IDROID_QEMU_ASYNC_DIR=str(base / 'runtime'),
                   IDROID_QEMU_ASYNC_CORE_STORE=str(base / 'cache/shared_core.tb'),
                   IDROID_QEMU_SHARED_TB_MULTI='1', IDROID_QEMU_SHARED_TB_DIR=str(base / 'cache'),
                   IDROID_QEMU_PORTABLE_TB='1', IDROID_QEMU_PRECACHE='1', IDROID_QEMU_SHARED_TB_TRACE='1')
        results = {}
        for phase in ('cold', 'warm', 'writer-down'):
            if phase == 'writer-down':
                terminate(writer)
                if writer.returncode != 0:
                    raise RuntimeError(f'writer exited {writer.returncode}')
                (base / 'writer.log').write_bytes(writer.stderr.read())
                before = hash_file(base / 'cache/shared_core.tb')
            scratch = base / 'overlay' / ('scratch-' + phase)
            scratch.mkdir(mode=0o700)
            cmd = [str(args.qemu), '-cpu', 'max,pauth=off', '-tb-size', '16', str(args.ikernel),
                   '--syscall-user-dispatch', '--exec-validation-helper', str(args.helper),
                   '--root', str(base / 'merged'), '--scratch', str(scratch), '--panel-port', '0', args.program]
            results[phase] = run_program(cmd, env, base / (phase + '.log'), args.timeout, args.file_limit_mib * 1048576)
            if results[phase] != 0:
                raise RuntimeError(f'{phase} exited {results[phase]}; see log')
        counts = {}
        for phase in results:
            text = (base / (phase + '.log')).read_text(errors='replace')
            counts[phase] = {
                'sent': sum(map(int, re.findall(r'idroid-async-tb pid=\d+ sent=(\d+)', text))),
                'prehits': sum(map(int, re.findall(r'idroid-shared-tb summary prehit=(\d+)', text))),
            }
        if not counts['cold']['sent'] or not counts['warm']['prehits']:
            raise RuntimeError('cold enqueue or warm prehit missing; inspect logs')
        after = hash_file(base / 'cache/shared_core.tb')
        if before != after:
            raise RuntimeError('writer-down run modified the store')
        (base / 'result.json').write_text(json.dumps({'returncodes': results, 'counts': counts, 'store_sha256': after, 'writer_shutdown_loss_possible': True}, indent=2) + '\n')
    finally:
        terminate(writer)
        writer.stderr.close()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    for name in ('qemu', 'ikernel', 'helper', 'writer'):
        p.add_argument('--' + name, type=Path, required=True)
    p.add_argument('--program', choices=('/bin/ps', '/bin/df'), default='/bin/ps')
    p.add_argument('--timeout', type=int, default=30)
    p.add_argument('--overlay-mib', type=int, default=1024)
    p.add_argument('--file-limit-mib', type=int, default=256)
    p.add_argument('--inside-namespace', action='store_true', help=argparse.SUPPRESS)
    args = p.parse_args()
    if not 1 <= args.timeout <= 120 or not 64 <= args.overlay_mib <= 2048 or not 16 <= args.file_limit_mib <= 512:
        p.error('timeout or size limit outside permitted bounds')
    for name in ('qemu', 'ikernel', 'helper', 'writer'):
        path = getattr(args, name).resolve(strict=True)
        if not path.is_file() or not os.access(path, os.X_OK):
            p.error(f'{name} must be an executable file')
        setattr(args, name, path)
    if args.inside_namespace:
        inner(args)
        return
    args.source, args.output = validate_paths(args.source, args.output)
    args.output.mkdir(mode=0o700)
    cmd = ['unshare', '--user', '--map-root-user', '--mount', '--pid', '--fork', '--kill-child', '--mount-proc', sys.executable,
           str(Path(__file__).resolve()), '--inside-namespace', '--source', str(args.source), '--output', str(args.output),
           '--qemu', str(args.qemu), '--ikernel', str(args.ikernel), '--helper', str(args.helper), '--writer', str(args.writer),
           '--program', args.program, '--timeout', str(args.timeout), '--overlay-mib', str(args.overlay_mib),
           '--file-limit-mib', str(args.file_limit_mib)]
    process = subprocess.Popen(cmd, start_new_session=True)
    def interrupted(signum, _frame):
        raise InterruptedError(f'interrupted by signal {signum}')
    for sig in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, interrupted)
    try:
        rc = process.wait(timeout=3 * args.timeout + 60)
    except subprocess.TimeoutExpired:
        terminate(process)
        raise TimeoutError('namespace run exceeded its total deadline')
    except BaseException:
        terminate(process)
        raise
    if rc:
        raise SystemExit(rc)


if __name__ == '__main__':
    main()
