# SPDX-License-Identifier: GPL-3.0-or-later
"""Aggregated statistics for a performance metric series."""

from dataclasses import dataclass


@dataclass(frozen=True)
class MetricSummary:
    """Aggregated statistics for one (run, scenario, metric, unit) series."""

    run: str
    scenario: str
    metric: str
    unit: str
    sample_count: int
    missing_count: int
    p50: float | None
    p95: float | None
    maximum: float | None
    over_100ms_ratio: float | None
    missing_reasons: tuple[str, ...]
    p99: float | None = None

