# SPDX-License-Identifier: GPL-3.0-or-later
import base64
import hashlib
from http.server import ThreadingHTTPServer
import importlib.util
import json
from pathlib import Path
import socket
import struct
import tempfile
import threading
import unittest
from urllib.request import Request, urlopen

import sys

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "docker"))

_SPEC = importlib.util.spec_from_file_location("web_panel_mod", REPO_ROOT / "docker/web-panel.py")
web_panel = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(web_panel)

from idroid_web_panel.hid_bridge import IDCR_MAGIC, IDKB_MAGIC, IDKK_MAGIC, IDMD_MAGIC, IDPT_MAGIC
from idroid_web_panel.peripheral_manager import PeripheralManager


class FakePanelBridge:
    def __init__(self):
        self.raw_packets: list[bytes] = []
        self.touches: list[tuple[int, float, float]] = []

    def send_raw(self, data: bytes) -> bool:
        self.raw_packets.append(data)
        return True

    def touch(self, phase: int, x: float, y: float) -> bool:
        self.touches.append((phase, x, y))
        return True


def _ws_connect(port: int) -> socket.socket:
    sock = socket.create_connection(("127.0.0.1", port), timeout=2.0)
    key = base64.b64encode(b"0123456789abcdef").decode("ascii")
    req = (
        f"GET /input HTTP/1.1\r\n"
        f"Host: 127.0.0.1:{port}\r\n"
        f"Origin: http://127.0.0.1:{port}\r\n"
        f"Upgrade: websocket\r\n"
        f"Connection: Upgrade\r\n"
        f"Sec-WebSocket-Key: {key}\r\n"
        f"Sec-WebSocket-Version: 13\r\n\r\n"
    ).encode("ascii")
    sock.sendall(req)
    buf = b""
    while b"\r\n\r\n" not in buf:
        buf += sock.recv(4096)
    accept = base64.b64encode(
        hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode("ascii")).digest()
    ).decode("ascii")
    assert f"Sec-WebSocket-Accept: {accept}".encode("ascii") in buf
    return sock


def _ws_send(sock: socket.socket, opcode: int, payload: bytes) -> None:
    mask = b"\x12\x34\x56\x78"
    length = len(payload)
    if length < 126:
        header = bytes((0x80 | opcode, 0x80 | length))
    elif length <= 65535:
        header = bytes((0x80 | opcode, 0x80 | 126)) + struct.pack("!H", length)
    else:
        header = bytes((0x80 | opcode, 0x80 | 127)) + struct.pack("!Q", length)
    masked = bytes(b ^ mask[i & 3] for i, b in enumerate(payload))
    sock.sendall(header + mask + masked)


def _ws_recv(sock: socket.socket) -> tuple[int, bytes]:
    a, b = sock.recv(2)
    opcode = a & 0x0F
    length = b & 0x7F
    if length == 126:
        length = struct.unpack("!H", sock.recv(2))[0]
    elif length == 127:
        length = struct.unpack("!Q", sock.recv(8))[0]
    data = b""
    while len(data) < length:
        data += sock.recv(length - len(data))
    return opcode, data


class TestPeripheralWebPanelIntegration(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.bridge = FakePanelBridge()
        self.peripherals = PeripheralManager.from_panel_bridge(self.bridge, Path(self.tmp.name))
        self.srv = ThreadingHTTPServer(
            ("127.0.0.1", 0),
            web_panel.make_handler(self.bridge, peripherals=self.peripherals),
        )
        self.port = self.srv.server_address[1]
        self.thread = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.peripherals.disconnect_all()
        self.tmp.cleanup()

    def test_http_api_peripherals(self):
        with urlopen(f"http://127.0.0.1:{self.port}/api/peripherals") as resp:
            data = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(data["keyboard"]["state"], "disconnected")
        self.assertEqual(data["mic"]["state"], "disconnected")

        req = Request(
            f"http://127.0.0.1:{self.port}/api/peripherals",
            data=json.dumps({"device": "keyboard", "action": "connect"}).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Origin": f"http://127.0.0.1:{self.port}",
            },
            method="POST",
        )
        with urlopen(req) as resp:
            res = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(res["state"], "connected")

    def test_websocket_peripherals_and_drop_cleanup(self):
        ws = _ws_connect(self.port)
        try:
            # Legacy touch still works.
            _ws_send(ws, 1, json.dumps({"phase": 0, "x": 0.5, "y": 0.5}).encode("utf-8"))
            _ws_send(ws, 1, json.dumps({"phase": 2, "x": 0.5, "y": 0.5}).encode("utf-8"))
            op, msg = _ws_recv(ws)
            self.assertEqual(op, 1)
            self.assertEqual(json.loads(msg)["ok"], True)

            # Connect keyboard & mouse over WS.
            _ws_send(ws, 1, json.dumps({"type": "peripheral_control", "device": "keyboard", "action": "connect"}).encode("utf-8"))
            _, msg = _ws_recv(ws)
            self.assertEqual(json.loads(msg)["state"], "connected")

            _ws_send(ws, 1, json.dumps({"type": "peripheral_control", "device": "mouse", "action": "connect"}).encode("utf-8"))
            _, msg = _ws_recv(ws)
            self.assertEqual(json.loads(msg)["state"], "connected")

            _ws_send(ws, 1, json.dumps({"type": "hid_key", "page": 7, "usage": 4, "down": True}).encode("utf-8"))
            _ws_send(ws, 1, json.dumps({"type": "hid_pointer", "buttons": 1, "x": 0.2, "y": 0.3}).encode("utf-8"))
            _ws_send(ws, 1, json.dumps({"type": "hid_wheel", "dx": 0.0, "dy": 1.0}).encode("utf-8"))

            # Binary mic & camera frames.
            _ws_send(ws, 1, json.dumps({"type": "peripheral_control", "device": "mic", "action": "connect"}).encode("utf-8"))
            _, msg = _ws_recv(ws)
            self.assertEqual(json.loads(msg)["state"], "connected")
            _ws_send(ws, 2, b"\x01\x00\x01\x02\x03")

            _ws_send(ws, 1, json.dumps({"type": "peripheral_control", "device": "camera", "action": "connect"}).encode("utf-8"))
            _, msg = _ws_recv(ws)
            self.assertEqual(json.loads(msg)["state"], "connected")
            _ws_send(ws, 2, b"\x02" + struct.pack("<II", 640, 480) + b"\x80" * 16)
        finally:
            ws.close()

        # Wait briefly for finally: cleanup on server thread.
        import time
        deadline = time.monotonic() + 1.0
        while self.peripherals.is_connected(
            next(iter(self.peripherals.get_all_statuses()))  # type: ignore[arg-type]
        ) if False else any(
            v["state"] == "connected"
            for v in self.peripherals.get_all_statuses().values()
        ):
            if time.monotonic() > deadline:
                self.fail("peripherals were not disconnected on WebSocket drop")
            time.sleep(0.01)

        magics = [struct.unpack_from("<I", p, 0)[0] for p in self.bridge.raw_packets]
        self.assertIn(IDKB_MAGIC, magics)
        self.assertIn(IDKK_MAGIC, magics)
        self.assertIn(IDMD_MAGIC, magics)
        self.assertIn(IDPT_MAGIC, magics)
        self.assertIn(IDCR_MAGIC, magics)


if __name__ == "__main__":
    unittest.main()
