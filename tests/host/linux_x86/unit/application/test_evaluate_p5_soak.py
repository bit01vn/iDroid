# SPDX-License-Identifier: GPL-3.0-or-later
"""Unit tests for P5 soak evaluation and rollback plan generation."""

from __future__ import annotations

import unittest

from tools.linux_x86.application.use_cases.evaluate_p5_soak import (
    SoakConfig,
    SoakSample,
    build_rollback_plan,
    evaluate_soak,
)


class TestEvaluateP5Soak(unittest.TestCase):
    """Tests for evaluate_soak and build_rollback_plan."""

    def test_passing_30_min_soak(self) -> None:
        samples = [
            SoakSample(0.0, 500.0, 40, 100, True),
            SoakSample(900.0, 510.0, 45, 110, True),
            SoakSample(1800.0, 520.0, 50, 120, True),
        ]
        report = evaluate_soak(samples)
        self.assertTrue(report.passed)
        self.assertEqual(report.duration_s, 1800.0)
        self.assertEqual(report.sample_count, 3)
        self.assertAlmostEqual(report.pss_growth_pct or 0.0, 4.0)
        self.assertEqual(report.thread_delta, 10)
        self.assertEqual(report.fd_delta, 20)
        self.assertEqual(report.disconnect_count, 0)
        self.assertEqual(report.audiovisual_defects, 0)
        self.assertEqual(report.reasons, ())

    def test_fails_on_short_duration(self) -> None:
        samples = [
            SoakSample(0.0, 500.0, 40, 100, True),
            SoakSample(600.0, 500.0, 40, 100, True),
        ]
        report = evaluate_soak(samples)
        self.assertFalse(report.passed)
        self.assertTrue(any("duration" in r for r in report.reasons))

    def test_fails_on_pss_leak(self) -> None:
        samples = [
            SoakSample(0.0, 500.0, 40, 100, True),
            SoakSample(1800.0, 530.0, 40, 100, True),
        ]
        report = evaluate_soak(samples)
        self.assertFalse(report.passed)
        self.assertTrue(any("PSS growth" in r for r in report.reasons))

    def test_fails_on_thread_and_fd_leak(self) -> None:
        samples = [
            SoakSample(0.0, 500.0, 40, 100, True),
            SoakSample(1800.0, 500.0, 61, 165, True),
        ]
        report = evaluate_soak(samples)
        self.assertFalse(report.passed)
        self.assertTrue(any("thread delta" in r for r in report.reasons))
        self.assertTrue(any("FD delta" in r for r in report.reasons))

    def test_fails_on_audiovisual_defects(self) -> None:
        samples = [
            SoakSample(0.0, 500.0, 40, 100, True, audio_glitches=1),
            SoakSample(1800.0, 500.0, 40, 100, True, visual_defects=2),
        ]
        report = evaluate_soak(samples)
        self.assertFalse(report.passed)
        self.assertEqual(report.audiovisual_defects, 3)
        self.assertTrue(any("audiovisual defects" in r for r in report.reasons))

    def test_fails_on_final_disconnect(self) -> None:
        samples = [
            SoakSample(0.0, 500.0, 40, 100, True),
            SoakSample(1800.0, 500.0, 40, 100, False),
        ]
        report = evaluate_soak(samples)
        self.assertFalse(report.passed)
        self.assertEqual(report.disconnect_count, 1)
        self.assertTrue(any("disconnected" in r for r in report.reasons))

    def test_fails_on_empty_samples(self) -> None:
        report = evaluate_soak([], SoakConfig())
        self.assertFalse(report.passed)
        self.assertEqual(report.sample_count, 0)
        self.assertEqual(report.reasons, ("no soak samples collected",))

    def test_build_rollback_plan(self) -> None:
        manifest = {
            "git_head": "abc1234",
            "manifest_path": "build/control_manifest.json",
            "qemu_sha256": "deadbeef",
            "ikernel_sha256": "cafebabe",
        }
        plan = build_rollback_plan(
            control_manifest=manifest,
            experiment_flag="IDROID_EXP_FAST_IPC",
            reason="PSS growth exceeded 5%",
        )
        self.assertEqual(plan["control_head"], "abc1234")
        self.assertEqual(plan["control_manifest_path"], "build/control_manifest.json")
        self.assertEqual(plan["control_qemu_sha256"], "deadbeef")
        self.assertEqual(plan["control_ikernel_sha256"], "cafebabe")
        self.assertEqual(plan["experiment_flag"], "IDROID_EXP_FAST_IPC")
        self.assertEqual(plan["reason"], "PSS growth exceeded 5%")
        self.assertEqual(plan["smoke_trials"], 10)
        self.assertEqual(
            plan["restore_commands"],
            (
                "git checkout abc1234",
                "unset IDROID_EXP_FAST_IPC",
                "scripts/build.sh",
            ),
        )


if __name__ == "__main__":
    unittest.main()
