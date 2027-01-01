<!-- SPDX-License-Identifier: GPL-3.0-or-later -->

# Phase F2 integration contract — DESIGN_ONLY

Checkpoint: `linux_amd64`, base `d28139a0`, subsequent uncommitted Phase F work.
This document authorizes no runtime integration. Private QEMU Y remains the
execution path. The standalone `GuestState` test structure is not a replacement
for QEMU `CPUARMState`. G3 and G4 lack live evidence; G5 is not passed.

## Entry, eligibility and state

A future Tier-2 entry must validate the exact QEMU build, CPU model/features,
translation flags, address-space generation, mapping identity, code generation,
entry PC, required FP/PAC state, and every page used by the region. PC alone is
not an identity. Start with immutable, verified integer regions. Unsupported
operations, unknown state, page crossings without protection, and unproven
atomic/memory ordering use Tier-1 before any architectural side effect.

Use QEMU's canonical architectural state at a defined safepoint. Every exit
publishes the actual PC, x0–x30, SP, all live NZCV bits, SIMD/FP state if used,
FPCR/FPSR, TLS and relevant exclusive-monitor state. The current PoC has only Z;
it must reject unsupported flag consumers and cannot supply the full contract.
Scratch host registers and compiler predictions are never architectural state.
BLR captures the old target before writing LR. Predicted returns and indirect
PIC hits require runtime target validation. A miss preserves architectural state
and dispatches the actual target; it does not execute a predicted continuation.

## Signals, exceptions and syscalls

Tier-2 needs an immutable host-PC-to-guest-PC/state reconstruction table for
every faultable instruction and async interruption point. Recovery must
establish whether a memory side effect committed, reconstruct precisely once,
and enter QEMU's existing signal/exception machinery. A signal must never expose
stale QEMU state or replay a completed store. No allocations, locks, logging or
mutable table walks may be introduced into an async handler without an explicit
safe mechanism. Pending signals and QEMU exclusive operations need bounded
safepoints; an optimized loop cannot defer them indefinitely.

Initially exclude SVC and exit before it, so the existing SUD/SIGSYS/ikernel path
owns syscall dispatch and writable guest signal frames. Tier-1 fallback preserves
existing Darwin semantics and the [substrate contract](../contracts/substrate.md),
including fork/COW and per-thread signal delivery. PAC operations stay in Tier-1.

## Invalidation, fork and code ownership

Participate in QEMU's mmap/TB locks and invalidation epochs. Cover `mmap`,
`munmap`, `mprotect`, `mremap`, writable aliases, shared mappings, guest cache
maintenance, JIT writes, and code mutation by another process. A region spans
multiple blocks/pages: invalidating any dependency invalidates the region and
all inbound PIC links. No executable generation is reclaimed while a thread can
execute or reconstruct state from it. Uncertain coherence requires invalidation
and Tier-1 fallback. Pointer equality, a filename, or fixed VA cannot prove
content identity.

Keep code RX after emission and metadata non-executable. Build in RW storage,
validate bounds/fixups, then publish RX with instruction-cache synchronization.
No live RWX rewriting. Retired RX code remains until an explicit quiescent point.
Compilation, metadata and code-cache limits count inside the unchanged 16 GiB
budget. Eviction must remain correct under repeated misses and memory pressure.

Fork uses QEMU's established hooks. Child counters, compiler workers, locks,
address-space generations and retired-code ownership need explicit reset or
reinitialization; parent-local pointers cannot become shared mutable state.
Threads cannot run a half-published region. Exec discards incompatible artifacts.
Cross-process and persistent code reuse are excluded from initial F2 scope.

## Controls, rollback and required verification

A future experimental build and runtime control both default OFF. Use a separate
binary and state directory; never replace Y or silently enable code through a
launcher. Absence/failure of a compiler or cache yields ordinary Tier-1 execution.
Disabling the option and restarting with the recorded Y binary/configuration
is the rollback. Verify the exact SHA-256 and no stale experimental environment
variables before repeating controls.

Required tests before limited live integration include full-state differential
sequences, PIC misses and changed LR, exception/signal recovery at each state
map, SVC/SIGSYS, page-boundary faults, self-modification, aliases, unmap/remap,
concurrent invalidation, fork after threads, nested fork, code-cache exhaustion,
allocation failure, and unsupported fallback without partial execution. Preserve
known substrate failures separately; test the disabled path against Y as well.
Then run interleaved matched cold/warm boots with unchanged firmware, quota,
RAM, GPU, services and observer. Report A, A→B, B, U, browser receipts, actual
viewer input, audio/network functionality, Settings/Files, health and post-B soak.

G1/G2 synthetic success is necessary but insufficient. G3 must establish live
eligibility/reuse/diversity and measurement overhead; G4 must justify a milestone
with non-overlapping critical-path savings after all costs. No production merge
or Boot60 claim follows from this design.
