# SPDX-License-Identifier: GPL-3.0-or-later
"""Structured conformance report produced from spikes/p0probe output."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SubstrateProbeEvaluationReport:
    """Tracks mandatory L0 substrate contract clauses verified by spikes/p0probe."""

    lse_atomics_ok: bool
    tpidrro_read_ok: bool
    cntvct_read_ok: bool
    guest_range_reservation_ok: bool
    shared_cache_base_reservation_ok: bool
    memfd_fork_shared_futex_ok: bool
    seccomp_instruction_pointer_trap_ok: bool

    def failed_clauses(self) -> tuple[str, ...]:
        clause_checks = (
            ("S1_LSE_ATOMICS", self.lse_atomics_ok),
            ("S2_TPIDRRO_EL0_READ", self.tpidrro_read_ok),
            ("S5_CNTVCT_EL0_READ", self.cntvct_read_ok),
            ("S6_GUEST_RANGE_RESERVATION", self.guest_range_reservation_ok),
            ("S6_SHARED_CACHE_BASE_RESERVATION", self.shared_cache_base_reservation_ok),
            ("S11_S12_S14_MEMFD_FORK_SHARED_FUTEX", self.memfd_fork_shared_futex_ok),
            ("S8_S9_SECCOMP_INSTRUCTION_POINTER_TRAP", self.seccomp_instruction_pointer_trap_ok),
        )
        return tuple(name for name, passed in clause_checks if not passed)

    def is_substrate_compliant(self) -> bool:
        return len(self.failed_clauses()) == 0
