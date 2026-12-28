# SPDX-License-Identifier: GPL-3.0-or-later
"""Validated WGS84 fix, with its original substrate measurement time."""
from dataclasses import dataclass
import math


@dataclass(frozen=True)
class LocationFix:
    latitude: float
    longitude: float
    accuracy: float
    boottime_ns: int

    def __post_init__(self):
        for name, lower, upper in (("latitude", -90, 90),
                                   ("longitude", -180, 180),
                                   ("accuracy", 0, 1_000_000)):
            value = getattr(self, name)
            if (isinstance(value, bool) or not isinstance(value, (int, float))
                    or not lower <= value <= upper or not math.isfinite(value)):
                raise ValueError(f"{name} must be a finite number in [{lower}, {upper}]")
        if self.accuracy <= 0:
            raise ValueError("accuracy must be positive metres")
        if (isinstance(self.boottime_ns, bool) or not isinstance(self.boottime_ns, int)
                or not 0 < self.boottime_ns < 2**63):
            raise ValueError("measurement time must be positive signed 64-bit nanoseconds")
