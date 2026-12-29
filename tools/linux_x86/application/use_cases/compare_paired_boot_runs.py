# SPDX-License-Identifier: GPL-3.0-or-later
"""Application use case for paired AB/BA boot comparison and P5 acceptance gating."""

from __future__ import annotations

from dataclasses import dataclass
import math
import random
import statistics


_COMPARED_METRICS = ("p50_ms", "p95_ms", "p99_ms", "pss_mib")


@dataclass(frozen=True)
class BootRunObservation:
    """Aggregated metrics for one variant ('A' or 'B') in a paired AB/BA boot."""

    boot_pair_id: str
    variant: str
    order: str
    cohort: str
    scenario: str
    trial_count: int
    failure_count: int
    frame_interval_count: int
    p50_ms: float | None
    p95_ms: float | None
    p99_ms: float | None
    pss_mib: float | None


@dataclass(frozen=True)
class MetricComparison:
    """Paired comparison statistics for one metric across AB/BA boot pairs."""

    metric: str
    a_median: float | None
    b_median: float | None
    delta_median: float | None
    pct_change: float | None
    ci95_low: float | None
    ci95_high: float | None
    paired_count: int


@dataclass(frozen=True)
class PairedComparisonReport:
    """Full paired AB/BA comparison report and P5 acceptance gate result."""

    cohort: str
    scenario: str
    pair_count: int
    total_trials_a: int
    total_trials_b: int
    total_failures_a: int
    total_failures_b: int
    total_intervals_a: int
    total_intervals_b: int
    insufficient_data_reasons: tuple[str, ...]
    metrics: tuple[MetricComparison, ...]
    gate_passed: bool
    gate_reasons: tuple[str, ...]


class ComparePairedBootRuns:
    """Compares paired AB/BA boot observations and evaluates the P5 acceptance gate."""

    def __init__(self, seed: int = 20261229, resamples: int = 2000) -> None:
        if resamples <= 0:
            raise ValueError("resamples must be positive")
        self._seed = seed
        self._resamples = resamples

    def execute(
        self,
        observations: tuple[BootRunObservation, ...] | list[BootRunObservation],
        primary_metric: str = "p95_ms",
    ) -> PairedComparisonReport:
        """Validate pairs, compute bootstrap CIs on B - A, and evaluate the P5 gate."""
        if primary_metric not in _COMPARED_METRICS:
            raise ValueError(f"Unsupported primary_metric: {primary_metric}")

        cohort, scenario, pairs = _group_and_validate_pairs(observations)
        total_trials_a = sum(a.trial_count for a, _ in pairs)
        total_trials_b = sum(b.trial_count for _, b in pairs)
        total_failures_a = sum(a.failure_count for a, _ in pairs)
        total_failures_b = sum(b.failure_count for _, b in pairs)
        total_intervals_a = sum(a.frame_interval_count for a, _ in pairs)
        total_intervals_b = sum(b.frame_interval_count for _, b in pairs)

        insufficient_data_reasons = _collect_insufficient_data_reasons(
            pair_count=len(pairs),
            total_trials_a=total_trials_a,
            total_trials_b=total_trials_b,
            total_intervals_a=total_intervals_a,
            total_intervals_b=total_intervals_b,
        )

        rng = random.Random(self._seed)
        metrics = tuple(
            _compare_metric(metric_name, pairs, rng, self._resamples)
            for metric_name in _COMPARED_METRICS
        )

        gate_passed, gate_reasons = _evaluate_gate(
            metrics=metrics,
            primary_metric=primary_metric,
            total_failures_a=total_failures_a,
            total_failures_b=total_failures_b,
            insufficient_data_reasons=insufficient_data_reasons,
        )

        return PairedComparisonReport(
            cohort=cohort,
            scenario=scenario,
            pair_count=len(pairs),
            total_trials_a=total_trials_a,
            total_trials_b=total_trials_b,
            total_failures_a=total_failures_a,
            total_failures_b=total_failures_b,
            total_intervals_a=total_intervals_a,
            total_intervals_b=total_intervals_b,
            insufficient_data_reasons=insufficient_data_reasons,
            metrics=metrics,
            gate_passed=gate_passed,
            gate_reasons=gate_reasons,
        )


def _group_and_validate_pairs(
    observations: tuple[BootRunObservation, ...] | list[BootRunObservation],
) -> tuple[str, str, list[tuple[BootRunObservation, BootRunObservation]]]:
    if not observations:
        raise ValueError("observations must not be empty")

    expected_cohort = observations[0].cohort
    expected_scenario = observations[0].scenario
    by_pair: dict[str, dict[str, BootRunObservation]] = {}

    for obs in observations:
        if obs.variant not in ("A", "B"):
            raise ValueError(f"Invalid variant {obs.variant!r}; expected 'A' or 'B'")
        if obs.order not in ("AB", "BA"):
            raise ValueError(f"Invalid order {obs.order!r}; expected 'AB' or 'BA'")
        if obs.cohort != expected_cohort or obs.scenario != expected_scenario:
            raise ValueError(
                f"Cohort/scenario mismatch: expected ({expected_cohort!r}, {expected_scenario!r}), "
                f"got ({obs.cohort!r}, {obs.scenario!r})"
            )
        pair_bucket = by_pair.setdefault(obs.boot_pair_id, {})
        if obs.variant in pair_bucket:
            raise ValueError(f"Duplicate variant {obs.variant!r} for boot_pair_id {obs.boot_pair_id!r}")
        pair_bucket[obs.variant] = obs

    pairs: list[tuple[BootRunObservation, BootRunObservation]] = []
    for pair_id in sorted(by_pair):
        bucket = by_pair[pair_id]
        if "A" not in bucket or "B" not in bucket:
            raise ValueError(f"Incomplete boot pair {pair_id!r}: requires both 'A' and 'B'")
        pairs.append((bucket["A"], bucket["B"]))

    return expected_cohort, expected_scenario, pairs


def _collect_insufficient_data_reasons(
    pair_count: int,
    total_trials_a: int,
    total_trials_b: int,
    total_intervals_a: int,
    total_intervals_b: int,
) -> tuple[str, ...]:
    reasons: list[str] = []
    if pair_count < 5:
        reasons.append("pair_count < 5")
    if total_trials_a < 100 or total_trials_b < 100:
        reasons.append("total_trials < 100")
    if total_intervals_a < 1000 or total_intervals_b < 1000:
        reasons.append("total_intervals < 1000")
    return tuple(reasons)


def _compare_metric(
    metric_name: str,
    pairs: list[tuple[BootRunObservation, BootRunObservation]],
    rng: random.Random,
    resamples: int,
) -> MetricComparison:
    paired_values: list[tuple[float, float]] = []
    for obs_a, obs_b in pairs:
        val_a = getattr(obs_a, metric_name)
        val_b = getattr(obs_b, metric_name)
        if val_a is not None and val_b is not None:
            paired_values.append((float(val_a), float(val_b)))

    if not paired_values:
        return MetricComparison(
            metric=metric_name,
            a_median=None,
            b_median=None,
            delta_median=None,
            pct_change=None,
            ci95_low=None,
            ci95_high=None,
            paired_count=0,
        )

    a_vals = [a for a, _ in paired_values]
    b_vals = [b for _, b in paired_values]
    deltas = [b - a for a, b in paired_values]

    a_median = float(statistics.median(a_vals))
    b_median = float(statistics.median(b_vals))
    delta_median = float(statistics.median(deltas))
    pct_change = (delta_median / a_median * 100.0) if a_median != 0.0 else None
    ci95_low, ci95_high = _bootstrap_ci95(deltas, rng, resamples)

    return MetricComparison(
        metric=metric_name,
        a_median=a_median,
        b_median=b_median,
        delta_median=delta_median,
        pct_change=pct_change,
        ci95_low=ci95_low,
        ci95_high=ci95_high,
        paired_count=len(paired_values),
    )


def _bootstrap_ci95(
    deltas: list[float],
    rng: random.Random,
    resamples: int,
) -> tuple[float, float]:
    n = len(deltas)
    boot_medians = sorted(
        float(statistics.median(rng.choices(deltas, k=n)))
        for _ in range(resamples)
    )
    low_idx = max(0, min(resamples - 1, math.ceil(0.025 * resamples) - 1))
    high_idx = max(0, min(resamples - 1, math.ceil(0.975 * resamples) - 1))
    return boot_medians[low_idx], boot_medians[high_idx]


def _evaluate_gate(
    metrics: tuple[MetricComparison, ...],
    primary_metric: str,
    total_failures_a: int,
    total_failures_b: int,
    insufficient_data_reasons: tuple[str, ...],
) -> tuple[bool, tuple[str, ...]]:
    reasons: list[str] = list(insufficient_data_reasons)

    if total_failures_a > 0 or total_failures_b > 0:
        reasons.append("functional_failures_present")

    by_name = {m.metric: m for m in metrics}
    primary = by_name[primary_metric]
    if primary.pct_change is None or primary.pct_change > -10.0:
        reasons.append("primary_metric_improvement_below_10pct")
    if primary.ci95_high is None or primary.ci95_high >= 0.0:
        reasons.append("primary_metric_ci95_not_below_zero")

    for m in metrics:
        if m.metric == primary_metric:
            continue
        if m.pct_change is not None and m.pct_change > 5.0:
            reasons.append(f"{m.metric}_regression_above_5pct")

    return len(reasons) == 0, tuple(reasons)
