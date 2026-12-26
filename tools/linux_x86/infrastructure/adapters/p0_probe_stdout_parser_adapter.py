# SPDX-License-Identifier: GPL-3.0-or-later
"""Parser adapter translating spikes/p0probe stdout into SubstrateProbeEvaluationReport."""

from __future__ import annotations

import re

from tools.linux_x86.domain.value_objects.substrate_probe_evaluation_report import (
    SubstrateProbeEvaluationReport,
)


class P0ProbeStdoutParserAdapter:
    """Implements SubstrateProbeReportParserPort for spikes/p0probe text output."""

    _LSE_CAS_OK = re.compile(r"LSE cas\s+ok")
    _LSE_LDADD_OK = re.compile(r"LSE ldadd\s+ok")
    _TPIDRRO_OK = re.compile(r"tpidrro_el0 read\s+ok")
    _CNTVCT_OK = re.compile(r"cntvct_el0 read\s+ok")
    _RESERVE_RANGE_OK = re.compile(r"reserve 8\.\.64 GiB:\s+ok")
    _RESERVE_CACHE_OK = re.compile(r"reserve shared cache base 0x180000000:\s+ok")
    _MEMFD_FUTEX_OK = re.compile(r"memfd across fork \+ shared futex:\s+ok")
    _SECCOMP_TRAP_OK = re.compile(
        r"guest svc trapped=1\s+linux-nr\(x8\)=-?\d+\s+ret=42;\s+host getpid still works:\s+1"
    )

    def parse(self, raw_probe_output: str) -> SubstrateProbeEvaluationReport:
        lse_ok = bool(
            self._LSE_CAS_OK.search(raw_probe_output)
            and self._LSE_LDADD_OK.search(raw_probe_output)
        )
        return SubstrateProbeEvaluationReport(
            lse_atomics_ok=lse_ok,
            tpidrro_read_ok=bool(self._TPIDRRO_OK.search(raw_probe_output)),
            cntvct_read_ok=bool(self._CNTVCT_OK.search(raw_probe_output)),
            guest_range_reservation_ok=bool(self._RESERVE_RANGE_OK.search(raw_probe_output)),
            shared_cache_base_reservation_ok=bool(
                self._RESERVE_CACHE_OK.search(raw_probe_output)
            ),
            memfd_fork_shared_futex_ok=bool(self._MEMFD_FUTEX_OK.search(raw_probe_output)),
            seccomp_instruction_pointer_trap_ok=bool(
                self._SECCOMP_TRAP_OK.search(raw_probe_output)
            ),
        )
