# SPDX-License-Identifier: GPL-3.0-or-later
import errno
import os
from pathlib import Path
import socket
import stat
import struct
import tempfile
import threading
import time
import unittest

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "docker"))

from idroid_web_panel.camera_bridge import CameraBridge
from idroid_web_panel.hid_bridge import (
    DEVICE_RECORD_SIZE,
    IDCR_MAGIC,
    IDKB_MAGIC,
    IDKK_MAGIC,
    IDMD_MAGIC,
    IDPT_MAGIC,
    KEY_PACKET_SIZE,
    POINTER_PACKET_SIZE,
    WHEEL_PACKET_SIZE,
    HidBridge,
)
from idroid_web_panel.mic_bridge import MicBridge
from idroid_web_panel.peripheral_device import DeviceState, DeviceType
from idroid_web_panel.peripheral_manager import PeripheralManager


class FakeRawSender:
    def __init__(self, connected: bool = True):
        self.connected = connected
        self.packets: list[bytes] = []

    def send_raw(self, data: bytes) -> bool:
        if not self.connected:
            return False
        self.packets.append(data)
        return True


class TestHidBridge(unittest.TestCase):
    def test_keyboard_attach_key_release_and_detach(self):
        sender = FakeRawSender()
        hid = HidBridge(sender)

        self.assertTrue(hid.attach_keyboard())
        self.assertEqual(len(sender.packets[-1]), DEVICE_RECORD_SIZE)
        magic, slot = struct.unpack_from("<II", sender.packets[-1], 0)
        self.assertEqual(magic, IDKB_MAGIC)
        self.assertEqual(slot, 0)

        self.assertTrue(hid.send_key(0x07, 0x04, True))
        self.assertEqual(len(sender.packets[-1]), KEY_PACKET_SIZE)
        self.assertEqual(
            struct.unpack("<IIIII", sender.packets[-1]),
            (IDKK_MAGIC, 0, 0x07, 0x04, 1),
        )
        self.assertEqual(hid.held_keys, {(0x07, 0x04)})

        hid.release_all_keys()
        self.assertEqual(hid.held_keys, set())
        self.assertEqual(
            struct.unpack("<IIIII", sender.packets[-1]),
            (IDKK_MAGIC, 0, 0x07, 0x04, 0),
        )

        self.assertTrue(hid.detach_keyboard())
        self.assertEqual(len(sender.packets[-1]), DEVICE_RECORD_SIZE)
        self.assertEqual(
            struct.unpack_from("<IIIII", sender.packets[-1], 0),
            (IDKB_MAGIC, 0, 0, 0, 0),
        )

    def test_mouse_attach_pointer_wheel_release_and_detach(self):
        sender = FakeRawSender()
        hid = HidBridge(sender)

        self.assertTrue(hid.attach_mouse())
        self.assertEqual(len(sender.packets[-1]), DEVICE_RECORD_SIZE)
        magic, slot = struct.unpack_from("<II", sender.packets[-1], 0)
        self.assertEqual(magic, IDMD_MAGIC)
        self.assertEqual(slot, 0)

        self.assertTrue(hid.send_pointer(1, 0.25, 0.75))
        self.assertEqual(len(sender.packets[-1]), POINTER_PACKET_SIZE)
        magic, buttons, flags, x, y = struct.unpack("<IIIff", sender.packets[-1])
        self.assertEqual((magic, buttons, flags), (IDPT_MAGIC, 1, 1))
        self.assertAlmostEqual(x, 0.25)
        self.assertAlmostEqual(y, 0.75)
        self.assertEqual(hid.held_buttons, 1)

        self.assertTrue(hid.send_wheel(1.5, -2.0))
        self.assertEqual(len(sender.packets[-1]), WHEEL_PACKET_SIZE)
        magic, dy, dx = struct.unpack("<Iff8x", sender.packets[-1])
        self.assertEqual(magic, IDCR_MAGIC)
        self.assertAlmostEqual(dy, -2.0)
        self.assertAlmostEqual(dx, 1.5)

        hid.release_mouse_buttons()
        self.assertEqual(hid.held_buttons, 0)
        magic, buttons, flags, x, y = struct.unpack("<IIIff", sender.packets[-1])
        self.assertEqual((magic, buttons, flags), (IDPT_MAGIC, 0, 1))

        self.assertTrue(hid.detach_mouse())
        self.assertEqual(len(sender.packets[-1]), DEVICE_RECORD_SIZE)
        self.assertEqual(
            struct.unpack_from("<IIIII", sender.packets[-1], 0),
            (IDMD_MAGIC, 0, 0, 0, 0),
        )


class TestMicBridge(unittest.TestCase):
    def test_fifo_lifecycle_and_nonblocking_pcm(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            mic = MicBridge(home)
            mic.connect()

            pcm_fifo = home / "mic-pcm.fifo"
            demand_fifo = home / "mic-demand.fifo"
            self.assertTrue(stat.S_ISFIFO(pcm_fifo.stat().st_mode))
            self.assertEqual(stat.S_IMODE(pcm_fifo.stat().st_mode), 0o600)
            self.assertTrue(stat.S_ISFIFO(demand_fifo.stat().st_mode))
            self.assertEqual(stat.S_IMODE(demand_fifo.stat().st_mode), 0o600)

            # Without a reader, write_pcm returns False cleanly (ENXIO).
            self.assertFalse(mic.write_pcm(b"\x01\x02\x03\x04"))

            # Open reader on pcm_fifo and writer on demand_fifo.
            rd = os.open(pcm_fifo, os.O_RDONLY | os.O_NONBLOCK)
            try:
                dw = os.open(demand_fifo, os.O_RDWR | os.O_NONBLOCK)
                try:
                    os.write(dw, b"\x01")
                    self.assertTrue(mic.write_pcm(b"\x11\x22\x33\x44"))
                    self.assertEqual(os.read(rd, 16), b"\x11\x22\x33\x44")
                    # Demand FIFO should have been drained.
                    with self.assertRaises(OSError) as ctx:
                        os.read(dw, 16)
                    self.assertIn(ctx.exception.errno, (errno.EAGAIN, errno.EWOULDBLOCK))
                finally:
                    os.close(dw)
            finally:
                os.close(rd)

            mic.disconnect()
            self.assertFalse(pcm_fifo.exists())
            self.assertFalse(demand_fifo.exists())


class TestCameraBridge(unittest.TestCase):
    def test_socket_handshake_and_frame_delivery(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            cam = CameraBridge(home)
            cam.connect()

            sock_path = home / "camera.sock"
            self.assertTrue(sock_path.exists())

            client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            client.settimeout(2.0)
            client.connect(str(sock_path))
            try:
                client.sendall(b"\x05")
                sizes = client.recv(16)
                self.assertEqual(struct.unpack("<IIII", sizes), (1280, 720, 1280, 720))

                nv12 = b"\x80" * 64
                deadline = time.monotonic() + 1.0
                while not cam.write_frame(640, 480, nv12):
                    if time.monotonic() > deadline:
                        self.fail("camera frame was not delivered")
                    time.sleep(0.01)

                header = client.recv(9)
                tag, ts = struct.unpack("<Bq", header)
                self.assertEqual(tag, 0)
                self.assertGreater(ts, 0)
                body = client.recv(64)
                self.assertEqual(body, nv12)
            finally:
                client.close()

            cam.disconnect()
            self.assertFalse(sock_path.exists())


class TestPeripheralManager(unittest.TestCase):
    def test_independent_state_machines_and_disconnect_all(self):
        with tempfile.TemporaryDirectory() as tmp:
            sender = FakeRawSender(connected=True)
            mgr = PeripheralManager.from_panel_bridge(sender, Path(tmp))

            st_kb = mgr.connect(DeviceType.KEYBOARD)
            self.assertEqual(st_kb.state, DeviceState.CONNECTED)
            self.assertEqual(mgr.get_status(DeviceType.MOUSE).state, DeviceState.DISCONNECTED)

            self.assertTrue(mgr.send_key(0x07, 0x04, True))
            self.assertFalse(mgr.send_pointer(1, 0.5, 0.5))

            st_mic = mgr.connect(DeviceType.MIC)
            self.assertEqual(st_mic.state, DeviceState.CONNECTED)

            mgr.disconnect_all()
            for dev in DeviceType:
                self.assertEqual(mgr.get_status(dev).state, DeviceState.DISCONNECTED)

    def test_error_state_when_panel_disconnected(self):
        sender = FakeRawSender(connected=False)
        mgr = PeripheralManager.from_panel_bridge(sender, None)
        st = mgr.connect(DeviceType.KEYBOARD)
        self.assertEqual(st.state, DeviceState.ERROR)
        self.assertIsNotNone(st.error)


if __name__ == "__main__":
    unittest.main()
