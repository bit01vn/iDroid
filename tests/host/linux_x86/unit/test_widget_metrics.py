# SPDX-License-Identifier: GPL-3.0-or-later
"""Unit tests for WidgetLifecycleMetrics and WidgetLogParser."""

from dataclasses import FrozenInstanceError
import sys
from pathlib import Path
import unittest

REPOSITORY_ROOT = Path(__file__).resolve().parents[4]
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from tools.linux_x86.domain.widget_metrics import WidgetLifecycleMetrics
from tools.linux_x86.infrastructure.widget_log_parser import WidgetLogParser


class TestWidgetLifecycleMetrics(unittest.TestCase):
    """Tests for the immutable WidgetLifecycleMetrics value object."""

    def test_separates_home_and_widget_milestone_fields(self) -> None:
        metrics = WidgetLifecycleMetrics(
            t2_home_first_frame_ms=4200,
            t3_first_widget_spawn_ms=5100,
            t5_first_widget_content_ms=7800,
            t6_all_widgets_ready_ms=11200,
            watchdog_kills=1,
            jetsam_sheds=2,
            widget_pipeline_refusals=3,
        )

        self.assertEqual(metrics.t2_home_first_frame_ms, 4200)
        self.assertEqual(metrics.t3_first_widget_spawn_ms, 5100)
        self.assertEqual(metrics.t5_first_widget_content_ms, 7800)
        self.assertEqual(metrics.t6_all_widgets_ready_ms, 11200)
        self.assertEqual(metrics.watchdog_kills, 1)
        self.assertEqual(metrics.jetsam_sheds, 2)
        self.assertEqual(metrics.widget_pipeline_refusals, 3)

    def test_is_immutable(self) -> None:
        metrics = WidgetLifecycleMetrics(t2_home_first_frame_ms=1000)
        with self.assertRaises(FrozenInstanceError):
            metrics.watchdog_kills = 5  # type: ignore[misc]

    def test_defaults_are_none_and_zero(self) -> None:
        metrics = WidgetLifecycleMetrics()
        self.assertIsNone(metrics.t2_home_first_frame_ms)
        self.assertIsNone(metrics.t3_first_widget_spawn_ms)
        self.assertIsNone(metrics.t5_first_widget_content_ms)
        self.assertIsNone(metrics.t6_all_widgets_ready_ms)
        self.assertEqual(metrics.watchdog_kills, 0)
        self.assertEqual(metrics.jetsam_sheds, 0)
        self.assertEqual(metrics.widget_pipeline_refusals, 0)
        self.assertEqual(metrics.refused_texture_format_204, 0)
        self.assertEqual(metrics.watchdog_lifetimes_ms, ())


class TestWidgetLogParser(unittest.TestCase):
    """Tests for parsing ikernel.log and gpu-host.log widget events."""

    def test_parses_ikernel_and_gpu_host_log_lines(self) -> None:
        ikernel_lines = [
            "[00:05.100] spawn WidgetRenderer_Default (pid 142)",
            "[00:05.450] spawn WeatherWidget.appex (pid 150)",
            "[00:07.800] ChronodWidgetExtensionWatchdog killed pid 150",
            "[00:08.200] jetsam: priority 40 shed WeatherWidget.appex (pid 150)",
            "[00:09.100] jetsam: memorystatus shed CalendarWidget.appex (pid 161)",
        ]
        gpu_host_lines = [
            "[00:06.000] pipeline refused: client 142 WidgetRenderer_, render pipeline primitive_color_fragment: status 1",
            "[00:06.500] pipeline refused: client 142 WidgetRenderer_, render pipeline primitive_color_fragment: status 1",
            "[00:07.000] pipeline compiled: client 12 SpringBoard, render pipeline ok: status 0",
            "2026-12-29T16:59:50.958215Z reims-vgpu: degradation counts: rt-refused-texture-format-204 4, rt-refused-translation 4",
        ]

        parser = WidgetLogParser()
        metrics = parser.parse_logs(
            ikernel_lines=ikernel_lines,
            gpu_host_lines=gpu_host_lines,
            t2_home_first_frame_ms=4200,
        )

        self.assertEqual(metrics.t2_home_first_frame_ms, 4200)
        self.assertEqual(metrics.t3_first_widget_spawn_ms, 5100)
        self.assertEqual(metrics.watchdog_kills, 1)
        self.assertEqual(metrics.jetsam_sheds, 2)
        self.assertEqual(metrics.widget_pipeline_refusals, 2)
        self.assertEqual(metrics.refused_texture_format_204, 4)
        self.assertEqual(metrics.watchdog_lifetimes_ms, ((150, 2350),))

    def test_handles_empty_logs_cleanly(self) -> None:
        parser = WidgetLogParser()
        metrics = parser.parse_logs(ikernel_lines=[], gpu_host_lines=[])

        self.assertIsNone(metrics.t2_home_first_frame_ms)
        self.assertIsNone(metrics.t3_first_widget_spawn_ms)
        self.assertIsNone(metrics.t5_first_widget_content_ms)
        self.assertIsNone(metrics.t6_all_widgets_ready_ms)
        self.assertEqual(metrics.watchdog_kills, 0)
        self.assertEqual(metrics.jetsam_sheds, 0)
        self.assertEqual(metrics.widget_pipeline_refusals, 0)
        self.assertEqual(metrics.refused_texture_format_204, 0)
        self.assertEqual(metrics.watchdog_lifetimes_ms, ())


if __name__ == "__main__":
    unittest.main()
