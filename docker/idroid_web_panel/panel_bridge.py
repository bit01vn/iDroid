# SPDX-License-Identifier: GPL-3.0-or-later
"""Panel-link TCP transport, latest frame state, and serialized input delivery."""
from collections import deque
import logging
import socket
import struct
import threading
import time
import uuid
from .frame_encoder import FrameEncoder

LOGGER = logging.getLogger(__name__)

INPUT_TIME = 0x4d544449  # IDTM, host monotonic nanoseconds.
FRAME, POWER, TOUCH, KEY = 0x42464449, 0x57504449, 0x43544449, 0x594B4449
MAX_FRAME_BYTES = 64 << 20  # Same bound as the reference tools/panel.py client.
ENCODE_ERROR_LOG_INTERVAL_NS = 5_000_000_000

KEY_CODES = {
    "power": (0x0C, 0x30),
    "volup": (0x0C, 0xE9),
    "voldown": (0x0C, 0xEA),
    "home": (0x0C, 0x40),
}


def recv_exact(sock: socket.socket, n: int) -> bytearray:
    buf = bytearray(n)
    view = memoryview(buf)
    offset = 0
    while offset < n:
        received = sock.recv_into(view[offset:], min(1 << 20, n - offset))
        if not received:
            raise EOFError("panel link closed")
        offset += received
    return buf


class PanelBridge:
    def __init__(self, host: str, port: int, encoder: FrameEncoder | None = None):
        self.host = host
        self.port = port
        self.lock = threading.Lock()
        self.cond = threading.Condition(self.lock)
        self.sock: socket.socket | None = None
        self.send_lock = threading.Lock()
        self.input_lock = threading.Lock()
        self.connected = False
        self.power = True
        self.width = 0
        self.height = 0
        self.frames = 0
        self.frame_revision = 0
        self.stream_id = uuid.uuid4().hex
        self.frame_published_ns = 0
        self.jpeg: bytes | None = None
        self.stopped = threading.Event()
        self.encoder = encoder if encoder is not None else FrameEncoder()
        self._last_frame_ns: int | None = None
        self._frame_metrics: deque[dict[str, float | int]] = deque(maxlen=256)
        self._encode_cond = threading.Condition()
        self._pending_frame: tuple[int, int, int, bytearray, float, int] | None = None
        self._connection_gen = 0
        self.dropped_frames = 0
        self.received_frames = 0
        self.encode_failures = 0
        self._last_encode_error_log_ns: int | None = None

    def start(self) -> None:
        threading.Thread(target=self._encode_loop, daemon=True).start()
        threading.Thread(target=self._loop, daemon=True).start()

    def stop(self) -> None:
        self.stopped.set()
        with self._encode_cond:
            self._pending_frame = None
            self._connection_gen += 1
            self._encode_cond.notify_all()
        with self.lock:
            s = self.sock
        if s is not None:
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                LOGGER.debug("Panel socket shutdown failed", exc_info=True)

    def _encode_loop(self) -> None:
        while not self.stopped.is_set():
            with self._encode_cond:
                while self._pending_frame is None and not self.stopped.is_set():
                    self._encode_cond.wait(timeout=0.5)
                if self.stopped.is_set():
                    return
                item = self._pending_frame
                self._pending_frame = None
            if item is None:
                continue
            conn_gen, width, height, rgba, recv_ms, received_ns = item
            encode_start_ns = time.monotonic_ns()
            try:
                jpg = self.encoder.encode(width, height, rgba)
            except Exception:
                with self._encode_cond:
                    if conn_gen == self._connection_gen:
                        self.encode_failures += 1
                        now_ns = time.monotonic_ns()
                        if (self._last_encode_error_log_ns is None or
                                now_ns - self._last_encode_error_log_ns >= ENCODE_ERROR_LOG_INTERVAL_NS):
                            self._last_encode_error_log_ns = now_ns
                            LOGGER.exception("Panel frame encoding failed (generation %d, failures %d)",
                                             conn_gen, self.encode_failures)
                continue
            done_ns = time.monotonic_ns()
            # Validate and publish under one generation guard. Reconnect must
            # either clear this publication afterwards or invalidate it first.
            with self._encode_cond:
                if conn_gen != self._connection_gen:
                    continue
                with self.cond:
                    if not self.connected:
                        continue
                    interval_ms = (
                        (done_ns - self._last_frame_ns) / 1_000_000.0
                        if self._last_frame_ns is not None
                        else None
                    )
                    self._last_frame_ns = done_ns
                    self.width = width
                    self.height = height
                    self.frames += 1
                    self.frame_revision += 1
                    self.jpeg = jpg
                    self.frame_published_ns = time.monotonic_ns()
                    entry: dict[str, float | int] = {
                        "monotonic_ns": done_ns,
                        "frame": self.frames,
                        "connection_generation": conn_gen,
                        "recv_ms": recv_ms,
                        "encode_ms": (done_ns - encode_start_ns) / 1_000_000.0,
                        "queue_ms": (encode_start_ns - received_ns) / 1_000_000.0,
                        "receive_to_encode_done_ms": (done_ns - received_ns) / 1_000_000.0,
                    }
                    if interval_ms is not None:
                        entry["frame_interval_ms"] = interval_ms
                    self._frame_metrics.append(entry)
                    self.cond.notify_all()

    def _loop(self) -> None:
        while not self.stopped.is_set():
            s = None
            try:
                s = socket.create_connection((self.host, self.port), timeout=5.0)
                # As in tools/panel.py, send each contact edge immediately; do
                # not let Nagle's algorithm batch small interactive samples.
                s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                s.settimeout(None)
                with self._encode_cond:
                    self._connection_gen += 1
                    conn_gen = self._connection_gen
                    self._pending_frame = None
                    self.dropped_frames = 0
                    self.received_frames = 0
                    self.encode_failures = 0
                    self._last_encode_error_log_ns = None
                with self.lock:
                    self.sock = s
                    self.connected = True
                while True:
                    magic, a, b, c = struct.unpack("<4I", recv_exact(s, 16))
                    if magic == FRAME:
                        if a == 0 or b == 0 or a * b * 4 > MAX_FRAME_BYTES:
                            raise ValueError(f"invalid panel frame dimensions: {a}x{b}")
                        recv_start_ns = time.monotonic_ns()
                        rgba = recv_exact(s, a * b * 4)
                        received_ns = time.monotonic_ns()
                        recv_ms = (received_ns - recv_start_ns) / 1_000_000.0
                        with self._encode_cond:
                            if conn_gen != self._connection_gen:
                                continue
                            self.received_frames += 1
                            if self._pending_frame is not None:
                                self.dropped_frames += 1
                            self._pending_frame = (conn_gen, a, b, rgba, recv_ms, received_ns)
                            self._encode_cond.notify()
                    elif magic == POWER:
                        with self.lock:
                            self.power = bool(a)
                    else:
                        # L10: unknown link records are fixed 16-byte headers. A
                        # payload is only sent after an explicit client opt-in.
                        tag = struct.pack("<I", magic)
                        if tag[:1] != b"I" or not all(
                            65 <= value <= 90 or 48 <= value <= 57 for value in tag[1:]
                        ):
                            raise ValueError("invalid panel record magic")
            except Exception:
                with self._encode_cond:
                    self._connection_gen += 1
                    self._pending_frame = None
                    self.received_frames = 0
                    self.encode_failures = 0
                    self.dropped_frames = 0
                with self.cond:
                    self.connected = False
                    self.sock = None
                    self.width = self.height = self.frames = 0
                    self.jpeg = None
                    self._last_frame_ns = None
                    self.cond.notify_all()
                if s is not None:
                    try:
                        s.close()
                    except OSError:
                        LOGGER.debug("Panel socket close failed", exc_info=True)
                self.stopped.wait(1.0)

    def metrics_snapshot(self) -> dict:
        with self._encode_cond:
            with self.lock:
                return {
                    "connected": self.connected,
                    "stream_id": self.stream_id,
                    "connection_generation": self._connection_gen,
                    "frames": self.frames,
                    "dropped_frames": self.dropped_frames,
                    "received_frames": self.received_frames,
                    "encode_failures": self.encode_failures,
                    "encoder": self.encoder.backend,
                    "recent_frames": list(self._frame_metrics),
                }

    def send_raw(self, data: bytes) -> bool:
        with self.lock:
            s = self.sock
        if s is None:
            return False
        try:
            with self.send_lock:
                s.sendall(data)
            return True
        except Exception:
            return False

    def _send_touch(self, phase: int, x: float, y: float, finger: int = 0) -> bool:
        # One write keeps the timestamp paired with its touch across senders.
        record = struct.pack("<IQQ", INPUT_TIME, time.monotonic_ns(), 0)
        record += struct.pack("<IIIff", TOUCH, finger, phase, float(x), float(y))
        return self.send_raw(record)

    def touch(self, phase: int, x: float, y: float, finger: int = 0) -> bool:
        with self.input_lock:
            return self._send_touch(phase, x, y, finger)

    def key(self, name: str) -> bool:
        if name not in KEY_CODES:
            return False
        page, usage = KEY_CODES[name]
        with self.input_lock:
            ok = self.send_raw(struct.pack("<IIIII", KEY, page, usage, 1, 0))
            if not ok:
                return False
            time.sleep(0.06)
            return self.send_raw(struct.pack("<IIIII", KEY, page, usage, 0, 0))

    def swipe(self, x0: float, y0: float, x1: float, y1: float, duration: float = 0.25) -> bool:
        duration = max(0.02, min(float(duration), 5.0))
        steps = max(2, int(duration * 60))
        with self.input_lock:
            if not self._send_touch(0, x0, y0):
                return False
            for i in range(1, steps + 1):
                t = i / steps
                time.sleep(duration / steps)
                if not self._send_touch(1, x0 + (x1 - x0) * t, y0 + (y1 - y0) * t):
                    return False
            return self._send_touch(2, x1, y1)
