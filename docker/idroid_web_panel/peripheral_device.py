# SPDX-License-Identifier: GPL-3.0-or-later
"""Peripheral device types, connection states, and status records."""
from dataclasses import dataclass
from enum import Enum


class DeviceType(str, Enum):
    KEYBOARD = "keyboard"
    MOUSE = "mouse"
    MIC = "mic"
    CAMERA = "camera"


class DeviceState(str, Enum):
    DISCONNECTED = "disconnected"
    CONNECTING = "connecting"
    CONNECTED = "connected"
    ERROR = "error"


@dataclass(frozen=True)
class PeripheralStatus:
    device: DeviceType
    state: DeviceState
    error: str | None = None

    def to_dict(self) -> dict[str, str | None]:
        return {
            "device": self.device.value,
            "state": self.state.value,
            "error": self.error,
        }
