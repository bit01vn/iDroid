# SPDX-License-Identifier: GPL-3.0-or-later
"""Narrow domain port for parsing spikes/p0probe output."""

from __future__ import annotations

from typing import Protocol

from tools.linux_x86.domain.value_objects.substrate_probe_evaluation_report import (
    SubstrateProbeEvaluationReport,
)


class SubstrateProbeReportParserPort(Protocol):
    """Parses raw stdout from spikes/p0probe into a structured evaluation report."""

    def parse(self, raw_probe_output: str) -> SubstrateProbeEvaluationReport:
        ...
