# SPDX-License-Identifier: GPL-3.0-or-later

from __future__ import annotations

import unittest

from tools.linux_x86.application.use_cases.evaluate_substrate_probe_output_use_case import (
    EvaluateSubstrateProbeOutputUseCase,
)
from tools.linux_x86.domain.value_objects.substrate_probe_evaluation_report import (
    SubstrateProbeEvaluationReport,
)


class FakeProbeParser:
    def parse(self, raw_probe_output: str) -> SubstrateProbeEvaluationReport:
        compliant = "ALL_OK" in raw_probe_output
        return SubstrateProbeEvaluationReport(
            lse_atomics_ok=compliant,
            tpidrro_read_ok=compliant,
            cntvct_read_ok=compliant,
            guest_range_reservation_ok=compliant,
            shared_cache_base_reservation_ok=compliant,
            memfd_fork_shared_futex_ok=compliant,
            seccomp_instruction_pointer_trap_ok=compliant,
        )


class EvaluateSubstrateProbeOutputUseCaseTest(unittest.TestCase):
    def test_should_delegate_parsing_and_return_compliance_report(self) -> None:
        use_case = EvaluateSubstrateProbeOutputUseCase(parser=FakeProbeParser())
        self.assertTrue(use_case.execute("ALL_OK").is_substrate_compliant())
        self.assertFalse(use_case.execute("FAILED").is_substrate_compliant())


if __name__ == "__main__":
    unittest.main()
