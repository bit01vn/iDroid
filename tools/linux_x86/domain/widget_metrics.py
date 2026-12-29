# SPDX-License-Identifier: GPL-3.0-or-later
"""Domain value object for Home and Widget lifecycle timing metrics."""

from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class WidgetLifecycleMetrics:
    """Immutable lifecycle metrics separating Home Screen from Widget milestones."""

    t2_home_first_frame_ms: Optional[int] = None
    t3_first_widget_spawn_ms: Optional[int] = None
    t5_first_widget_content_ms: Optional[int] = None
    t6_all_widgets_ready_ms: Optional[int] = None
    watchdog_kills: int = 0
    jetsam_sheds: int = 0
    widget_pipeline_refusals: int = 0
    refused_texture_format_204: int = 0
    watchdog_lifetimes_ms: tuple[tuple[int, int], ...] = ()
