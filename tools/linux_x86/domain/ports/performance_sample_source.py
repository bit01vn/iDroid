# SPDX-License-Identifier: GPL-3.0-or-later
"""Domain port for collecting timestamped performance samples."""

from __future__ import annotations

from abc import ABC, abstractmethod

from tools.linux_x86.domain.value_objects.performance_sample import PerformanceSample


class PerformanceSampleSource(ABC):
    """Abstract source producing PerformanceSample records for a run and scenario."""

    @abstractmethod
    def collect_samples(self, run: str, scenario: str) -> tuple[PerformanceSample, ...]:
        """Collect one snapshot of performance samples for the given run and scenario."""
