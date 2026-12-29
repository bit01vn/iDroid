# SPDX-License-Identifier: GPL-3.0-or-later
"""Real-socket WebSocket tests for ordered web panel touch input."""
import base64
import importlib.util
import json
from pathlib import Path
import socket
import struct
import sys
import threading
import unittest

ROOT = Path(__file__).resolve().parents[4]
spec = importlib.util.spec_from_file_location("input_web_panel", ROOT / "docker/web-panel.py")
panel = importlib.util.module_from_spec(spec)
spec.loader.exec_module(panel)


class FakeBridge:
    def __init__(self):
        self.events = []
        self.lock = threading.Lock()

    def touch(self, phase, x, y):
        with self.lock:
            self.events.append((phase, x, y))
        return True


class WebSocketClient:
    """Tiny reusable localhost client for exercising /input without a browser."""
    def __init__(self, port, origin=None):
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=2)
        self.sock.settimeout(2)
        key = base64.b64encode(b"0123456789abcdef").decode("ascii")
        origin = origin or f"http://127.0.0.1:{port}"
        request = (
            f"GET /input HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
            f"Origin: {origin}\r\nConnection: Upgrade\r\nUpgrade: websocket\r\n"
            f"Sec-WebSocket-Version: 13\r\nSec-WebSocket-Key: {key}\r\n\r\n"
        ).encode("ascii")
        self.sock.sendall(request)
        response = self._read_headers()
        self.status = response.split(b" ", 2)[1]

    def _read_headers(self):
        data = bytearray()
        while not data.endswith(b"\r\n\r\n"):
            chunk = self.sock.recv(1)
            if not chunk:
                break
            data.extend(chunk)
        return bytes(data)

    def send_frame(self, opcode, payload, masked=True):
        payload = payload.encode() if isinstance(payload, str) else payload
        mask = b"abcd" if masked else b""
        length = len(payload)
        if length < 126:
            header = bytes((0x80 | opcode, (0x80 if masked else 0) | length))
        elif length < 65536:
            header = bytes((0x80 | opcode, (0x80 if masked else 0) | 126)) + struct.pack("!H", length)
        else:
            header = bytes((0x80 | opcode, (0x80 if masked else 0) | 127)) + struct.pack("!Q", length)
        if masked:
            payload = bytes(v ^ mask[i & 3] for i, v in enumerate(payload))
        self.sock.sendall(header + mask + payload)

    def recv_frame(self):
        header = self._recv_exact(2)
        opcode, length = header[0] & 0xf, header[1] & 0x7f
        if length == 126:
            length = struct.unpack("!H", self._recv_exact(2))[0]
        elif length == 127:
            length = struct.unpack("!Q", self._recv_exact(8))[0]
        return opcode, self._recv_exact(length)

    def _recv_exact(self, size):
        data = bytearray()
        while len(data) < size:
            part = self.sock.recv(size - len(data))
            if not part:
                raise EOFError("WebSocket closed")
            data.extend(part)
        return bytes(data)

    def close(self):
        self.sock.close()


class WebPanelInputTest(unittest.TestCase):
    def setUp(self):
        from http.server import ThreadingHTTPServer
        self.bridge = FakeBridge()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), panel.make_handler(self.bridge))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.stop)

    def stop(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(2)

    def connect(self, origin=None):
        return WebSocketClient(self.server.server_port, origin)

    def test_ordered_touches_and_release_ack(self):
        client = self.connect()
        self.addCleanup(client.close)
        self.assertEqual(client.status, b"101")
        for phase, x in ((0, 0.1), (1, 0.4), (1, 0.8), (2, 0.9)):
            client.send_frame(1, json.dumps({"phase": phase, "x": x, "y": 0.5}))
            if phase == 2:
                opcode, payload = client.recv_frame()
                self.assertEqual(opcode, 1)
                self.assertEqual(json.loads(payload), {"phase": 2, "ok": True})
        self.assertEqual(self.bridge.events, [(0, 0.1, 0.5), (1, 0.4, 0.5),
                                               (1, 0.8, 0.5), (2, 0.9, 0.5)])

    def test_disconnect_cancels_active_touch(self):
        client = self.connect()
        self.addCleanup(client.close)
        client.send_frame(1, b'{"phase":0,"x":0.2,"y":0.3}')
        client.close()
        for _ in range(100):
            if len(self.bridge.events) == 2:
                break
            threading.Event().wait(0.01)
        self.assertEqual([event[0] for event in self.bridge.events], [0, 3])
        self.assertEqual(self.bridge.events[-1][1:], (0.2, 0.3))

    def test_invalid_origin_is_rejected(self):
        client = self.connect("http://attacker.invalid")
        self.addCleanup(client.close)
        self.assertEqual(client.status, b"403")

    def test_unmasked_frame_is_rejected_and_cancels_contact(self):
        client = self.connect()
        self.addCleanup(client.close)
        client.send_frame(1, b'{"phase":0,"x":0.5,"y":0.5}')
        client.send_frame(1, b'{"phase":1,"x":0.6,"y":0.5}', masked=False)
        client.close()
        for _ in range(100):
            if len(self.bridge.events) == 2:
                break
            threading.Event().wait(0.01)
        self.assertEqual([event[0] for event in self.bridge.events], [0, 3])

    def test_invalid_contact_order_is_rejected(self):
        client = self.connect()
        self.addCleanup(client.close)
        client.send_frame(1, b'{"phase":1,"x":0.5,"y":0.5}')
        opcode, payload = client.recv_frame()
        self.assertEqual((opcode, struct.unpack("!H", payload)[0]), (8, 1002))
        self.assertEqual(self.bridge.events, [])

    def test_bad_utf8_and_extra_fields_are_rejected(self):
        for payload in (b"\xff", b'{"phase":0,"x":0.5,"y":0.5,"extra":1}'):
            with self.subTest(payload=payload):
                client = self.connect()
                client.send_frame(1, payload)
                opcode, close_payload = client.recv_frame()
                self.assertEqual((opcode, struct.unpack("!H", close_payload)[0]), (8, 1008))
                client.close()

    def test_oversized_text_frame_is_rejected(self):
        client = self.connect()
        self.addCleanup(client.close)
        # The server rejects from the advertised length without waiting for the body.
        oversized = panel.MAX_CONTROL_BODY + 1
        client.sock.sendall(bytes((0x81, 0xff)) + struct.pack("!Q", oversized) + b"abcd")
        opcode, close_payload = client.recv_frame()
        self.assertEqual((opcode, struct.unpack("!H", close_payload)[0]), (8, 1002))

    def test_ping_is_answered_and_close_is_echoed(self):
        client = self.connect()
        self.addCleanup(client.close)
        client.send_frame(9, b"probe")
        self.assertEqual(client.recv_frame(), (10, b"probe"))
        close_payload = struct.pack("!H", 1000) + b"done"
        client.send_frame(8, close_payload)
        self.assertEqual(client.recv_frame(), (8, close_payload))

    def test_reserved_close_status_is_rejected(self):
        client = self.connect()
        self.addCleanup(client.close)
        client.send_frame(8, struct.pack("!H", 2000))
        opcode, payload = client.recv_frame()
        self.assertEqual((opcode, struct.unpack("!H", payload)[0]), (8, 1002))


if __name__ == "__main__":
    unittest.main()
