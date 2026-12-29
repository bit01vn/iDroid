# SPDX-License-Identifier: GPL-3.0-or-later
"""Infrastructure parser for widget lifecycle events in ikernel and gpu-host logs."""

import re
from typing import Iterable, Optional

from tools.linux_x86.domain.widget_metrics import WidgetLifecycleMetrics

_TIMESTAMP_PATTERN = re.compile(r"\[(\d{2}):(\d{2})\.(\d{3})\]")
_WATCHDOG_PATTERN = re.compile(r"ChronodWidgetExtensionWatchdog")
_WATCHDOG_PID_PATTERN = re.compile(r"\b(?:ends|killed)\s+pid\s+(\d+)\b")
_SPAWN_PID_PATTERN = re.compile(r"\bpid\s+(\d+)\b")
_JETSAM_SHED_PATTERN = re.compile(r"jetsam:.*\bshed\b")
_WIDGET_SPAWN_PATTERN = re.compile(r"(?:WidgetRenderer_|\.appex)")
_WIDGET_PIPELINE_REFUSAL_PATTERN = re.compile(
    r"pipeline refused: client .*WidgetRenderer_.*primitive_color_fragment: status 1"
)
_REFUSED_TEXTURE_FORMAT_204_PATTERN = re.compile(r"rt-refused-texture-format-204\s+(\d+)")


class WidgetLogParser:
    """Parses ikernel.log and gpu-host.log streams into WidgetLifecycleMetrics."""

    def parse_logs(
        self,
        ikernel_lines: Iterable[str],
        gpu_host_lines: Iterable[str],
        t2_home_first_frame_ms: Optional[int] = None,
        t5_first_widget_content_ms: Optional[int] = None,
        t6_all_widgets_ready_ms: Optional[int] = None,
    ) -> WidgetLifecycleMetrics:
        """Aggregate widget lifecycle milestones and failure counts from log lines."""
        first_widget_spawn_ms: Optional[int] = None
        spawn_times_by_pid: dict[int, int] = {}
        watchdog_lifetimes: list[tuple[int, int]] = []
        watchdog_kills = 0
        jetsam_sheds = 0
        widget_pipeline_refusals = 0
        refused_texture_format_204 = 0

        for line in ikernel_lines:
            timestamp_ms = self._extract_timestamp_ms(line)
            if _WIDGET_SPAWN_PATTERN.search(line):
                if first_widget_spawn_ms is None:
                    first_widget_spawn_ms = timestamp_ms
                if timestamp_ms is not None:
                    spawn_pid_match = _SPAWN_PID_PATTERN.search(line)
                    if spawn_pid_match is not None:
                        spawn_times_by_pid[int(spawn_pid_match.group(1))] = timestamp_ms
            if _WATCHDOG_PATTERN.search(line):
                watchdog_kills += 1
                if timestamp_ms is not None:
                    pid_match = _WATCHDOG_PID_PATTERN.search(line)
                    if pid_match is not None:
                        pid = int(pid_match.group(1))
                        spawn_ms = spawn_times_by_pid.get(pid)
                        if spawn_ms is not None and timestamp_ms >= spawn_ms:
                            watchdog_lifetimes.append((pid, timestamp_ms - spawn_ms))
            if _JETSAM_SHED_PATTERN.search(line):
                jetsam_sheds += 1

        for line in gpu_host_lines:
            if _WIDGET_PIPELINE_REFUSAL_PATTERN.search(line):
                widget_pipeline_refusals += 1
            fmt_match = _REFUSED_TEXTURE_FORMAT_204_PATTERN.search(line)
            if fmt_match is not None:
                refused_texture_format_204 = max(
                    refused_texture_format_204, int(fmt_match.group(1))
                )

        return WidgetLifecycleMetrics(
            t2_home_first_frame_ms=t2_home_first_frame_ms,
            t3_first_widget_spawn_ms=first_widget_spawn_ms,
            t5_first_widget_content_ms=t5_first_widget_content_ms,
            t6_all_widgets_ready_ms=t6_all_widgets_ready_ms,
            watchdog_kills=watchdog_kills,
            jetsam_sheds=jetsam_sheds,
            widget_pipeline_refusals=widget_pipeline_refusals,
            refused_texture_format_204=refused_texture_format_204,
            watchdog_lifetimes_ms=tuple(watchdog_lifetimes),
        )

    def _extract_timestamp_ms(self, line: str) -> Optional[int]:
        """Extract [MM:SS.mmm] prefix timestamp as milliseconds, if present."""
        match = _TIMESTAMP_PATTERN.search(line)
        if match is None:
            return None
        minutes = int(match.group(1))
        seconds = int(match.group(2))
        milliseconds = int(match.group(3))
        return (minutes * 60 + seconds) * 1000 + milliseconds
