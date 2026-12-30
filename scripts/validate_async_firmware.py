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


def terminate(process, timeout=3):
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
        deadline = time.monotonic() + timeout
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


class ArtifactLogLimitExceeded(RuntimeError):
    pass


def run_program(command, env, output, timeout, file_limit, sparse_arena=False,
                log_limit=16 * 1024 * 1024):
    def limit():
        # Firmware ikernel creates an 8 GiB sparse memfd arena. Its logical
        # length must not be confused with persisted log/cache bytes.
        size = max(file_limit, 8 * 1024**3) if sparse_arena else file_limit
        resource.setrlimit(resource.RLIMIT_FSIZE, (size, size))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    with output.open('wb') as log:
        process = subprocess.Popen(command, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                   stdin=subprocess.DEVNULL, start_new_session=True,
                                   preexec_fn=limit)
        fd = process.stdout.fileno()
        os.set_blocking(fd, False)
        written = 0

        def pump():
            nonlocal written
            while True:
                request = min(65536, log_limit - written + 1)
                try:
                    data = os.read(fd, request)
                except BlockingIOError:
                    return False
                if not data:
                    return True
                allowed = max(0, log_limit - written)
                if allowed:
                    log.write(data[:allowed])
                    written += min(len(data), allowed)
                if len(data) > allowed:
                    return 'overflow'

        def drain_after_stop():
            drain_deadline = time.monotonic() + 1
            while time.monotonic() < drain_deadline:
                ready, _, _ = select.select([fd], [], [], .02)
                if not ready:
                    continue
                result = pump()
                if result is True or result == 'overflow':
                    return result
            return False

        deadline = time.monotonic() + timeout
        try:
            while time.monotonic() < deadline:
                ready, _, _ = select.select([fd], [], [], min(.02, max(0, deadline - time.monotonic())))
                if ready and pump() == 'overflow':
                    terminate(process)
                    raise ArtifactLogLimitExceeded(f'program log exceeded {log_limit} bytes; see {output}')
                # Keep the exited leader unreaped until its group is killed,
                # so its PID cannot be recycled before cleanup completes.
                state = os.waitid(os.P_PID, process.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)
                if state is not None:
                    terminate(process)
                    if drain_after_stop() == 'overflow':
                        raise ArtifactLogLimitExceeded(f'program log exceeded {log_limit} bytes; see {output}')
                    return process.returncode
            terminate(process)
            if drain_after_stop() == 'overflow':
                raise ArtifactLogLimitExceeded(f'program log exceeded {log_limit} bytes; see {output}')
            raise TimeoutError(f'program exceeded {timeout}s; see {output}')
        except BaseException:
            terminate(process)
            raise
        finally:
            process.stdout.close()


def wait_cache_quiescent(path, quiet_seconds=.25, timeout=3):
    """Heuristic only: observe unchanged size, not a writer drain/durability ack."""
    start = time.monotonic()
    deadline = start + timeout
    previous = Path(path).stat().st_size
    unchanged_since = start
    while time.monotonic() < deadline:
        time.sleep(.02)
        size = Path(path).stat().st_size
        now = time.monotonic()
        if size != previous:
            previous = size
            unchanged_since = now
        elif now - unchanged_since >= quiet_seconds:
            return {'method': 'unchanged-file-size', 'quiet_ms': int(quiet_seconds * 1000),
                    'observed_ms': int((now - start) * 1000), 'durability_ack': False}
    raise TimeoutError(f'cache size did not settle for {quiet_seconds}s within {timeout}s')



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
    def writer_limits():
        size = args.file_limit_mib * 1048576
        resource.setrlimit(resource.RLIMIT_FSIZE, (size, size))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    writer = subprocess.Popen([str(args.writer), str(base / 'runtime'), str(base / 'cache/shared_core.tb')],
                              stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, start_new_session=True,
                              preexec_fn=writer_limits)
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
        cache_quiescence = None
        baseline_env = {k: v for k, v in os.environ.items() if not k.startswith('IDROID_QEMU_')}
        for phase in ('control', 'cold', 'warm', 'writer-down'):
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
            if phase == 'warm':
                cache_quiescence = wait_cache_quiescent(base / 'cache/shared_core.tb')
            phase_env = baseline_env if phase == 'control' else env
            results[phase] = run_program(cmd, phase_env, base / (phase + '.log'), args.timeout,
                                         args.file_limit_mib * 1048576, sparse_arena=True,
                                         log_limit=args.log_limit_mib * 1048576)
        baseline = results['control']
        if baseline < 0:
            raise RuntimeError(f'private control terminated by signal {-baseline}; inspect control.log')
        mismatched = {phase: rc for phase, rc in results.items()
                      if phase != 'control' and rc != baseline}
        if mismatched:
            raise RuntimeError(f'async phase exits {mismatched} differ from private control exit {baseline}')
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
        (base / 'result.json').write_text(json.dumps({
            'returncodes': results, 'baseline_returncode': baseline, 'counts': counts,
            'cache_quiescence': cache_quiescence, 'store_sha256': after,
            'limits': {'writer_file_mib': args.file_limit_mib,
                       'ikernel_fsize_bytes': 8 * 1024**3,
                       'artifact_log_mib': args.log_limit_mib,
                       'overlay_tmpfs_mib': args.overlay_mib},
            'writer_shutdown_loss_possible': True,
        }, indent=2) + '\n')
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
    p.add_argument('--log-limit-mib', type=int, default=16)
    p.add_argument('--inside-namespace', action='store_true', help=argparse.SUPPRESS)
    args = p.parse_args()
    if not 1 <= args.timeout <= 120 or not 64 <= args.overlay_mib <= 2048 or not 16 <= args.file_limit_mib <= 256 or not 1 <= args.log_limit_mib <= 64:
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
           '--file-limit-mib', str(args.file_limit_mib), '--log-limit-mib', str(args.log_limit_mib)]
    process = subprocess.Popen(cmd, start_new_session=True)
    def interrupted(signum, _frame):
        raise InterruptedError(f'interrupted by signal {signum}')
    for sig in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, interrupted)
    try:
        rc = process.wait(timeout=4 * args.timeout + 60)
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
