#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Opt-in protected full-UI cold/warm observation in one disposable overlay."""
import argparse
import json
import os
import plistlib
import resource
import stat
from pathlib import Path
import shutil
import select
import threading
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts import observe_private_home
from scripts import validate_async_firmware as safety
from scripts.ikernel_diag_args_policy import IkernelDiagnosticArgsPolicy
from tools.linux_x86.linux_session import LinuxSession


def apply_ikernel_diag_args_env(environment, raw_args):
    """Validate opt-in diagnostic args and set the session env var only when non-empty."""
    tokens = IkernelDiagnosticArgsPolicy.parse_and_validate(raw_args)
    if tokens:
        environment['IDROID_SESSION_IKERNEL_DIAG_ARGS'] = IkernelDiagnosticArgsPolicy.format_env_value(tokens)


def validate_gpu_bundle(path):
    """The kernel overlays this directory on the guest bundle, not its parent."""
    try:
        directory = Path(path).resolve(strict=True)
        with (directory / 'Info.plist').open('rb') as source:
            info = plistlib.load(source)
    except (OSError, ValueError) as exc:
        raise ValueError('gpu bundle must point to the bundle directory containing Info.plist') from exc
    executable = info.get('CFBundleExecutable') if isinstance(info, dict) else None
    if (not isinstance(executable, str) or not executable or
            Path(executable).name != executable or executable in ('.', '..') or
            not (directory / executable).is_file()):
        raise ValueError('gpu bundle must contain its CFBundleExecutable file')
    return directory


def effective_cgroup_limits(cgroup, mount):
    """Read inherited v2 caps, including any stricter ancestor."""
    mount, current = Path(mount), Path(mount) / str(cgroup).lstrip('/')
    if not current.is_dir() or mount not in (current, *current.parents):
        raise RuntimeError('current cgroup not visible')
    memory, cpu = [], []
    while True:
        for name, values in (('memory.max', memory), ('cpu.max', cpu)):
            path = current / name
            if not path.exists():
                continue
            fields = path.read_text().split()
            if fields and fields[0] != 'max':
                values.append(int(fields[0]) if name == 'memory.max' else int(fields[0]) / int(fields[1]))
        if current == mount:
            break
        current = current.parent
    if not memory or not cpu:
        raise RuntimeError('a finite inherited cgroup memory and CPU limit is required')
    return min(memory), min(cpu)


def verify_cgroup():
    lines = Path('/proc/self/cgroup').read_text().splitlines()
    paths = [line[3:] for line in lines if line.startswith('0::')]
    if len(paths) != 1:
        raise RuntimeError('unified cgroup v2 is required')
    memory, cpu = effective_cgroup_limits(paths[0], '/sys/fs/cgroup')
    if memory > 16 * 1024**3 or cpu > 16:
        raise RuntimeError('cgroup must limit memory to <=16 GiB and CPU to <=16 cores')
    return {'memory_max_bytes': memory, 'cpu_max_cores': cpu}


def validate_socket_paths(output):
    # mkdtemp uses six random characters; sockaddr_un.sun_path includes NUL.
    candidate = output / 'overlay/state-cold/shared-tb-XXXXXX/writer.sock'
    if len(os.fsencode(candidate)) >= 108:
        raise ValueError('output path is too long for session Unix sockets')


def available_ports(panel, web):
    if (not all(1024 <= p <= 65535 for p in (panel, web)) or panel >= 65535 or
            web in (panel, panel + 1)):
        raise ValueError('panel and web ports must be distinct, and web must not overlap panel audio (panel + 1)')
    sockets = []
    try:
        for port in (panel, panel + 1, web):
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sockets.append(sock)
            # A stopped HTTP session can leave TIME_WAIT sockets. Match the
            # server's reuse policy while still rejecting a live listener.
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(('127.0.0.1', port))
    finally:
        for sock in sockets:
            sock.close()


def panel_status(port):
    try:
        with urllib.request.urlopen(f'http://127.0.0.1:{port}/api/metrics', timeout=.5) as response:
            data = response.read(256 * 1024 + 1)
        if len(data) > 256 * 1024:
            raise ValueError('metrics response exceeds limit')
        metrics = json.loads(data)
        bridge = metrics.get('panel', metrics)
        return {'connected': bridge.get('connected'), 'frames': bridge.get('frames'),
                'encoder': bridge.get('encoder'), 'stream_id': bridge.get('stream_id'),
                'connection_generation': bridge.get('connection_generation'),
                'recent_frames': bridge.get('recent_frames')}
    except (OSError, ValueError, TypeError, AttributeError):
        return None


def run_home_observer(args, artifact, name, start_ns, deadline_s):
    from PIL import Image

    with Image.open(args.reference_a) as img_a, Image.open(args.reference_b) as img_b:
        dimensions = img_a.size
        refs = [observe_private_home.features(img_a), observe_private_home.features(img_b)]
    transport = observe_private_home.HttpTransport(f'http://127.0.0.1:{args.web_port}')
    timeout_s = max(0.1, deadline_s - time.monotonic())
    obs = observe_private_home.observe(
        transport, refs, dimensions, artifact, start_ns,
        timeout_s=timeout_s, interval_s=0.5, swipe=True,
        retry_swipe_seconds=3.0, stable_scene_seconds=1.0,
        retry_requires_fresh_frame=getattr(args, 'home_retry_fresh_frame', False),
        reference_sha256=observe_private_home.sha256_files((args.reference_a, args.reference_b)))
    verification = None
    home_appearance_ns = None
    home_response_ns = None
    if isinstance(obs.get('a'), dict):
        a_first = obs['a']['first']
        a_conf = obs['a']['confirmed']
        home_appearance_ns = a_first['published_ns']
        if obs.get('outcome') in ('a_confirmed', 'b_confirmed'):
            verification = {
                'source': 'observe_private_home',
                'outcome': obs['outcome'],
                'run_id': args.output.name,
                'phase': name,
                'stream': a_conf['stream'],
                'stream_id': a_conf['stream'],
                'connection_generation': a_conf['generation'],
                'frame': a_conf['revision'],
                'timestamp': a_conf['published_ns'],
                'a_first_published_ns': a_first['published_ns'],
                'a_confirmed_published_ns': a_conf['published_ns'],
            }
    if isinstance(obs.get('b'), dict):
        b_conf = obs['b']['confirmed']
        home_response_ns = obs['b'].get('readiness_upper_bound_ns', b_conf['published_ns'])
        if verification is not None:
            verification['b_confirmed_published_ns'] = b_conf['published_ns']
    return obs, verification, home_appearance_ns, home_response_ns



def valid_home_b_confirmation(observation):
    """Require A and B confirmations from one advancing panel stream."""
    if not isinstance(observation, dict) or observation.get('outcome') != 'b_confirmed':
        return False
    a, b = observation.get('a'), observation.get('b')
    if not isinstance(a, dict) or not isinstance(b, dict):
        return False
    a, b = a.get('confirmed'), b.get('confirmed')
    if not isinstance(a, dict) or not isinstance(b, dict):
        return False
    stream, generation = a.get('stream'), a.get('generation')
    return (isinstance(stream, str) and bool(stream) and
            isinstance(generation, int) and not isinstance(generation, bool) and generation >= 0 and
            b.get('stream') == stream and isinstance(b.get('generation'), int) and
            not isinstance(b.get('generation'), bool) and b['generation'] == generation and
            isinstance(a.get('revision'), int) and not isinstance(a.get('revision'), bool) and
            isinstance(b.get('revision'), int) and not isinstance(b.get('revision'), bool) and
            a['revision'] > 0 and b['revision'] > a['revision'])


def record_frame_observation(result, status, observed_ns):
    """Record sampled counter progress and source timestamps for the current connection."""
    if not status or status.get('connected') is not True:
        return
    stream, generation, count = (status.get('stream_id'), status.get('connection_generation'),
                                 status.get('frames'))
    if (not isinstance(stream, str) or not stream or not isinstance(generation, int) or
            isinstance(generation, bool) or generation < 0 or not isinstance(count, int) or
            isinstance(count, bool) or count < 0):
        return
    epochs = result['frame_observations']
    counter_reset = bool(epochs and (epochs[-1]['stream_id'], epochs[-1]['connection_generation']) ==
                         (stream, generation) and count < epochs[-1]['max_frames'])
    if (not epochs or (epochs[-1]['stream_id'], epochs[-1]['connection_generation']) != (stream, generation)
            or counter_reset):
        epochs.append({'stream_id': stream, 'connection_generation': generation,
                       'first_poll_ns': observed_ns, 'last_poll_ns': observed_ns,
                       'last_progress_poll_ns': observed_ns, 'max_frames': 0,
                       'unchanged_counter_since_poll_ns': None, 'source_frames': {},
                       'counter_reset_without_generation_change': counter_reset})
    epoch = epochs[-1]
    epoch['last_poll_ns'] = observed_ns
    if count > epoch['max_frames']:
        epoch['max_frames'] = count
        epoch['last_progress_poll_ns'] = observed_ns
        epoch['unchanged_counter_since_poll_ns'] = observed_ns
    records = status.get('recent_frames')
    if epoch['counter_reset_without_generation_change'] or not isinstance(records, list):
        return
    for frame in records:
        if not isinstance(frame, dict):
            continue
        number, stamp = frame.get('frame'), frame.get('monotonic_ns')
        if (isinstance(number, int) and not isinstance(number, bool) and number in (1, 2) and
                number <= count and frame.get('connection_generation') == generation and
                not isinstance(frame.get('connection_generation'), bool) and
                isinstance(stamp, int) and not isinstance(stamp, bool) and
                result['start_ns'] <= stamp <= observed_ns):
            epoch['source_frames'].setdefault(str(number), {
                'encode_done_ns': stamp, 'observed_poll_ns': observed_ns})


def bounded_artifacts(state, destination, limit=16 * 1024 * 1024):
    destination.mkdir(mode=0o700, parents=True, exist_ok=True)
    for source in state.glob('*.log'):
        if not source.is_file() or source.is_symlink():
            continue
        with source.open('rb') as src, (destination / source.name).open('wb') as dst:
            shutil.copyfileobj(_LimitedReader(src, limit), dst, 1024 * 1024)
    diagnostics = sorted(Path(state).glob('tcg-diagnostics.*'))
    if diagnostics:
        target = destination / 'tcg-diagnostics'
        target.mkdir(mode=0o700, exist_ok=True)
        remaining = limit
        for source in diagnostics:
            info = source.lstat()
            if not stat.S_ISREG(info.st_mode) or remaining <= 0:
                continue
            amount = min(info.st_size, remaining)
            name = source.name.removeprefix('tcg-diagnostics.')
            with source.open('rb') as src, (target / name).open('wb') as dst:
                shutil.copyfileobj(_LimitedReader(src, amount), dst, 1024 * 1024)
            remaining -= amount
    metadata = state / 'session.json'
    if metadata.is_file() and not metadata.is_symlink() and metadata.stat().st_size <= 1024 * 1024:
        shutil.copyfile(metadata, destination / 'session.json')


def disk_source(source, overlay_mib):
    """The kernel's internal APFS container is beside, not inside, its root."""
    image = source.parent / 'disks/disk0s1'
    info = image.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_size <= 0 or
            info.st_size > 256 * 1024**3 or
            info.st_blocks * 512 > overlay_mib * 1024**2 // 2):
        raise RuntimeError('virtual disk must be regular, sparse and fit the disposable overlay budget')
    return image, info


REGISTRY_RELATIVE = Path('System/Library/Caches/idroid')
REGISTRY_FILES = ('registry.version', 'registry.bin', 'DeviceTree')
UNSERVED_DISPLAY_PIPE = b'ext-display-subsystem'


def registry_snapshot(root):
    """Capture registry stamp/tree content hashes without copying firmware data."""
    directory = Path(root) / REGISTRY_RELATIVE
    snapshot = {}
    for name in REGISTRY_FILES:
        path = directory / name
        try:
            info = path.lstat()
        except FileNotFoundError:
            snapshot[name] = None
            continue
        if not stat.S_ISREG(info.st_mode):
            raise RuntimeError(f'registry input is not a regular file: {path}')
        item = {'size_bytes': info.st_size, 'sha256': safety.hash_file(path)}
        if name == 'registry.version':
            item['stamp'] = path.read_text(errors='replace')[:128]
        snapshot[name] = item
    return snapshot


def registry_has_unserved_display_pipe(root):
    path = Path(root) / REGISTRY_RELATIVE / 'registry.bin'
    overlap = b''
    try:
        source = path.open('rb')
    except FileNotFoundError:
        return False
    with source:
        while chunk := source.read(65536):
            data = overlap + chunk
            if UNSERVED_DISPLAY_PIPE in data:
                return True
            overlap = data[-(len(UNSERVED_DISPLAY_PIPE) - 1):]
    return False


def refresh_registry_overlay(args, merged):
    """Run fwprep only on the writable merged root and prove the lower root stayed intact."""
    args.output.mkdir(mode=0o700, parents=True, exist_ok=True)
    source_before = registry_snapshot(args.source)
    merged_before = registry_snapshot(merged)
    if source_before != merged_before:
        raise RuntimeError('overlay registry does not initially match the read-only source root')
    command = [str(args.fwprep), 'registry', '-root', str(merged)]
    record = {'command': command, 'source_before': source_before,
              'merged_before': merged_before, 'source_read_only': True,
              'unserved_display_pipe': {'source_before': registry_has_unserved_display_pipe(args.source),
                                        'merged_before': registry_has_unserved_display_pipe(merged)}}
    log_path = args.output / 'registry-refresh.log'
    try:
        completed = subprocess.run(command, env=filtered_session_environment(os.environ),
                                   stdin=subprocess.DEVNULL, capture_output=True, timeout=120,
                                   check=False)
        output = completed.stdout + completed.stderr
        log_path.write_bytes(output[:1024 * 1024])
        record['return_code'] = completed.returncode
        record['output_bytes'] = len(output)
        if len(output) > 1024 * 1024:
            raise RuntimeError('fwprep registry output exceeded the 1 MiB artifact limit')
        merged_after = registry_snapshot(merged)
        source_after = registry_snapshot(args.source)
        record['merged_after'] = merged_after
        record['source_after'] = source_after
        record['unserved_display_pipe']['source_after'] = registry_has_unserved_display_pipe(args.source)
        record['unserved_display_pipe']['merged_after'] = registry_has_unserved_display_pipe(merged)
        if source_after != source_before:
            raise RuntimeError('fwprep changed registry files in the protected source root')
        if completed.returncode != 0:
            raise RuntimeError(f'fwprep registry refresh failed with exit {completed.returncode}')
        if not merged_after.get('registry.version') or not merged_after.get('registry.bin'):
            raise RuntimeError('fwprep did not leave a stamped registry in the overlay root')
        if record['unserved_display_pipe']['merged_after']:
            raise RuntimeError('fwprep registry refresh left unserved display pipe in overlay root')
        record['verified'] = True
        return record
    except (OSError, subprocess.TimeoutExpired, RuntimeError) as exc:
        record['verified'] = False
        record['error'] = str(exc)
        if not log_path.exists():
            log_path.write_text(str(exc) + '\n')
        raise
    finally:
        (args.output / 'registry-refresh.json').write_text(json.dumps(record, indent=2) + '\n')


def stage_disk(args, image, info):
    base = args.output
    directory = image.parent
    safety.checked(['mount', '--bind', str(directory), str(directory)])
    safety.checked(['mount', '-o', 'remount,bind,ro', str(directory)])
    safety.check_readonly_mounts(Path('/proc/self/mountinfo').read_text(), (directory,))
    target = base / 'overlay/disks'
    target.mkdir(mode=0o700)
    safety.checked(['cp', '--sparse=always', '--reflink=auto', '--', str(image), str(target / image.name)])
    if (target / image.name).stat().st_size != info.st_size:
        raise RuntimeError('disposable virtual disk has the wrong logical length')
    (base / 'disks').symlink_to(target, target_is_directory=True)
    (base / 'disk-staging.json').write_text(json.dumps({
        'logical_bytes': info.st_size, 'source_allocated_bytes': info.st_blocks * 512,
        'copy_location': str(target / image.name), 'source_read_only': True,
        'copy_storage': 'size-capped disposable tmpfs; sparse holes retained',
    }, indent=2) + '\n')


class _LimitedReader:
    def __init__(self, source, remaining):
        self.source, self.remaining = source, remaining
    def read(self, size):
        data = self.source.read(min(size, self.remaining))
        self.remaining -= len(data)
        return data


TCG_DIAGNOSTICS_ENV = 'IDROID_QEMU_TCG_DIAGNOSTICS'
GPU_HOST_P_CORES_ENV = 'IDROID_GPU_HOST_P_CORES'
EXEC_PAGE_CACHE_ENV = 'IDROID_QEMU_EXEC_PAGE_CACHE'
HYBRID_SHARED_JIT_ENV = 'IDROID_QEMU_HYBRID_SHARED_JIT'
ACTIVATION_LOG_ENV = 'IDROID_QEMU_ACTIVATION_LOG'


def filtered_session_environment(environment):
    """Discard inherited iDroid/QEMU overrides before applying explicit flags."""
    return {key: value for key, value in environment.items()
            if not key.startswith(('IDROID_', 'QEMU_'))}


def session_environment(environment, state, enabled, exec_page_cache=False, hybrid_shared_jit=False, syscall_profile=False, boot_milestones=False):
    """Keep diagnostics, exec page cache, and hybrid shared JIT opt-in and scope QEMU output to this phase."""
    result = dict(environment)
    result.pop(TCG_DIAGNOSTICS_ENV, None)
    result.pop(EXEC_PAGE_CACHE_ENV, None)
    result.pop(HYBRID_SHARED_JIT_ENV, None)
    result.pop(ACTIVATION_LOG_ENV, None)
    result.pop('IDROID_IKERNEL_SYSCALL_PROFILE', None)
    result.pop('IDROID_BOOT_MILESTONES', None)
    if enabled:
        result[TCG_DIAGNOSTICS_ENV] = str(Path(state) / 'tcg-diagnostics')
    if exec_page_cache:
        result[EXEC_PAGE_CACHE_ENV] = '1'
        result[ACTIVATION_LOG_ENV] = str(Path(state) / 'qemu-activation.log')
    if hybrid_shared_jit:
        jit_dir = Path(state) / 'hybrid-shared-jit'
        jit_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        jit_dir.chmod(0o700)
        result[HYBRID_SHARED_JIT_ENV] = str(jit_dir)
        result.setdefault(ACTIVATION_LOG_ENV, str(Path(state) / 'qemu-activation.log'))
    if syscall_profile:
        result['IDROID_IKERNEL_SYSCALL_PROFILE'] = '1'
    if boot_milestones:
        result['IDROID_BOOT_MILESTONES'] = '1'
    return result


def read_activation_evidence(state):
    """Read QEMU activation log from state directory before cleanup."""
    log_path = Path(state) / 'qemu-activation.log'
    if not log_path.exists():
        return {
            'log_present': False,
            'exec_page_cache_confirmed': False,
            'hybrid_shared_jit_confirmed': False,
            'raw': None,
        }
    raw = log_path.read_text(encoding='utf-8', errors='replace')
    return {
        'log_present': True,
        'exec_page_cache_confirmed': 'exec_page_cache=1' in raw,
        'hybrid_shared_jit_confirmed': 'hybrid_shared_jit=1' in raw,
        'raw': raw,
    }


def gpu_host_affinity_environment(environment, any_core):
    """Opt out of linux_session's default P-core-only gpu-host affinity."""
    result = dict(environment)
    result.pop(GPU_HOST_P_CORES_ENV, None)
    if any_core:
        # linux_session.py skips sched_setaffinity when this is exactly "0".
        result[GPU_HOST_P_CORES_ENV] = '0'
    return result


def tcg_diagnostics_size(state):
    total = 0
    for path in Path(state).glob('tcg-diagnostics.*'):
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode):
            raise RuntimeError('TCG diagnostics output is not a regular file')
        total += info.st_size
    return total


class LogPump:
    """Drain session FIFOs continuously while keeping each artifact bounded."""
    def __init__(self, state, destination, limit):
        self.entries = []
        self.limit = limit
        self.overflow = False
        self.stop_event = threading.Event()
        for role in ('ikernel', 'gpu-host', 'web-panel'):
            fifo = state / (role + '.log')
            os.mkfifo(fifo, 0o600)
            fd = os.open(fifo, os.O_RDWR | os.O_NONBLOCK | os.O_CLOEXEC)
            # Small timeline/profile records must be visible before shutdown;
            # the FIFO reader already batches bytes and enforces the byte cap.
            output = (destination / (role + '.log')).open('wb', buffering=0)
            self.entries.append([fd, output, 0])
        self.thread = threading.Thread(target=self._run, daemon=True)

    def start(self):
        self.thread.start()

    def _run(self):
        while True:
            ready, _, _ = select.select([e[0] for e in self.entries], [], [], .1)
            if self.stop_event.is_set() and not ready:
                break
            for entry in self.entries:
                if entry[0] not in ready:
                    continue
                try:
                    data = os.read(entry[0], 65536)
                except BlockingIOError:
                    continue
                allowed = max(0, self.limit - entry[2])
                entry[1].write(data[:allowed])
                entry[2] += min(len(data), allowed)
                if len(data) > allowed:
                    self.overflow = True

    def close(self):
        self.stop_event.set()
        self.thread.join(timeout=2)
        if self.thread.is_alive():
            raise RuntimeError('log pump did not stop')
        for fd, output, _ in self.entries:
            os.close(fd)
            output.close()


def run_command(command, environment, log, timeout, limit=2 * 1024 * 1024):
    # No preexec_fn: the bounded role-log pump is already running in a thread.
    process = subprocess.Popen(command, env=environment, stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               start_new_session=True)
    fd = process.stdout.fileno()
    os.set_blocking(fd, False)
    written = 0
    deadline = time.monotonic() + timeout
    try:
        with log.open('wb') as output:
            while time.monotonic() < deadline:
                ready, _, _ = select.select([fd], [], [], .05)
                if ready:
                    try:
                        data = os.read(fd, 65536)
                    except BlockingIOError:
                        data = b''
                    if written + len(data) > limit:
                        raise RuntimeError('session command log limit exceeded')
                    output.write(data)
                    written += len(data)
                state = os.waitid(os.P_PID, process.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)
                if state is not None:
                    safety.terminate(process)
                    # Drain remaining output after the child has exited.
                    while True:
                        try:
                            data = os.read(fd, 65536)
                        except BlockingIOError:
                            break
                        if not data:
                            break
                        if written + len(data) > limit:
                            raise RuntimeError('session command log limit exceeded')
                        output.write(data)
                        written += len(data)
                    return process.returncode
        raise TimeoutError('session command exceeded deadline')
    finally:
        safety.terminate(process)
        process.stdout.close()


def execute_session(action, environment, args, state, log):
    cmd = [sys.executable, '-m', 'tools.linux_x86.linux_session', action]
    if action == 'start':
        cmd += ['--root', str(args.output / 'merged'), '--gpu', '--surface-ram', str(args.surface_mib)]
        if not getattr(args, 'full_host_services', False):
            cmd += ['--no-host-network', '--no-host-audio']
        cmd += ['--panel-port', str(args.panel_port),
                '--web-port', str(args.web_port), '--translation-cache-mib', str(args.tb_mib)]
        if args.mode == 'async':
            cmd += ['--shared-tb-multi', '--shared-tb-async', '--shared-tb-dir', str(args.output / 'cache')]
    return run_command(cmd, environment, log, 45)


def start_collector(args, state, artifact, name, started_ns):
    collector = ROOT / 'scripts/collect_linux_x86_ui_soak.py'
    if not collector.is_file():
        raise RuntimeError('passive UI collector is unavailable')
    arm = 'private' if args.mode == 'private' else 'async-' + name
    output = artifact / 'metrics.jsonl'
    command = [sys.executable, str(collector), '--state-dir', str(state),
               '--panel-url', f'http://127.0.0.1:{args.web_port}', '--run-id', args.output.name,
               '--arm', arm, '--launch-monotonic-ns', str(started_ns),
               '--duration-s', str(args.boot_seconds + args.soak_seconds + 90),
               '--interval-s', '1', '--out', str(output)]
    if getattr(args, 'boot_metrics', False):
        command.append('--boot-metrics')
    if getattr(args, 'boot90_profile', False):
        command += ['--boot90-profile', '--boot90-profile-interval-s',
                    str(getattr(args, 'boot90_profile_interval_s', 1.0))]
    collector_err = (artifact / 'collector.stderr.log').open('wb')
    process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=collector_err, start_new_session=True)
    collector_err.close()
    try:
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if output.is_file() and output.stat().st_size:
                with output.open('rb') as file:
                    if b'\n' in file.read(65536):
                        return process
            if process.poll() is not None:
                raise RuntimeError('passive collector exited before first sample')
            time.sleep(.02)
        raise TimeoutError('passive collector did not publish its first sample')
    except BaseException:
        safety.terminate(process)
        raise


def phase_start_reference(name, full_run_start_ns, phase_setup_start_ns):
    """Return the start marker used for end-to-end phase timing."""
    if name == 'cold' and isinstance(full_run_start_ns, int) and not isinstance(full_run_start_ns, bool):
        return {'kind': 'full_run_start_ns', 'monotonic_ns': full_run_start_ns}
    return {'kind': 'phase_setup_start_ns', 'monotonic_ns': phase_setup_start_ns}


def aggregate_result(args, results):
    full_start = getattr(args, 'full_run_start_ns', None)
    return {
        'full_run_start_ns': full_start,
        'root_setup_start_ns': getattr(args, 'root_setup_start_ns', None),
        'phase_start_references': {
            result.get('phase', str(index)): result.get('readiness_start_reference')
            for index, result in enumerate(results)
        },
        'mode': args.mode, 'boots': results, 'same_overlay_for_boots': True,
        'cache_limit_mib': args.cache_mib, 'overlay_limit_mib': args.overlay_mib,
        'log_limit_mib': args.log_mib, 'frame_counter_only_not_ui_acceptance': True,
        'registry_refresh': ('registry-refresh.json'
                             if getattr(args, 'refresh_registry', False) else None),
        'gpu_host_any_core': bool(getattr(args, 'gpu_host_any_core', False)),
    }


def host_service_evidence(session, snapshot, requested):
    """Record bridge presence and start-time-checked liveness from session state."""
    snapshot = snapshot if isinstance(snapshot, dict) else {}
    return {name: {'requested': bool(requested),
                   'in_snapshot': isinstance(snapshot.get(name), dict),
                   'alive_before_stop': session.alive(snapshot.get(name))}
            for name in ('host-network', 'host-audio')}


def read_browser_observation(artifact, run_id, phase, start_ns=None, now_ns=None):
    """Return a complete ordered browser A/click/B record, or None while pending."""
    path = artifact / 'browser-observation.jsonl'
    try:
        if path.is_symlink() or path.stat().st_size > 16 * 1024:
            return None
        lines = path.read_text(encoding='utf-8').splitlines()
    except (OSError, UnicodeError):
        return None
    if len(lines) != 3:
        return None
    try:
        records = [json.loads(line) for line in lines]
        if any(not isinstance(record, dict) for record in records):
            return None
    except (ValueError, TypeError):
        return None
    if [record.get('event') for record in records] != [
            'home_a_stable', 'trusted_next_click', 'home_b_stable']:
        return None
    identity = (records[0].get('stream_id'), records[0].get('connection_generation'))
    stamps = [record.get('host_received_monotonic_ns') for record in records]
    if (not isinstance(identity[0], str) or not identity[0] or
            any(not isinstance(record.get('connection_generation'), int) or
                isinstance(record.get('connection_generation'), bool) or
                record['connection_generation'] < 0 for record in records) or
            any((record.get('run_id') != run_id or record.get('phase') != phase or
                 record.get('schema') != 'boot60_browser_observation.v1' or
                 (record.get('stream_id'), record.get('connection_generation')) != identity)
                for record in records) or
            any(not isinstance(stamp, int) or isinstance(stamp, bool) or stamp < 0 for stamp in stamps) or
            not stamps[0] <= stamps[1] <= stamps[2] or
            (start_ns is not None and (not isinstance(start_ns, int) or isinstance(start_ns, bool) or
                                       stamps[0] < start_ns)) or
            (now_ns is not None and (not isinstance(now_ns, int) or isinstance(now_ns, bool) or
                                     stamps[2] > now_ns))):
        return None
    for event, record in zip(('home_a_stable', 'trusted_next_click', 'home_b_stable'), records):
        if event == 'trusted_next_click':
            if record.get('score') is not None or record.get('stable_ms') is not None:
                return None
        else:
            score, stable_ms = record.get('score'), record.get('stable_ms')
            if (isinstance(score, bool) or not isinstance(score, (int, float)) or
                    not 0 <= score <= 255 or not isinstance(stable_ms, int) or
                    isinstance(stable_ms, bool) or stable_ms < 1000):
                return None
    return {'events': records, 'stream_id': identity[0], 'connection_generation': identity[1],
            'home_b_host_received_monotonic_ns': stamps[2],
            'timing_semantics': 'host receipt upper bound after browser-side stable image; not compositor proof'}


def read_home_marker(artifact, run_id, phase, start_ns, now_ns, observed_frames, stream_id, generation):
    """Accept only a recent manual verification tied to this run and image."""
    marker = artifact / 'home-verified.json'
    try:
        if marker.is_symlink() or marker.stat().st_size > 16384:
            return None
        data = json.loads(marker.read_text())
        if not isinstance(data, dict) or data.get('run_id') != run_id or data.get('phase') != phase:
            return None
        verified = data.get('verification_monotonic_ns')
        frame_count = data.get('frame_count')
        image = data.get('image')
        if (not isinstance(verified, int) or isinstance(verified, bool) or not start_ns <= verified <= now_ns or
                not isinstance(frame_count, int) or isinstance(frame_count, bool) or frame_count <= 0 or
                frame_count > observed_frames or not isinstance(image, str) or not image or
                not isinstance(stream_id, str) or not stream_id or
                not isinstance(generation, int) or isinstance(generation, bool) or generation < 0 or
                data.get('stream_id') != stream_id or data.get('connection_generation') != generation or
                isinstance(data.get('connection_generation'), bool)):
            return None
        picture = (artifact / image).resolve()
        if picture.parent != artifact.resolve() or not picture.is_file() or picture.is_symlink() or picture.stat().st_size == 0:
            return None
        result = {'verification_monotonic_ns': verified,
                  'frame_count': frame_count, 'stream_id': stream_id,
                  'connection_generation': generation, 'image': str(picture)}
        image_revision = data.get('image_revision')
        if isinstance(image_revision, (str, int)) and not isinstance(image_revision, bool):
            result['image_revision'] = image_revision
        return result
    except (OSError, ValueError, TypeError):
        return None


def observe_boot(args, env, state, name, phase_setup_start_ns=None):
    artifact = args.output / name
    artifact.mkdir(mode=0o700)
    phase_setup_start_ns = (phase_setup_start_ns if isinstance(phase_setup_start_ns, int)
                            and not isinstance(phase_setup_start_ns, bool) else time.monotonic_ns())
    full_run_start_ns = getattr(args, 'full_run_start_ns', None)
    start_reference = phase_start_reference(name, full_run_start_ns, phase_setup_start_ns)
    start_ns = time.monotonic_ns()
    started = start_ns / 1_000_000_000
    result = {'phase': name, 'start_ns': start_ns, 'first_connected_s': None,
              'full_run_start_ns': full_run_start_ns,
              'root_setup_start_ns': getattr(args, 'root_setup_start_ns', None),
              'phase_setup_start_ns': phase_setup_start_ns,
              'readiness_start_reference': start_reference,
              'first_frame_s': None, 'max_frames': 0, 'polls': 0, 'poll_errors': 0,
              'soak_completed': False, 'home_marker_required': args.require_home_marker,
              'home_verification': None, 'home_appearance_ns': None, 'home_response_ns': None,
              'browser_observation': None, 'browser_home_response_ns': None,
              'tcg_diagnostics_enabled': bool(getattr(args, 'tcg_diagnostics', False)),
              'requested_config': {
                  'exec_page_cache': bool(getattr(args, 'exec_page_cache', False)),
                  'hybrid_shared_jit': bool(getattr(args, 'hybrid_shared_jit', False)),
              },
              'effective_config': None,
              'frame_observations': [],
              'timing_notes': {'first_connected_s': 'poll start relative to start_ns',
                               'first_frame_s': 'poll start relative to start_ns',
                               'source_frames': 'panel encode completion; observed at poll end',
                               'home_verification': 'manual verification; not Home appearance or response',
                               'unchanged_counter_since_poll_ns': 'sampled lower bound; not proof of a frozen image'}}
    session = LinuxSession(state)
    pump = LogPump(state, artifact, args.log_mib * 1024**2)
    pump.start()
    collector = None
    snapshot = {}
    exec_page_cache_requested = bool(getattr(args, 'exec_page_cache', False))
    hybrid_shared_jit_requested = bool(getattr(args, 'hybrid_shared_jit', False))
    session_env = session_environment(
        env, state, result['tcg_diagnostics_enabled'],
        exec_page_cache=exec_page_cache_requested,
        hybrid_shared_jit=hybrid_shared_jit_requested,
        syscall_profile=bool(getattr(args, 'syscall_profile', False)),
        boot_milestones=bool(getattr(args, 'boot_milestones', False)))
    if getattr(args, 'browser_observe', False):
        session_env.update(
            IDROID_SESSION_BOOT60_OBSERVE_DIR=str(artifact),
            IDROID_SESSION_BOOT60_REFERENCE_A=str(args.reference_a),
            IDROID_SESSION_BOOT60_REFERENCE_B=str(args.reference_b),
            IDROID_SESSION_BOOT60_RUN_ID=args.output.name,
            IDROID_SESSION_BOOT60_PHASE=name)
    try:
        collector = start_collector(args, state, artifact, name, result['start_ns'])
        result['collector_ready_ns'] = time.monotonic_ns()
        result['session_start_command_ns'] = time.monotonic_ns()
        result['host_start_ns'] = result['session_start_command_ns']
        result['host_services_enabled'] = bool(getattr(args, 'full_host_services', False))
        rc = execute_session('start', session_env, args, state, artifact / 'start.log')
        result['start_exit'] = rc
        if rc:
            raise RuntimeError(f'{name} session start failed')
        deadline = started + args.boot_seconds
        soak_end = None
        soak_after_b = getattr(args, 'soak_after_b', False)
        while time.monotonic() < (soak_end if soak_end else deadline):
            if collector.poll() is not None:
                raise RuntimeError('passive collector exited before session stop')
            now = time.monotonic()
            status = panel_status(args.web_port)
            observed_ns = time.monotonic_ns()
            record_frame_observation(result, status, observed_ns)
            result['polls'] += 1
            if (getattr(args, 'browser_observe', False) and result['browser_observation'] is None):
                browser_record = read_browser_observation(
                    artifact, args.output.name, name, result['start_ns'], observed_ns)
                if browser_record is not None:
                    result['browser_observation'] = browser_record
                    result['browser_home_response_ns'] = browser_record['home_b_host_received_monotonic_ns']
                    if soak_after_b:
                        result['soak_started_ns'] = time.monotonic_ns()
                        soak_end = time.monotonic() + args.soak_seconds
                        result['soak_ends_at_ns'] = result['soak_started_ns'] + int(args.soak_seconds * 1e9)
            verified_epoch = result['home_verification']
            if verified_epoch is not None and (
                    status is None or status.get('connected') is not True or
                    (status.get('stream_id'), status.get('connection_generation')) !=
                    (verified_epoch['stream_id'], verified_epoch['connection_generation'])):
                raise RuntimeError(f'{name} verified Home stream disconnected or changed during soak')
            browser_epoch = result['browser_observation']
            if browser_epoch is not None and (
                    status is None or status.get('connected') is not True or
                    (status.get('stream_id'), status.get('connection_generation')) !=
                    (browser_epoch['stream_id'], browser_epoch['connection_generation'])):
                raise RuntimeError(f'{name} browser-observed Home stream disconnected or changed during soak')
            if status is None:
                result['poll_errors'] += 1
            else:
                if status['encoder'] != 'cpp':
                    raise RuntimeError(f'{name} panel did not load the C++ encoder')
                if status['connected'] is True and result['first_connected_s'] is None:
                    result['first_connected_s'] = now - started
                frames = status['frames']
                if status['connected'] is True and isinstance(frames, int) and not isinstance(frames, bool) and frames > 0:
                    result['max_frames'] = max(result['max_frames'], frames)
                    if result['first_frame_s'] is None:
                        result['first_frame_s'] = now - started
                        if not args.require_home_marker and not soak_after_b:
                            soak_end = now + args.soak_seconds
                if (args.require_home_marker and soak_end is None and result['first_frame_s'] is not None
                        and time.monotonic() <= deadline and status['connected'] is True and isinstance(frames, int) and not isinstance(frames, bool)):
                    verified = read_home_marker(artifact, args.output.name, name, result['start_ns'],
                                                time.monotonic_ns(), frames, status['stream_id'],
                                                status['connection_generation'])
                    if verified is not None:
                        result['home_verification'] = verified
                        result['home_marker_observed_ns'] = time.monotonic_ns()
                        soak_end = time.monotonic() + args.soak_seconds
                if (getattr(args, 'observe_home', False) and result.get('home_observation_outcome') is None
                        and result['first_frame_s'] is not None and time.monotonic() <= deadline
                        and status['connected'] is True):
                    obs, obs_verif, app_ns, resp_ns = run_home_observer(
                        args, artifact, name, result['start_ns'], deadline)
                    result['home_observation_outcome'] = obs.get('outcome')
                    if app_ns is not None:
                        result['home_appearance_ns'] = app_ns
                    if resp_ns is not None:
                        result['home_response_ns'] = resp_ns
                    if obs_verif is not None and result['home_verification'] is None:
                        result['home_verification'] = obs_verif
                    if soak_after_b:
                        if not valid_home_b_confirmation(obs):
                            raise RuntimeError(f'{name} Home B was not confirmed before soak')
                        result['soak_started_ns'] = time.monotonic_ns()
                        soak_end = time.monotonic() + args.soak_seconds
                        result['soak_ends_at_ns'] = result['soak_started_ns'] + int(args.soak_seconds * 1e9)
            if pump.overflow:
                raise RuntimeError(f'{name} session log limit exceeded')
            snapshot = session.load()
            required_roles = ['ikernel', 'gpu-host', 'web-panel']
            if getattr(args, 'full_host_services', False):
                required_roles.extend(('host-network', 'host-audio'))
            for role in required_roles:
                if not session.alive(snapshot.get(role)):
                    raise RuntimeError(f'{name} {role} exited before observation completed')
            if args.mode == 'async':
                writer = snapshot.get('shared_tb_async_writer')
                if not isinstance(writer, dict) or not writer.get('ready') or not session.alive(writer):
                    raise RuntimeError(f'{name} async writer unavailable or exited')
            if any(p.stat().st_size > args.log_mib * 1024**2 for p in state.glob('*.log') if p.is_file()):
                raise RuntimeError(f'{name} session log limit exceeded')
            if result['tcg_diagnostics_enabled'] and tcg_diagnostics_size(state) > args.log_mib * 1024**2:
                raise RuntimeError(f'{name} TCG diagnostics log limit exceeded')
            time.sleep(min(1, max(0, (soak_end if soak_end else deadline) - time.monotonic())))
        if soak_after_b and soak_end is not None:
            result['soak_ended_ns'] = time.monotonic_ns()
        if result['first_frame_s'] is None:
            raise RuntimeError(f'{name} produced no observed frame before deadline')
        if args.require_home_marker and result['home_verification'] is None:
            raise RuntimeError(f'{name} Home verification marker missing or invalid before deadline')
        if soak_after_b and soak_end is None:
            reason = ('browser did not report stable Home B after a trusted Next click'
                      if getattr(args, 'browser_observe', False) else 'Home B was not confirmed')
            raise RuntimeError(f'{name} {reason} before deadline')
        result['soak_completed'] = True
    except Exception as exc:
        result['error'] = str(exc)
        raise
    finally:
        try:
            latest = session.load()
            if latest:
                snapshot = latest
            result['host_service_evidence'] = host_service_evidence(
                session, snapshot, getattr(args, 'full_host_services', False))
            if getattr(args, 'full_host_services', False):
                failed = [name for name, evidence in result['host_service_evidence'].items()
                          if not evidence['alive_before_stop']]
                if failed:
                    result['cleanup_error'] = 'full host services not alive before stop: ' + ', '.join(failed)
            (artifact / 'session-before-stop.json').write_text(json.dumps(snapshot, indent=2) + '\n')
            activation_evidence = read_activation_evidence(state)
            result['effective_config'] = {
                'exec_page_cache': activation_evidence['exec_page_cache_confirmed'],
                'hybrid_shared_jit': activation_evidence['hybrid_shared_jit_confirmed'],
                'activation_evidence': activation_evidence,
            }
            if exec_page_cache_requested and not activation_evidence['exec_page_cache_confirmed']:
                result['activation_unverified'] = True
                result['cleanup_error'] = (
                    'exec_page_cache requested but qemu-activation.log did not confirm exec_page_cache=1'
                )
            if hybrid_shared_jit_requested and not activation_evidence['hybrid_shared_jit_confirmed']:
                result['activation_unverified'] = True
                result['cleanup_error'] = (
                    'hybrid_shared_jit requested but qemu-activation.log did not confirm hybrid_shared_jit=1'
                )
            result['host_stop_ns'] = time.monotonic_ns()
            result['stop_exit'] = execute_session('stop', session_env, args, state, artifact / 'stop.log')
            result['host_stop_complete_ns'] = time.monotonic_ns()
            if result['stop_exit']:
                result['cleanup_error'] = 'session stop returned nonzero; namespace teardown required'
            for role in ('ikernel', 'gpu-host', 'web-panel', 'host-network', 'host-audio', 'shared_tb_async_writer'):
                if session.alive(snapshot.get(role)):
                    result['cleanup_error'] = f'{role} survived stop; namespace teardown required'
            if (result['tcg_diagnostics_enabled'] and
                    tcg_diagnostics_size(state) > args.log_mib * 1024**2):
                raise RuntimeError('TCG diagnostics log limit exceeded')
        except Exception as exc:
            result['cleanup_error'] = str(exc)
        if collector is not None:
            safety.terminate(collector, timeout=15)
            result['collector_exit'] = collector.returncode
            if collector.returncode != 0:
                result['cleanup_error'] = f'passive collector exited {collector.returncode}'
        pump.close()
        if pump.overflow:
            result['cleanup_error'] = 'session log limit exceeded'
        result['end_ns'] = time.monotonic_ns()
        bounded_artifacts(state, artifact / 'session', args.log_mib * 1024**2)
        (artifact / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
    if result.get('cleanup_error'):
        raise RuntimeError(result['cleanup_error'])
    return result


def inner(args):
    args.root_setup_start_ns = time.monotonic_ns()
    safety.check_proc_identity()
    if os.getpid() != 1:
        raise RuntimeError('runner must be PID 1 in a private PID namespace')
    image, image_info = disk_source(args.source, args.overlay_mib)
    # Logical sparse disk length can exceed its few MiB of allocated storage.
    # Actual upper/disk storage and all artifact logs have independent caps.
    logical_limit = max(8 * 1024**3, image_info.st_size)
    resource.setrlimit(resource.RLIMIT_FSIZE, (logical_limit, logical_limit))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    base = args.output
    for name in ('lower', 'overlay', 'merged'):
        (base / name).mkdir(mode=0o700)
    safety.checked(['mount', '--make-rprivate', '/'])
    safety.checked(['mount', '--bind', str(args.source), str(args.source)])
    safety.checked(['mount', '-o', 'remount,bind,ro', str(args.source)])
    safety.checked(['mount', '--bind', str(args.source), str(base / 'lower')])
    safety.check_readonly_mounts(Path('/proc/self/mountinfo').read_text(), (args.source, base / 'lower'))
    safety.checked(['mount', '-t', 'tmpfs', '-o', f'size={args.overlay_mib}m,mode=0700', 'tmpfs', str(base / 'overlay')])
    for name in ('upper', 'work'):
        (base / 'overlay' / name).mkdir(mode=0o700)
    opts = f'lowerdir={base}/lower,upperdir={base}/overlay/upper,workdir={base}/overlay/work,userxattr'
    safety.checked(['mount', '-t', 'overlay', 'overlay', '-o', opts, str(base / 'merged')])
    if getattr(args, 'refresh_registry', False):
        refresh_registry_overlay(args, base / 'merged')
    stage_disk(args, image, image_info)
    env = gpu_host_affinity_environment(
        filtered_session_environment(os.environ), getattr(args, 'gpu_host_any_core', False))
    home = base / 'overlay/home'
    home.mkdir(mode=0o700)
    tmp = base / 'overlay/tmp'
    tmp.mkdir(mode=0o700)
    wrapper = base / 'overlay/writer-wrapper'
    wrapper.write_text('#!/usr/bin/python3\nimport os, resource, sys\n'
                       'n = int(os.environ["IDROID_WRITER_LIMIT_BYTES"])\n'
                       'resource.setrlimit(resource.RLIMIT_FSIZE, (n, n))\n'
                       'os.execv(os.environ["IDROID_WRITER_REAL"], [os.environ["IDROID_WRITER_REAL"], *sys.argv[1:]])\n')
    wrapper.chmod(0o700)
    env.update(XDG_CACHE_HOME=str(home / '.cache'),
               MESA_SHADER_CACHE_DIR=str(home / '.cache'), __GL_SHADER_DISK_CACHE_PATH=str(home / '.cache'),
               XDG_CONFIG_HOME=str(home / '.config'), XDG_DATA_HOME=str(home / '.local/share'), TMPDIR=str(tmp),
               IDROID_WRITER_REAL=str(args.writer), IDROID_WRITER_LIMIT_BYTES=str(args.cache_mib * 1024**2))
    env.update(IDROID_SESSION_REPOSITORY=str(ROOT), IDROID_SESSION_TRANSLATOR=str(args.qemu),
               IDROID_QEMU_AARCH64=str(args.qemu), IDROID_SESSION_IKERNEL=str(args.ikernel),
               IDROID_SESSION_HELPER=str(args.helper), IDROID_SESSION_GPU_HOST=str(args.gpu_host),
               IDROID_SESSION_GPU_BUNDLE=str(args.gpu_bundle), IDROID_SESSION_TB_WRITER=str(wrapper),
               IDROID_PANEL_NATIVE_ENCODER=str(args.panel_encoder))
    if getattr(args, 'bg_tb_mib', None) is not None:
        env['IDROID_QEMU_BG_TB_MIB'] = str(args.bg_tb_mib)
    if getattr(args, 'async_fallback_mode', None) is not None:
        env['IDROID_QEMU_PRIVATE_FALLBACK_CHAIN'] = str(args.async_fallback_mode)
    if getattr(args, 'async_fd_ownership', False):
        env['IDROID_QEMU_FD_OWNERSHIP'] = '1'
    apply_ikernel_diag_args_env(env, getattr(args, 'ikernel_diag_args', None))
    results = []
    for name in ('cold', 'warm')[:args.boots]:
        phase_setup_start_ns = time.monotonic_ns()
        available_ports(args.panel_port, args.web_port)
        state = base / 'overlay' / ('state-' + name)
        state.mkdir(mode=0o700)
        env['IDROID_X86_STATE'] = str(state)
        results.append(observe_boot(args, env, state, name, phase_setup_start_ns))
    (base / 'result.json').write_text(json.dumps(aggregate_result(args, results), indent=2) + '\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('source', 'output', 'qemu', 'ikernel', 'helper', 'gpu-host', 'gpu-bundle', 'panel-encoder', 'writer'):
        parser.add_argument('--' + name, required=True, type=Path)
    parser.add_argument('--mode', choices=('private', 'async'), required=True)
    parser.add_argument('--panel-port', required=True, type=int)
    parser.add_argument('--web-port', required=True, type=int)
    parser.add_argument('--boots', type=int, choices=(1, 2), default=2)
    parser.add_argument('--require-home-marker', action='store_true',
                        help='wait for phase/home-verified.json before starting soak')
    parser.add_argument('--observe-home', action='store_true',
                        help='run observe_private_home alongside panel polling')
    parser.add_argument('--full-host-services', action='store_true',
                        help='enable host network and audio bridges for full-session runs')
    parser.add_argument('--browser-observe', action='store_true',
                        help='enable default-off browser canvas A/B diagnostics; CUA must click Next Home Page')
    parser.add_argument('--home-retry-fresh-frame', action='store_true',
                        help='retry Home swipes only after a newer A frame published after the last swipe')
    parser.add_argument('--soak-after-b', action='store_true',
                        help='start the soak only after Home B is confirmed by --observe-home')
    parser.add_argument('--boot-metrics', action='store_true',
                        help='enable source-timestamped boot milestones in collector')
    parser.add_argument('--boot90-profile', action='store_true',
                        help='enable bounded per-thread and cgroup profiling in collector')
    parser.add_argument('--boot90-profile-interval-s', type=float, default=1.0,
                        help='opt-in sampler period in seconds (1–10; only with --boot90-profile)')
    parser.add_argument('--tcg-diagnostics', action='store_true',
                        help='enable bounded per-process QEMU TCG diagnostics in phase logs')
    parser.add_argument('--refresh-registry', action='store_true',
                        help='run fwprep registry refresh only against the disposable merged overlay root')
    parser.add_argument('--fwprep', type=Path,
                        help='fwprep executable required with --refresh-registry')
    parser.add_argument('--reference-a', type=Path,
                        help='reference image for Home page A (used with --observe-home)')
    parser.add_argument('--reference-b', type=Path,
                        help='reference image for Home page B (used with --observe-home)')
    parser.add_argument('--boot-seconds', type=int, default=180)
    parser.add_argument('--soak-seconds', type=int, default=30)
    parser.add_argument('--overlay-mib', type=int, default=2048)
    parser.add_argument('--log-mib', type=int, default=16)
    parser.add_argument('--cache-mib', type=int, default=1024)
    parser.add_argument('--surface-mib', type=int, default=128)
    parser.add_argument('--tb-mib', type=int, default=64)
    parser.add_argument('--bg-tb-mib', type=int, default=None,
                        help='opt-in IDROID_QEMU_BG_TB_MIB background translation cache cap')
    parser.add_argument('--async-fallback-mode', type=int, choices=(0, 1, 2), default=None,
                        help='opt-in IDROID_QEMU_PRIVATE_FALLBACK_CHAIN for async mode')
    parser.add_argument('--async-fd-ownership', action='store_true',
                        help='opt-in IDROID_QEMU_FD_OWNERSHIP=1 for async mode')
    parser.add_argument('--exec-page-cache', action='store_true',
                        help='opt-in IDROID_QEMU_EXEC_PAGE_CACHE=1 with activation log verification')
    parser.add_argument('--hybrid-shared-jit', action='store_true',
                        help='opt-in IDROID_QEMU_HYBRID_SHARED_JIT directory with activation log verification')
    parser.add_argument('--syscall-profile', action='store_true',
                        help='opt-in IDROID_IKERNEL_SYSCALL_PROFILE=1 for bounded ikernel syscall/IPC summary')
    parser.add_argument('--boot-milestones', action='store_true',
                        help='opt-in IDROID_BOOT_MILESTONES=1 for bounded monotonic startup milestone timestamps')
    parser.add_argument('--gpu-host-any-core', action='store_true',
                        help='disable linux_session default P-core-only affinity for gpu-host')
    parser.add_argument('--ikernel-diag-args', default=None,
                        help='opt-in bounded ikernel diagnostic args (--only/--log pairs only)')
    parser.add_argument('--inside-namespace', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--full-run-start-ns', type=int, help=argparse.SUPPRESS)
    args = parser.parse_args()
    try:
        IkernelDiagnosticArgsPolicy.parse_and_validate(args.ikernel_diag_args)
    except ValueError as exc:
        parser.error(str(exc))
    if args.refresh_registry != (args.fwprep is not None):
        parser.error('--refresh-registry and --fwprep must be supplied together')
    if args.home_retry_fresh_frame and not args.observe_home:
        parser.error('--home-retry-fresh-frame requires --observe-home')
    if args.browser_observe and (args.observe_home or args.require_home_marker):
        parser.error('--browser-observe excludes --observe-home and --require-home-marker')
    if args.browser_observe and not args.soak_after_b:
        parser.error('--browser-observe requires --soak-after-b to keep the run open through browser confirmation')
    if not (1 <= args.boot_seconds <= 600 and 1 <= args.soak_seconds <= 300 and
            64 <= args.overlay_mib <= 2048 and 1 <= args.log_mib <= 64 and 16 <= args.cache_mib <= 1024 and
            1 <= args.surface_mib <= 1024 and 1 <= args.tb_mib <= 1024 and
            1 <= args.boot90_profile_interval_s <= 10):
        parser.error('duration or size outside permitted bounds')
    if args.boot90_profile_interval_s != 1.0 and not args.boot90_profile:
        parser.error('--boot90-profile-interval-s requires --boot90-profile')
    for name in ('qemu', 'ikernel', 'helper', 'gpu_host', 'writer'):
        path = getattr(args, name).resolve(strict=True)
        if not path.is_file() or not os.access(path, os.X_OK):
            parser.error(f'{name} must be an executable file')
        setattr(args, name, path)
    if args.fwprep is not None:
        path = args.fwprep.resolve(strict=True)
        if not path.is_file() or not os.access(path, os.X_OK):
            parser.error('fwprep must be an executable file')
        args.fwprep = path
    args.panel_encoder = args.panel_encoder.resolve(strict=True)
    if not args.panel_encoder.is_file():
        parser.error('panel encoder must be a file')
    if args.observe_home or args.browser_observe:
        if not args.reference_a or not args.reference_b:
            parser.error('--observe-home and --browser-observe require --reference-a and --reference-b')
        args.reference_a = args.reference_a.resolve(strict=True)
        args.reference_b = args.reference_b.resolve(strict=True)
        if not args.reference_a.is_file() or not args.reference_b.is_file():
            parser.error('--reference-a and --reference-b must be files')
    if args.soak_after_b and (not (args.observe_home or args.browser_observe) or args.require_home_marker):
        parser.error('--soak-after-b requires --observe-home or --browser-observe and excludes --require-home-marker')
    try:
        args.gpu_bundle = validate_gpu_bundle(args.gpu_bundle)
    except ValueError as exc:
        parser.error(str(exc))
    if args.inside_namespace:
        inner(args)
        return
    limits = verify_cgroup()
    args.source, args.output = safety.validate_paths(args.source, args.output)
    validate_socket_paths(args.output)
    available_ports(args.panel_port, args.web_port)
    args.full_run_start_ns = time.monotonic_ns()
    args.output.mkdir(mode=0o700)
    (args.output / 'cache').mkdir(mode=0o700)
    (args.output / 'limits.json').write_text(json.dumps(limits, indent=2) + '\n')
    cmd = ['unshare', '--user', '--map-root-user', '--mount', '--pid', '--fork', '--kill-child', '--mount-proc',
           sys.executable, str(Path(__file__).resolve()), '--inside-namespace'] + sys.argv[1:] + [
               '--full-run-start-ns', str(args.full_run_start_ns)]
    process = subprocess.Popen(cmd, start_new_session=True)
    def interrupted(signum, _frame):
        raise InterruptedError(f'interrupted by signal {signum}')
    for sig in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, interrupted)
    try:
        rc = process.wait(timeout=args.boots * (args.boot_seconds + args.soak_seconds + 100) + 60)
    except BaseException:
        safety.terminate(process)
        raise
    if rc:
        raise SystemExit(rc)


if __name__ == '__main__':
    main()
