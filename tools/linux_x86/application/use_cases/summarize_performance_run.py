# SPDX-License-Identifier: GPL-3.0-or-later
"""Application use case summarizing performance samples into p50, p95, and error stats."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
import math

from tools.linux_x86.domain.ports.performance_sample_source import (
    PerformanceSampleSource,
)
from tools.linux_x86.domain.value_objects.performance_sample import PerformanceSample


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


class SummarizePerformanceRun:
    """Collects samples from a PerformanceSampleSource and computes summary statistics."""

    def __init__(self, sample_source: PerformanceSampleSource) -> None:
        self._sample_source = sample_source

    def collect_and_summarize(
        self, run: str, scenario: str
    ) -> tuple[tuple[PerformanceSample, ...], tuple[MetricSummary, ...]]:
        samples = self._sample_source.collect_samples(run=run, scenario=scenario)
        return samples, self.summarize(samples)

    @staticmethod
    def summarize(samples: tuple[PerformanceSample, ...] | list[PerformanceSample]) -> tuple[MetricSummary, ...]:
        grouped_values: dict[tuple[str, str, str, str], list[float]] = defaultdict(list)
        grouped_missing: dict[tuple[str, str, str, str], list[str]] = defaultdict(list)

        for sample in samples:
            key = (sample.run, sample.scenario, sample.metric, sample.unit)
            if sample.value is None:
                grouped_missing[key].append(sample.missing_reason or "unknown")
            else:
                grouped_values[key].append(float(sample.value))

        all_keys = sorted(set(grouped_values.keys()) | set(grouped_missing.keys()))
        summaries: list[MetricSummary] = []
        for key in all_keys:
            run, scenario, metric, unit = key
            values = sorted(grouped_values.get(key, ()))
            missing = grouped_missing.get(key, ())
            p50 = _percentile(values, 0.50)
            p95 = _percentile(values, 0.95)
            maximum = values[-1] if values else None
            over_100ms_ratio: float | None = None
            if values and unit == "ms":
                over_100ms_ratio = sum(1 for v in values if v > 100.0) / len(values)
            summaries.append(
                MetricSummary(
                    run=run,
                    scenario=scenario,
                    metric=metric,
                    unit=unit,
                    sample_count=len(values),
                    missing_count=len(missing),
                    p50=p50,
                    p95=p95,
                    maximum=maximum,
                    over_100ms_ratio=over_100ms_ratio,
                    missing_reasons=tuple(sorted(set(missing))),
                )
            )
        return tuple(summaries)


def _percentile(sorted_values: list[float], quantile: float) -> float | None:
    if not sorted_values:
        return None
    index = max(0, min(len(sorted_values) - 1, math.ceil(quantile * len(sorted_values)) - 1))
    return sorted_values[index]
