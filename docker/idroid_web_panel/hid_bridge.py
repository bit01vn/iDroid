# SPDX-License-Identifier: GPL-3.0-or-later
"""HID keyboard and mouse bridge encoding hostlink packets over PanelBridge."""
import struct
import threading
from typing import Protocol


class RawSender(Protocol):
    def send_raw(self, data: bytes) -> bool:
        ...


IDKB_MAGIC = 0x424B4449  # 'IDKB'
IDKK_MAGIC = 0x4B4B4449  # 'IDKK'
IDMD_MAGIC = 0x444D4449  # 'IDMD'
IDPT_MAGIC = 0x54504449  # 'IDPT'
IDCR_MAGIC = 0x52434449  # 'IDCR'

DEVICE_RECORD_SIZE = 188
KEY_PACKET_SIZE = 20
POINTER_PACKET_SIZE = 20
WHEEL_PACKET_SIZE = 20

_DEVICE_STRUCT = struct.Struct("<IIIII40s128s")
_KEY_STRUCT = struct.Struct("<IIIII")
_POINTER_STRUCT = struct.Struct("<IIIff")
_WHEEL_STRUCT = struct.Struct("<Iff8x")

assert _DEVICE_STRUCT.size == DEVICE_RECORD_SIZE
assert _KEY_STRUCT.size == KEY_PACKET_SIZE
assert _POINTER_STRUCT.size == POINTER_PACKET_SIZE
assert _WHEEL_STRUCT.size == WHEEL_PACKET_SIZE


class HidBridge:
    """Encodes and sends HID keyboard and mouse hostlink packets via PanelBridge."""

    def __init__(self, panel_bridge: RawSender):
        self._panel_bridge = panel_bridge
        self._lock = threading.Lock()
        self._held_keys: set[tuple[int, int]] = set()
        self._held_buttons: int = 0
        self._last_pointer_x: float = 0.5
        self._last_pointer_y: float = 0.5

    @property
    def held_keys(self) -> set[tuple[int, int]]:
        with self._lock:
            return set(self._held_keys)

    @property
    def held_buttons(self) -> int:
        with self._lock:
            return self._held_buttons

    def attach_keyboard(self) -> bool:
        packet = _DEVICE_STRUCT.pack(
            IDKB_MAGIC,
            0,  # slot 0
            0x046D,  # vendor_id
            0xC31C,  # product_id
            1,  # version
            b"iDroid Web Keyboard",
            b"web-keyboard-0",
        )
        return self._panel_bridge.send_raw(packet)

    def detach_keyboard(self) -> bool:
        self.release_all_keys()
        packet = _DEVICE_STRUCT.pack(IDKB_MAGIC, 0, 0, 0, 0, b"", b"")
        return self._panel_bridge.send_raw(packet)

    def send_key(self, page: int, usage: int, down: bool) -> bool:
        with self._lock:
            key = (int(page), int(usage))
            if down:
                self._held_keys.add(key)
            else:
                self._held_keys.discard(key)
        packet = _KEY_STRUCT.pack(IDKK_MAGIC, 0, int(page), int(usage), 1 if down else 0)
        return self._panel_bridge.send_raw(packet)

    def release_all_keys(self) -> None:
        with self._lock:
            keys = list(self._held_keys)
            self._held_keys.clear()
        for page, usage in keys:
            packet = _KEY_STRUCT.pack(IDKK_MAGIC, 0, page, usage, 0)
            self._panel_bridge.send_raw(packet)

    def attach_mouse(self) -> bool:
        packet = _DEVICE_STRUCT.pack(
            IDMD_MAGIC,
            0,  # slot 0
            0x046D,  # vendor_id
            0xC077,  # product_id
            1,  # version
            b"iDroid Web Mouse",
            b"web-mouse-0",
        )
        return self._panel_bridge.send_raw(packet)

    def detach_mouse(self) -> bool:
        self.release_mouse_buttons()
        packet = _DEVICE_STRUCT.pack(IDMD_MAGIC, 0, 0, 0, 0, b"", b"")
        return self._panel_bridge.send_raw(packet)

    def send_pointer(self, buttons: int, x: float, y: float, flags: int = 1) -> bool:
        with self._lock:
            self._held_buttons = int(buttons)
            self._last_pointer_x = float(x)
            self._last_pointer_y = float(y)
        packet = _POINTER_STRUCT.pack(
            IDPT_MAGIC,
            int(buttons),
            int(flags),
            float(x),
            float(y),
        )
        return self._panel_bridge.send_raw(packet)

    def send_wheel(self, dx: float, dy: float) -> bool:
        packet = _WHEEL_STRUCT.pack(IDCR_MAGIC, float(dy), float(dx))
        return self._panel_bridge.send_raw(packet)

    def release_mouse_buttons(self) -> None:
        with self._lock:
            if self._held_buttons == 0:
                return
            self._held_buttons = 0
            x = self._last_pointer_x
            y = self._last_pointer_y
        packet = _POINTER_STRUCT.pack(IDPT_MAGIC, 0, 1, x, y)
        self._panel_bridge.send_raw(packet)
