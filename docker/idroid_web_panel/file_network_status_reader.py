# SPDX-License-Identifier: GPL-3.0-or-later
"""Bounded local status view; no addresses, SSIDs or Internet validation claims."""
import json
import math
from pathlib import Path
import time


class FileNetworkStatusReader:
    def __init__(self, directory, clock=time.monotonic):
        self.path = Path(directory) / "linux-network-status.json"
        self.clock = clock

    def read(self):
        unavailable = {"state": "unavailable", "transport": "none", "interface": "",
                       "resolver_configured": False}
        try:
            with self.path.open() as source:
                text = source.read(4097)
            if len(text) > 4096:
                return unavailable
            value = json.loads(text)
            timestamp = value["published_at"]
            if (type(timestamp) not in (int, float) or not math.isfinite(timestamp)
                    or not 0 <= self.clock() - timestamp <= 15):
                return unavailable
            if (value["state"] not in ("routed", "offline", "unavailable")
                    or value["transport"] not in ("none", "ethernet", "wifi", "vpn", "other")
                    or not isinstance(value["interface"], str) or len(value["interface"]) > 15
                    or type(value["resolver_configured"]) is not bool):
                return unavailable
            return {key: value[key] for key in unavailable}
        except (OSError, ValueError, KeyError, TypeError, OverflowError):
            return unavailable
