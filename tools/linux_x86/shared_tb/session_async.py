# SPDX-License-Identifier: GPL-3.0-or-later
"""Owned runtime setup for the opt-in asynchronous shared-TB writer."""
from __future__ import annotations

import os
from pathlib import Path
import select
import signal
import socket
import stat
import struct
import subprocess
import tempfile
import time


PROBE_ARGUMENT = "-idroid-async-tb-probe"
PROBE_PROTOCOL = "idroid-async-tb-v1"
SOCKET_NAME = "writer.sock"


def require_pidfd_support() -> None:
    """Fail before writer startup if this host cannot stop it without PID reuse races."""
    pidfd_open = getattr(os, "pidfd_open", None)
    if pidfd_open is None or getattr(signal, "pidfd_send_signal", None) is None:
        raise RuntimeError("safe async TB writer lifecycle requires pidfd support")
    try:
        pidfd = pidfd_open(os.getpid(), 0)
    except OSError as error:
        raise RuntimeError(f"safe async TB writer lifecycle requires pidfd support: {error}") from error
    os.close(pidfd)


def probe_qemu(translator: Path, timeout: float = 3.0) -> None:
    """Require an exact protocol handshake from the binary this session will run."""
    if not translator.is_file() or not os.access(translator, os.X_OK):
        raise RuntimeError(f"async shared TB requires an executable QEMU: {translator}")
    try:
        result = subprocess.run(
            [str(translator), PROBE_ARGUMENT], capture_output=True, text=True,
            timeout=timeout, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise RuntimeError(f"async shared TB QEMU feature probe failed: {error}") from error
    if result.returncode != 0 or result.stdout.strip() != PROBE_PROTOCOL:
        detail = result.stderr.strip() or result.stdout.strip() or f"exit {result.returncode}"
        raise RuntimeError(f"QEMU lacks async shared TB protocol {PROBE_PROTOCOL}: {detail}")


def prepare_store_path(root_parent: Path, directory: Path | None = None) -> Path:
    """Create the isolated persistent cache directory without changing old caches."""
    directory = directory.resolve() if directory is not None else root_parent / "cache" / "tb_multi" / "async-v1"
    try:
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        info = directory.lstat()
    except OSError as error:
        raise RuntimeError(f"cannot prepare async TB cache directory {directory}: {error}") from error
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or
            info.st_mode & 0o077):
        raise RuntimeError(f"async TB cache directory must be owned and mode 0700: {directory}")
    return directory / "shared_core.tb"


def create_runtime_directory(state_directory: Path) -> dict:
    """Create one fresh socket directory and retain its filesystem identity."""
    path = Path(tempfile.mkdtemp(prefix="shared-tb-", dir=state_directory))
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700:
        path.rmdir()
        raise RuntimeError(f"async TB runtime directory is not private: {path}")
    socket_path = path / SOCKET_NAME
    if len(os.fsencode(socket_path)) >= 108:
        path.rmdir()
        raise RuntimeError(f"async TB socket path exceeds AF_UNIX limit: {socket_path}")
    return {"directory": str(path), "directory_dev": info.st_dev,
            "directory_ino": info.st_ino}


def _owned_socket(path: Path) -> os.stat_result | None:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if (not stat.S_ISSOCK(info.st_mode) or info.st_uid != os.geteuid() or
            stat.S_IMODE(info.st_mode) != 0o600):
        return None
    return info


def _socket_peer_is_process(path: Path, expected_pid: int) -> bool:
    client = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET | socket.SOCK_CLOEXEC)
    try:
        client.settimeout(0.1)
        client.connect(str(path))
        raw = client.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
        peer_pid, peer_uid, _peer_gid = struct.unpack("3i", raw)
        return peer_pid == expected_pid and peer_uid == os.geteuid()
    except OSError:
        return False
    finally:
        client.close()


def wait_for_writer_ready(process: subprocess.Popen, record: dict, log_path: Path,
                          identity, timeout: float = 2.0) -> tuple[bool, str]:
    """Wait for both the daemon's ready line and its private socket."""
    socket_path = Path(record["directory"]) / SOCKET_NAME
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process.poll() is not None or identity(record["pid"]) != record["start"]:
            return False, "writer exited before readiness"
        socket_info = _owned_socket(socket_path)
        if socket_info is not None:
            record["socket_dev"] = socket_info.st_dev
            record["socket_ino"] = socket_info.st_ino
            record["socket_ctime_ns"] = socket_info.st_ctime_ns
            try:
                ready = "ready\n" in log_path.read_text(errors="replace")
            except OSError:
                ready = False
            if ready and _socket_peer_is_process(socket_path, record["pid"]):
                return True, "ready"
        time.sleep(0.025)
    return False, "writer readiness timed out"


def _poll_pidfd(pidfd: int, timeout: float) -> bool:
    poller = select.poll()
    poller.register(pidfd, select.POLLIN | select.POLLHUP | select.POLLERR)
    return bool(poller.poll(max(0, int(timeout * 1000))))


def stop_writer(record: dict, identity, timeout: float = 1.5) -> str:
    """Stop only the recorded process generation through a pidfd, then reap its socket inode."""
    pid = record.get("pid")
    start = record.get("start")
    if isinstance(pid, int) and pid > 1 and start is not None and identity(pid) == start:
        pidfd_open = getattr(os, "pidfd_open", None)
        pidfd_send_signal = getattr(signal, "pidfd_send_signal", None)
        if pidfd_open is None or pidfd_send_signal is None:
            raise RuntimeError("safe async TB writer stop requires pidfd support")
        try:
            pidfd = pidfd_open(pid, 0)
        except ProcessLookupError:
            pidfd = None
        if pidfd is None:
            cleanup_owned_runtime(record)
            return "stopped"
        try:
            if identity(pid) == start:
                try:
                    pidfd_send_signal(pidfd, signal.SIGTERM)
                except ProcessLookupError:
                    pass
            if not _poll_pidfd(pidfd, timeout):
                if identity(pid) == start:
                    try:
                        pidfd_send_signal(pidfd, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                if not _poll_pidfd(pidfd, timeout) and identity(pid) == start:
                    raise RuntimeError("async TB writer did not exit after SIGKILL")
        finally:
            os.close(pidfd)
    cleanup_owned_runtime(record)
    return "stopped"


def cleanup_owned_runtime(record: dict) -> None:
    """Unlink only the recorded socket inode, then rmdir only the recorded directory."""
    directory = record.get("directory")
    if not isinstance(directory, str):
        return
    path = Path(directory)
    try:
        directory_info = path.lstat()
    except FileNotFoundError:
        return
    if (not stat.S_ISDIR(directory_info.st_mode) or directory_info.st_uid != os.geteuid() or
            directory_info.st_dev != record.get("directory_dev") or
            directory_info.st_ino != record.get("directory_ino")):
        return
    socket_path = path / SOCKET_NAME
    socket_info = _owned_socket(socket_path)
    if (socket_info is not None and socket_info.st_dev == record.get("socket_dev") and
            socket_info.st_ino == record.get("socket_ino") and
            socket_info.st_ctime_ns == record.get("socket_ctime_ns")):
        socket_path.unlink()
    try:
        path.rmdir()
    except OSError:
        pass
