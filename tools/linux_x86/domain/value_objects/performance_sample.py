# SPDX-License-Identifier: GPL-3.0-or-later
"""Immutable domain value object representing one performance measurement sample."""

from __future__ import annotations

from dataclasses import dataclass
import math


@dataclass(frozen=True)
class PerformanceSample:
    """Single timestamped measurement sample; missing values carry an explicit reason."""

    run: str
    scenario: str
    source: str
    monotonic_ns: int
    metric: str
    value: float | None
    unit: str
    missing_reason: str | None = None

    def __post_init__(self) -> None:
        for field_name in ("run", "scenario", "source", "metric", "unit"):
            field_value = getattr(self, field_name)
            if not isinstance(field_value, str) or not field_value.strip():
                raise ValueError(f"{field_name} must be a non-empty string")
        if self.monotonic_ns < 0:
            raise ValueError("monotonic_ns must be non-negative")
        if self.value is None:
            if not isinstance(self.missing_reason, str) or not self.missing_reason.strip():
                raise ValueError("missing_reason is required when value is None")
        else:
            if isinstance(self.value, bool) or not isinstance(self.value, (int, float)):
                raise ValueError("value must be numeric or None")
            if not math.isfinite(float(self.value)):
                raise ValueError("value must be finite")
            if self.missing_reason is not None:
                raise ValueError("missing_reason must be None when value is present")
