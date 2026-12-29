# SPDX-License-Identifier: GPL-3.0-or-later
"""Microphone FIFO bridge for iDroid guest audio (mic-pcm.fifo & mic-demand.fifo)."""
import errno
import os
from pathlib import Path
import threading


class MicBridge:
    """Manages mic-pcm.fifo and mic-demand.fifo in peripheral_home."""

    def __init__(self, peripheral_home: Path):
        self._peripheral_home = Path(peripheral_home)
        self._pcm_path = self._peripheral_home / "mic-pcm.fifo"
        self._demand_path = self._peripheral_home / "mic-demand.fifo"
        self._lock = threading.Lock()
        self._pcm_fd: int | None = None
        self._demand_fd: int | None = None
        self._connected = False

    def connect(self) -> None:
        with self._lock:
            if self._connected:
                return
            self._peripheral_home.mkdir(parents=True, exist_ok=True)
            self._ensure_fifo(self._pcm_path)
            self._ensure_fifo(self._demand_path)
            self._connected = True

    def write_pcm(self, pcm_bytes: bytes) -> bool:
        if not pcm_bytes:
            return True
        with self._lock:
            if not self._connected:
                return False
            self._drain_demand_locked()
            fd = self._open_pcm_writer_locked()
            if fd is None:
                return False
            try:
                os.write(fd, pcm_bytes)
                return True
            except OSError as exc:
                if exc.errno in (errno.EAGAIN, errno.EWOULDBLOCK):
                    return False
                if exc.errno == errno.EPIPE:
                    self._close_pcm_fd_locked()
                    return False
                raise

    def disconnect(self) -> None:
        with self._lock:
            self._connected = False
            self._close_pcm_fd_locked()
            self._close_demand_fd_locked()
            for path in (self._pcm_path, self._demand_path):
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass

    def _ensure_fifo(self, path: Path) -> None:
        if path.exists():
            path.unlink()
        os.mkfifo(path, 0o600)
        os.chmod(path, 0o600)

    def _open_pcm_writer_locked(self) -> int | None:
        if self._pcm_fd is not None:
            return self._pcm_fd
        try:
            self._pcm_fd = os.open(
                self._pcm_path, os.O_WRONLY | os.O_NONBLOCK | os.O_CLOEXEC
            )
            return self._pcm_fd
        except OSError as exc:
            if exc.errno in (errno.ENXIO, errno.ENOENT):
                return None
            raise

    def _drain_demand_locked(self) -> None:
        if self._demand_fd is None:
            try:
                self._demand_fd = os.open(
                    self._demand_path, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC
                )
            except OSError:
                return
        while True:
            try:
                chunk = os.read(self._demand_fd, 4096)
                if not chunk:
                    break
            except OSError as exc:
                if exc.errno in (errno.EAGAIN, errno.EWOULDBLOCK):
                    break
                self._close_demand_fd_locked()
                break

    def _close_pcm_fd_locked(self) -> None:
        if self._pcm_fd is not None:
            try:
                os.close(self._pcm_fd)
            except OSError:
                pass
            self._pcm_fd = None

    def _close_demand_fd_locked(self) -> None:
        if self._demand_fd is not None:
            try:
                os.close(self._demand_fd)
            except OSError:
                pass
            self._demand_fd = None
