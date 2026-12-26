# SPDX-License-Identifier: GPL-3.0-or-later

from __future__ import annotations

import unittest

from tools.linux_x86.infrastructure.adapters.p0_probe_stdout_parser_adapter import (
    P0ProbeStdoutParserAdapter,
)

SAMPLE_PASSING_P0PROBE = """
ISA (instructions arm64e iOS code assumes):
  LSE cas                      ok
  LSE ldadd                    ok
  tpidrro_el0 read             ok
  cntvct_el0 read              ok
memory:
  reserve 8..64 GiB: ok
  reserve shared cache base 0x180000000: ok
  memfd across fork + shared futex: ok
seccomp by instruction pointer:
  guest svc trapped=1 linux-nr(x8)=0 ret=42; host getpid still works: 1
"""

SAMPLE_FAILING_P0PROBE = """
ISA (instructions arm64e iOS code assumes):
  LSE cas                      SIGILL
  LSE ldadd                    ok
memory:
  reserve 8..64 GiB: ok
seccomp by instruction pointer:
  guest svc trapped=0 linux-nr(x8)=0 ret=0; host getpid still works: 1
"""


class P0ProbeStdoutParserAdapterTest(unittest.TestCase):
    def test_should_parse_compliant_and_non_compliant_p0probe_outputs(self) -> None:
        parser = P0ProbeStdoutParserAdapter()

        passing_report = parser.parse(SAMPLE_PASSING_P0PROBE)
        self.assertTrue(passing_report.is_substrate_compliant())

        failing_report = parser.parse(SAMPLE_FAILING_P0PROBE)
        self.assertFalse(failing_report.is_substrate_compliant())
        self.assertIn("S1_LSE_ATOMICS", failing_report.failed_clauses())
        self.assertIn("S8_S9_SECCOMP_INSTRUCTION_POINTER_TRAP", failing_report.failed_clauses())


if __name__ == "__main__":
    unittest.main()
