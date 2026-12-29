# SPDX-License-Identifier: GPL-3.0-or-later
"""Orchestrates per-device peripheral state machines and bridges."""
from pathlib import Path
import threading
from .camera_bridge import CameraBridge
from .hid_bridge import HidBridge
from .mic_bridge import MicBridge
from .peripheral_device import DeviceState, DeviceType, PeripheralStatus


class PeripheralManager:
    """Manages independent lifecycle and I/O routing for web peripherals."""

    def __init__(
        self,
        hid_bridge: HidBridge,
        mic_bridge: MicBridge | None = None,
        camera_bridge: CameraBridge | None = None,
    ):
        self._hid_bridge = hid_bridge
        self._mic_bridge = mic_bridge
        self._camera_bridge = camera_bridge
        self._lock = threading.Lock()
        self._statuses: dict[DeviceType, PeripheralStatus] = {
            device: PeripheralStatus(device=device, state=DeviceState.DISCONNECTED)
            for device in DeviceType
        }

    @classmethod
    def from_panel_bridge(
        cls,
        panel_bridge,
        peripheral_home: Path | None = None,
    ) -> "PeripheralManager":
        hid = HidBridge(panel_bridge)
        mic = MicBridge(peripheral_home) if peripheral_home is not None else None
        camera = CameraBridge(peripheral_home) if peripheral_home is not None else None
        return cls(hid_bridge=hid, mic_bridge=mic, camera_bridge=camera)

    def get_all_statuses(self) -> dict[str, dict[str, str | None]]:
        with self._lock:
            return {
                device.value: status.to_dict()
                for device, status in self._statuses.items()
            }

    def get_status(self, device: DeviceType) -> PeripheralStatus:
        with self._lock:
            return self._statuses[device]

    def is_connected(self, device: DeviceType) -> bool:
        with self._lock:
            return self._statuses[device].state == DeviceState.CONNECTED

    def connect(self, device: DeviceType) -> PeripheralStatus:
        with self._lock:
            self._statuses[device] = PeripheralStatus(
                device=device, state=DeviceState.CONNECTING
            )
        try:
            if device == DeviceType.KEYBOARD:
                if not self._hid_bridge.attach_keyboard():
                    raise RuntimeError("panel link not connected")
            elif device == DeviceType.MOUSE:
                if not self._hid_bridge.attach_mouse():
                    raise RuntimeError("panel link not connected")
            elif device == DeviceType.MIC:
                if self._mic_bridge is None:
                    raise RuntimeError("peripheral_home is not configured")
                self._mic_bridge.connect()
            elif device == DeviceType.CAMERA:
                if self._camera_bridge is None:
                    raise RuntimeError("peripheral_home is not configured")
                self._camera_bridge.connect()
        except Exception as exc:
            status = PeripheralStatus(
                device=device, state=DeviceState.ERROR, error=str(exc)
            )
            with self._lock:
                self._statuses[device] = status
            return status

        status = PeripheralStatus(device=device, state=DeviceState.CONNECTED)
        with self._lock:
            self._statuses[device] = status
        return status

    def disconnect(self, device: DeviceType) -> PeripheralStatus:
        try:
            if device == DeviceType.KEYBOARD:
                self._hid_bridge.detach_keyboard()
            elif device == DeviceType.MOUSE:
                self._hid_bridge.detach_mouse()
            elif device == DeviceType.MIC and self._mic_bridge is not None:
                self._mic_bridge.disconnect()
            elif device == DeviceType.CAMERA and self._camera_bridge is not None:
                self._camera_bridge.disconnect()
        except Exception as exc:
            status = PeripheralStatus(
                device=device, state=DeviceState.ERROR, error=str(exc)
            )
            with self._lock:
                self._statuses[device] = status
            return status

        status = PeripheralStatus(device=device, state=DeviceState.DISCONNECTED)
        with self._lock:
            self._statuses[device] = status
        return status

    def disconnect_all(self) -> None:
        for device in DeviceType:
            if self.is_connected(device):
                self.disconnect(device)

    def send_key(self, page: int, usage: int, down: bool) -> bool:
        if not self.is_connected(DeviceType.KEYBOARD):
            return False
        return self._hid_bridge.send_key(page, usage, down)

    def send_pointer(self, buttons: int, x: float, y: float, flags: int = 1) -> bool:
        if not self.is_connected(DeviceType.MOUSE):
            return False
        return self._hid_bridge.send_pointer(buttons, x, y, flags=flags)

    def send_wheel(self, dx: float, dy: float) -> bool:
        if not self.is_connected(DeviceType.MOUSE):
            return False
        return self._hid_bridge.send_wheel(dx, dy)

    def write_mic_pcm(self, pcm_bytes: bytes) -> bool:
        if not self.is_connected(DeviceType.MIC) or self._mic_bridge is None:
            return False
        return self._mic_bridge.write_pcm(pcm_bytes)

    def write_camera_frame(self, width: int, height: int, nv12_bytes: bytes) -> bool:
        if not self.is_connected(DeviceType.CAMERA) or self._camera_bridge is None:
            return False
        return self._camera_bridge.write_frame(width, height, nv12_bytes)
