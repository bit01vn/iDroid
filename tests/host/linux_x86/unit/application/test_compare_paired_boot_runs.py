# SPDX-License-Identifier: GPL-3.0-or-later
"""Unit tests for ComparePairedBootRuns use case."""

from __future__ import annotations

import unittest

from tools.linux_x86.application.use_cases.compare_paired_boot_runs import (
    BootRunObservation,
    ComparePairedBootRuns,
)


def _make_obs(
    pair_id: str,
    variant: str,
    order: str = "AB",
    cohort: str = "pixel_8",
    scenario: str = "swipe",
    trial_count: int = 25,
    failure_count: int = 0,
    frame_interval_count: int = 250,
    p50_ms: float | None = 10.0,
    p95_ms: float | None = 20.0,
    p99_ms: float | None = 30.0,
    pss_mib: float | None = 200.0,
) -> BootRunObservation:
    return BootRunObservation(
        boot_pair_id=pair_id,
        variant=variant,
        order=order,
        cohort=cohort,
        scenario=scenario,
        trial_count=trial_count,
        failure_count=failure_count,
        frame_interval_count=frame_interval_count,
        p50_ms=p50_ms,
        p95_ms=p95_ms,
        p99_ms=p99_ms,
        pss_mib=pss_mib,
    )


class ComparePairedBootRunsTest(unittest.TestCase):
    def test_passes_with_five_ab_ba_pairs_and_10pct_p95_improvement(self) -> None:
        observations: list[BootRunObservation] = []
        orders = ("AB", "BA", "AB", "BA", "AB")
        for idx, order in enumerate(orders, start=1):
            pair_id = f"pair_{idx}"
            observations.append(
                _make_obs(
                    pair_id=pair_id,
                    variant="A",
                    order=order,
                    p50_ms=10.0,
                    p95_ms=20.0,
                    p99_ms=30.0,
                    pss_mib=200.0,
                )
            )
            observations.append(
                _make_obs(
                    pair_id=pair_id,
                    variant="B",
                    order=order,
                    p50_ms=9.0,
                    p95_ms=17.0,
                    p99_ms=27.0,
                    pss_mib=198.0,
                )
            )

        report = ComparePairedBootRuns().execute(observations)
        self.assertTrue(report.gate_passed)
        self.assertEqual(report.gate_reasons, ())
        self.assertEqual(report.insufficient_data_reasons, ())
        self.assertEqual(report.pair_count, 5)
        self.assertEqual(report.total_trials_a, 125)
        self.assertEqual(report.total_trials_b, 125)
        self.assertEqual(report.total_intervals_a, 1250)
        self.assertEqual(report.total_intervals_b, 1250)

        by_metric = {m.metric: m for m in report.metrics}
        p95 = by_metric["p95_ms"]
        self.assertAlmostEqual(p95.pct_change or 0.0, -15.0)
        self.assertIsNotNone(p95.ci95_high)
        self.assertLess(p95.ci95_high or 0.0, 0.0)

    def test_flags_insufficient_data_for_pairs_trials_and_intervals(self) -> None:
        observations = [
            _make_obs("pair_1", "A", trial_count=20, frame_interval_count=100, p95_ms=20.0),
            _make_obs("pair_1", "B", trial_count=20, frame_interval_count=100, p95_ms=17.0),
            _make_obs("pair_2", "A", trial_count=20, frame_interval_count=100, p95_ms=20.0),
            _make_obs("pair_2", "B", trial_count=20, frame_interval_count=100, p95_ms=17.0),
        ]
        report = ComparePairedBootRuns().execute(observations)
        self.assertFalse(report.gate_passed)
        self.assertEqual(
            report.insufficient_data_reasons,
            ("pair_count < 5", "total_trials < 100", "total_intervals < 1000"),
        )

    def test_rejects_functional_failures(self) -> None:
        observations: list[BootRunObservation] = []
        for idx in range(1, 6):
            observations.append(_make_obs(f"pair_{idx}", "A", p95_ms=20.0, failure_count=1 if idx == 1 else 0))
            observations.append(_make_obs(f"pair_{idx}", "B", p95_ms=17.0))

        report = ComparePairedBootRuns().execute(observations)
        self.assertFalse(report.gate_passed)
        self.assertIn("functional_failures_present", report.gate_reasons)

    def test_rejects_noisy_ci_crossing_zero(self) -> None:
        a_vals = [20.0, 20.0, 20.0, 15.0, 15.0]
        b_vals = [17.0, 17.0, 17.0, 22.0, 22.0]
        observations: list[BootRunObservation] = []
        for idx, (a_v, b_v) in enumerate(zip(a_vals, b_vals), start=1):
            observations.append(_make_obs(f"pair_{idx}", "A", p95_ms=a_v))
            observations.append(_make_obs(f"pair_{idx}", "B", p95_ms=b_v))

        report = ComparePairedBootRuns().execute(observations)
        self.assertFalse(report.gate_passed)
        self.assertIn("primary_metric_ci95_not_below_zero", report.gate_reasons)

    def test_rejects_pss_regression_above_5pct(self) -> None:
        observations: list[BootRunObservation] = []
        for idx in range(1, 6):
            observations.append(_make_obs(f"pair_{idx}", "A", p95_ms=20.0, pss_mib=200.0))
            observations.append(_make_obs(f"pair_{idx}", "B", p95_ms=17.0, pss_mib=212.0))

        report = ComparePairedBootRuns().execute(observations)
        self.assertFalse(report.gate_passed)
        self.assertIn("pss_mib_regression_above_5pct", report.gate_reasons)

    def test_raises_on_cohort_or_scenario_mismatch(self) -> None:
        observations = [
            _make_obs("pair_1", "A", cohort="pixel_8", scenario="swipe"),
            _make_obs("pair_1", "B", cohort="pixel_9", scenario="swipe"),
        ]
        with self.assertRaises(ValueError):
            ComparePairedBootRuns().execute(observations)


if __name__ == "__main__":
    unittest.main()
