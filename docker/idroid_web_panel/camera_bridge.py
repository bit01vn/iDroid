# SPDX-License-Identifier: GPL-3.0-or-later
"""Camera Unix domain socket bridge for iDroid guest camera (camera.sock)."""
import errno
import os
from pathlib import Path
import socket
import struct
import threading
import time

_FRAME_SIZE_STRUCT = struct.Struct("<IIII")
_FRAME_HEADER_STRUCT = struct.Struct("<Bq")
_DEFAULT_WIDTH = 1280
_DEFAULT_HEIGHT = 720


class CameraBridge:
    """Manages camera.sock Unix domain socket in peripheral_home."""

    def __init__(self, peripheral_home: Path):
        self._peripheral_home = Path(peripheral_home)
        self._sock_path = self._peripheral_home / "camera.sock"
        self._lock = threading.Lock()
        self._server_sock: socket.socket | None = None
        self._client_socks: list[socket.socket] = []
        self._accept_thread: threading.Thread | None = None
        self._running = False
        self._width = _DEFAULT_WIDTH
        self._height = _DEFAULT_HEIGHT

    def connect(self) -> None:
        with self._lock:
            if self._running:
                return
            self._peripheral_home.mkdir(parents=True, exist_ok=True)
            if self._sock_path.exists():
                self._sock_path.unlink()
            server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            server.bind(str(self._sock_path))
            os.chmod(self._sock_path, 0o600)
            server.listen(4)
            server.settimeout(0.2)
            self._server_sock = server
            self._running = True
            self._accept_thread = threading.Thread(
                target=self._accept_loop,
                name="idroid-camera-bridge",
                daemon=True,
            )
            self._accept_thread.start()

    def write_frame(self, width: int, height: int, nv12_bytes: bytes) -> bool:
        if not nv12_bytes:
            return False
        timestamp_ns = time.monotonic_ns()
        header = _FRAME_HEADER_STRUCT.pack(0, timestamp_ns)
        payload = header + nv12_bytes
        with self._lock:
            self._width = int(width)
            self._height = int(height)
            clients = list(self._client_socks)
        if not clients:
            return False
        sent_any = False
        dead: list[socket.socket] = []
        for client in clients:
            try:
                client.sendall(payload)
                sent_any = True
            except OSError:
                dead.append(client)
        if dead:
            with self._lock:
                for client in dead:
                    if client in self._client_socks:
                        self._client_socks.remove(client)
                    try:
                        client.close()
                    except OSError:
                        pass
        return sent_any

    def disconnect(self) -> None:
        with self._lock:
            self._running = False
            server = self._server_sock
            self._server_sock = None
            clients = list(self._client_socks)
            self._client_socks.clear()
            thread = self._accept_thread
            self._accept_thread = None
        if server is not None:
            try:
                server.close()
            except OSError:
                pass
        for client in clients:
            try:
                client.close()
            except OSError:
                pass
        if thread is not None and thread.is_alive():
            thread.join(timeout=1.0)
        try:
            self._sock_path.unlink(missing_ok=True)
        except OSError:
            pass

    def _accept_loop(self) -> None:
        while True:
            with self._lock:
                if not self._running or self._server_sock is None:
                    return
                server = self._server_sock
            try:
                client, _ = server.accept()
            except TimeoutError:
                continue
            except OSError:
                return
            self._handle_new_client(client)

    def _handle_new_client(self, client: socket.socket) -> None:
        try:
            client.settimeout(1.0)
            stream_id = client.recv(1)
            if not stream_id:
                client.close()
                return
            client.setblocking(False)
            try:
                # Optional 1-byte scene-meta command if already queued.
                client.recv(1)
            except OSError as exc:
                if exc.errno not in (errno.EAGAIN, errno.EWOULDBLOCK):
                    raise
            client.setblocking(True)
            with self._lock:
                w, h = self._width, self._height
            sizes = _FRAME_SIZE_STRUCT.pack(w, h, w, h)
            client.sendall(sizes)
            with self._lock:
                if not self._running:
                    client.close()
                    return
                self._client_socks.append(client)
        except OSError:
            try:
                client.close()
            except OSError:
                pass
