# SPDX-License-Identifier: GPL-3.0-or-later
"""Unit tests for P3 readiness and paired-manifest validation."""

from __future__ import annotations

import unittest

from tools.linux_x86.application.use_cases.validate_p3_readiness import (
    ReadinessConfig,
    validate_paired_manifests,
    validate_readiness,
)


def _base_manifest() -> dict:
    return {
        "cohort": "x86_64-linux-p3",
        "scenario": "springboard_idle",
        "guest": {
            "device": "iPhone14,7",
            "firmware_build": "24B156",
            "orientation": "portrait",
            "locale": "en_US",
        },
        "display": {
            "viewer": "sdl2",
            "resolution": "1170x2532",
            "encoder": "h264",
        },
        "control": {
            "transport": "hid",
            "gesture": "tap",
        },
        "runtime": {
            "tb_size_mib": 128,
            "shared_tb": True,
            "aslr": True,
        },
    }


class TestValidateReadiness(unittest.TestCase):
    def test_ready_when_scene_and_cpu_stable(self) -> None:
        samples = [(0.0, 20.0), (15.0, 25.0), (35.0, 22.0)]
        result = validate_readiness(
            cpu_samples=samples,
            scene_winner=2,
            scene_margin=8.5,
            expected_scene=2,
        )
        self.assertTrue(result.ready)
        self.assertEqual(result.reasons, ())
        self.assertEqual(result.stable_duration_s, 35.0)
        self.assertEqual(result.cpu_spread_pct, 5.0)

    def test_unready_on_short_window(self) -> None:
        samples = [(10.0, 20.0), (20.0, 22.0)]
        result = validate_readiness(
            cpu_samples=samples,
            scene_winner=1,
            scene_margin=10.0,
            expected_scene=1,
            config=ReadinessConfig(min_stable_seconds=30.0),
        )
        self.assertFalse(result.ready)
        self.assertEqual(result.stable_duration_s, 10.0)
        self.assertTrue(any("stable_duration_s" in r for r in result.reasons))

    def test_unready_on_unstable_cpu(self) -> None:
        samples = [(0.0, 10.0), (30.0, 40.0)]
        result = validate_readiness(
            cpu_samples=samples,
            scene_winner=1,
            scene_margin=10.0,
            expected_scene=1,
        )
        self.assertFalse(result.ready)
        self.assertEqual(result.cpu_spread_pct, 30.0)
        self.assertTrue(any("cpu_spread_pct" in r for r in result.reasons))

    def test_unready_on_wrong_or_low_margin_scene(self) -> None:
        samples = [(0.0, 10.0), (30.0, 12.0)]
        wrong_scene = validate_readiness(
            cpu_samples=samples,
            scene_winner=3,
            scene_margin=12.0,
            expected_scene=1,
        )
        self.assertFalse(wrong_scene.ready)
        self.assertTrue(any("scene_winner" in r for r in wrong_scene.reasons))

        low_margin = validate_readiness(
            cpu_samples=samples,
            scene_winner=1,
            scene_margin=4.0,
            expected_scene=1,
        )
        self.assertFalse(low_margin.ready)
        self.assertTrue(any("scene_margin" in r for r in low_margin.reasons))


class TestValidatePairedManifests(unittest.TestCase):
    def test_matching_manifests_valid(self) -> None:
        a = _base_manifest()
        b = _base_manifest()
        self.assertEqual(validate_paired_manifests(a, b, "runtime.tb_size_mib"), ())

    def test_allowed_independent_variable_difference(self) -> None:
        a = _base_manifest()
        b = _base_manifest()
        b["runtime"]["tb_size_mib"] = 256
        self.assertEqual(validate_paired_manifests(a, b, "runtime.tb_size_mib"), ())
        self.assertEqual(validate_paired_manifests(a, b, "tb_size_mib"), ())

    def test_disallowed_mismatch_reported(self) -> None:
        a = _base_manifest()
        b = _base_manifest()
        b["runtime"]["tb_size_mib"] = 256
        b["display"]["encoder"] = "hevc"
        mismatches = validate_paired_manifests(a, b, "runtime.tb_size_mib")
        self.assertEqual(len(mismatches), 1)
        self.assertIn("display.encoder", mismatches[0])


if __name__ == "__main__":
    unittest.main()
