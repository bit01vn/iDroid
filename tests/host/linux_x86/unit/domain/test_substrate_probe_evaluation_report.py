# SPDX-License-Identifier: GPL-3.0-or-later

from __future__ import annotations

import unittest

from tools.linux_x86.domain.value_objects.substrate_probe_evaluation_report import (
    SubstrateProbeEvaluationReport,
)


class SubstrateProbeEvaluationReportTest(unittest.TestCase):
    def test_should_report_compliant_only_when_all_mandatory_clauses_pass(self) -> None:
        passing = SubstrateProbeEvaluationReport(
            lse_atomics_ok=True,
            tpidrro_read_ok=True,
            cntvct_read_ok=True,
            guest_range_reservation_ok=True,
            shared_cache_base_reservation_ok=True,
            memfd_fork_shared_futex_ok=True,
            seccomp_instruction_pointer_trap_ok=True,
        )
        self.assertTrue(passing.is_substrate_compliant())
        self.assertEqual(passing.failed_clauses(), ())

        failing = SubstrateProbeEvaluationReport(
            lse_atomics_ok=True,
            tpidrro_read_ok=True,
            cntvct_read_ok=True,
            guest_range_reservation_ok=True,
            shared_cache_base_reservation_ok=True,
            memfd_fork_shared_futex_ok=True,
            seccomp_instruction_pointer_trap_ok=False,
        )
        self.assertFalse(failing.is_substrate_compliant())
        self.assertEqual(
            failing.failed_clauses(),
            ("S8_S9_SECCOMP_INSTRUCTION_POINTER_TRAP",),
        )


if __name__ == "__main__":
    unittest.main()
