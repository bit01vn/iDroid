# SPDX-License-Identifier: GPL-3.0-or-later
"""Unit tests for PerformanceSample domain invariants."""

from __future__ import annotations

import math
import unittest

from tools.linux_x86.domain.value_objects.performance_sample import PerformanceSample


class PerformanceSampleTest(unittest.TestCase):
    def test_accepts_valid_numeric_sample(self) -> None:
        sample = PerformanceSample(
            run="p0a",
            scenario="swipe",
            source="web_panel",
            monotonic_ns=123456,
            metric="panel_encode_ms",
            value=4.5,
            unit="ms",
        )
        self.assertEqual(sample.value, 4.5)
        self.assertIsNone(sample.missing_reason)

    def test_requires_missing_reason_when_value_is_none(self) -> None:
        sample = PerformanceSample(
            run="p0a",
            scenario="idle",
            source="procfs",
            monotonic_ns=100,
            metric="total_pss_mib",
            value=None,
            unit="MiB",
            missing_reason="smaps_rollup_unreadable",
        )
        self.assertIsNone(sample.value)
        with self.assertRaises(ValueError):
            PerformanceSample(
                run="p0a",
                scenario="idle",
                source="procfs",
                monotonic_ns=100,
                metric="total_pss_mib",
                value=None,
                unit="MiB",
                missing_reason=None,
            )

    def test_rejects_non_finite_or_blank_fields(self) -> None:
        with self.assertRaises(ValueError):
            PerformanceSample(
                run="p0a",
                scenario="idle",
                source="procfs",
                monotonic_ns=100,
                metric="total_pss_mib",
                value=math.nan,
                unit="MiB",
            )
        with self.assertRaises(ValueError):
            PerformanceSample(
                run="",
                scenario="idle",
                source="procfs",
                monotonic_ns=100,
                metric="total_pss_mib",
                value=1.0,
                unit="MiB",
            )


if __name__ == "__main__":
    unittest.main()
