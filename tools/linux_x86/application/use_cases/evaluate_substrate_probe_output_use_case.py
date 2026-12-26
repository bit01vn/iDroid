# SPDX-License-Identifier: GPL-3.0-or-later
"""Use case for evaluating spikes/p0probe conformance output."""

from __future__ import annotations

from tools.linux_x86.domain.ports.substrate_probe_report_parser_port import (
    SubstrateProbeReportParserPort,
)
from tools.linux_x86.domain.value_objects.substrate_probe_evaluation_report import (
    SubstrateProbeEvaluationReport,
)


class EvaluateSubstrateProbeOutputUseCase:
    """Evaluates raw p0probe stdout against mandatory L0 substrate contract clauses."""

    def __init__(self, parser: SubstrateProbeReportParserPort) -> None:
        self._parser = parser

    def execute(self, raw_probe_output: str) -> SubstrateProbeEvaluationReport:
        return self._parser.parse(raw_probe_output)
