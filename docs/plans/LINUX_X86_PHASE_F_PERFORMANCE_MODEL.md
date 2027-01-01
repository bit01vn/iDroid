<!-- SPDX-License-Identifier: GPL-3.0-or-later -->

# Phase F performance model and decision gates

## 2027-01-01 — Continuation: fork repair, fused PIC and sampler screen

Experimental results only; **F2 remains NO-GO**, G3/G4 remain
INSUFFICIENT_EVIDENCE. No live guest boot, Home A improvement, commit or push.
QEMU Y is unchanged. Earlier checkpoints below retain their historical scope.

- The isolated QEMU patch repairs the child vCPU registry and adds an API 6
  postfork callback. API 5 modules still load (minimum API remains 2), but the
  original exact profiler does not reset inherited counters. Six fork scenarios
  pass, including nested/sibling forks, worker fork and child pthread creation;
  the chained-entry counters remain exactly 9,999 each. Fresh patched-source
  plugins-on build and fixture pass. Plugins-off verification is a header/stub
  compilation, not a complete plugins-off rebuild.
- The new renewal sampler resets child state: seven process profiles and nine
  parallel thread epochs pass validation. Tests cover countdown reconstruction,
  discontinuities, bounds, slot reuse and fork reset with GCC/Clang ASan/UBSan.
  It samples TB entries and observed next-TB transitions, not retired instructions,
  architectural target operands or return-predictor accuracy. `tb_id` is an
  opaque shape key. Output is written at process exit; terminated processes can
  lose capture. No live streaming or representative boot coverage is established.
- Three paired/interleaved overhead runs on the same repaired QEMU **fail 3%**:
  exact counter +8.94–13.24%; sampling period 8192 +11.24–14.26%; period 32768
  +6.92–9.99% process wall time. Lower callback frequency does not remove the
  per-TB instrumentation cost. Hardware perf access was denied; no sysctl changed.
- Fused PIC, capacity four: 1/2/4/6/16 targets yield 3.11/3.38/4.06/3.80/2.48x
  versus Y in the synthetic C-driven workload. Four targets are all-hit; six and
  sixteen retain 31.25% and 75% fallback. One target regresses against the unfused
  control (6.490 vs 5.216 ms). These are not full lifted-loop or boot speedups.
- Validation: scripts suite **494 tests OK, 5 skipped**. Translation substrate
  suite returns 1 on both Y and repaired QEMU for the same three clone/descriptor
  checks; routing, process_vm, DCZ, mremap, lookup, dispatch and JIT cacheline
  checks pass. This suite is not reported as wholly green.

Evidence (local, ignored): `build/phase-f-followup/manifest.json`,
`build/phase-f1.6-fork/fresh-validation/`,
`build/phase-f1.6-fork/patch-check/plugins-off-check.json`,
`build/phase-f-followup/pic/report.json`,
`build/phase-f-followup/sampler-bench/run-h86hv0u3/report.json`,
`build/phase-f-followup/sampler-fork/run.json`, and
`build/phase-f-followup/sampler-parallel/summary.json`.
Build/check commands: `scripts/build_qemu_f1_6_fork_fix.sh`,
`scripts/build_f1_6_sampler.sh`, `python3 scripts/test_f1_6_sampler_state.py`,
`python3 scripts/test_qemu_f1_6_sampler.py`,
`python3 scripts/bench_f1_6_sampler.py --repeats 3`.
See [PIC follow-up](LINUX_X86_PHASE_F_PIC_FOLLOWUP.md) and
[profiler review](LINUX_X86_PHASE_F_PROFILER_REVIEW.md).


This note separates observed boot time from hypothetical Tier-2 trace savings.
The historical S00 Y medians are cold Home A `83.349 s` and warm Home A
`73.121 s` ([profile results](LINUX_X86_BOOT_60S_PROFILE_RESULTS.md)). These
miss the `60 s` Home A target by `23.349 s` cold and `13.121 s` warm. At the earlier checkpoint,
live profiling was blocked by the reproduced `plugins/core.c:292` child-thread
assertion and a failed <=3% instrumentation overhead screen. The continuation
repairs the assertion experimentally, but still fails the overhead screen. Initial sandbox
probes hid GPU devices, but an approved unrestricted read-only preflight found
a working GTX 1660 Ti and driver `595.112.13`. A new matched S00 boot control
was not run in this session. The historical numbers remain useful as arithmetic inputs, not as a
currently reproducible control or evidence that a candidate changed boot time.
The verified QEMU Y artifact identity and synthetic fixture data are recorded
in `build/phase-f-session/f1-benchmark.json` (local, untracked evidence).

## Non-overlapping wall-time model

Let `A` be matched measured Home A wall time, `E` the portion of that same
wall-time interval that both lies on the dependency critical path and executes
eligible Tier-2 work, `S` the effective speedup of that eligible work including
its fallback behavior, and `H` the incremental wall-time penalty outside `E`
(profiling, compilation, dispatch/guards, exits, and other introduced work).
Then:

```text
A_new = A - E + E / S + H
E_needed = (A - target + H) / (1 - 1 / S)
```

This subtraction is valid only when `E` is measured as non-overlapping critical
path wall time. CPU-seconds from threads or cgroups cannot be added to `E`;
concurrent daemon work, waits, scheduler delay, quota throttling, and GPU or
panel work overlap differently. The same interval cannot be counted once as
SpringBoard runtime and again as runqueue, syscall, or cgroup CPU. Compilation
that overlaps independent work is not automatically a full `H`, but its
contention can still extend the critical path and must be measured. Likewise,
fallback execution is either included in effective `S` or separately modeled,
never both.

The profile's cgroup CPU and throttled CPU counters are capacity/resource
observations, not extra wall time. Main-thread runtime, runqueue and residual
are classifications of its timeline, not proof of eligible Tier-2 execution.
Do not add them together or infer `E` from aggregate CPU. A valid G4 model must
attribute intervals to dependencies, quantify overlap, and account for the
measurement overhead itself.

## Sensitivity for the 60-second goal

With an illustrative `H = 1 s`, the eligible critical-path wall time required
to reach Home A `60 s` is:

| Effective `S` | Cold `E` needed from `83.349 s` | Warm `E` needed from `73.121 s` |
| ---: | ---: | ---: |
| `1.5x` | `73.05 s` | `42.36 s` |
| `2x` | `48.70 s` | `28.24 s` |
| `3x` | `36.52 s` | `21.18 s` |
| `5x` | `30.44 s` | `17.65 s` |
| `7x` | `28.41 s` | `16.47 s` |

`H` is an assumption here, not an estimate. Every additional second of `H`
raises required `E` by `1 / (1 - 1/S)` seconds: 3 s at `1.5x`, 2 s at `2x`,
1.5 s at `3x`, 1.25 s at `5x`, and 1.17 s at `7x`. If measured `H` differs,
recalculate from the formula. Cold and warm are separate gates: warm meeting a
target does not establish cold success.

Interpretation: `1.5x` is conservative and demands implausibly broad coverage
unless live traces prove it. `2x–3x` is a central sensitivity range and still
requires `48.70–36.52 s` cold eligible critical-path time. `5x–7x` is
optimistic; even then cold needs `30.44–28.41 s`. No current live measurement
establishes any of these eligible durations. Fixture speedups cannot be
substituted for whole-guest `S`.

## Conditional 80-second milestone

An `80 s` Home A milestone is a planning threshold, not a Boot60 claim. With
the same illustrative `H = 1 s`, cold requires the following eligible wall
time; warm's historical median is already below 80 s, but still needs a
matched repeat and must include the candidate's costs:

| Effective `S` | Cold `E` needed for `A_new <= 80 s` |
| ---: | ---: |
| `1.5x` | `13.05 s` |
| `2x` | `8.70 s` |
| `3x` | `6.52 s` |
| `5x` | `5.44 s` |
| `7x` | `5.08 s` |

Conditional G4 pass for this milestone requires a measured, matched cold
control and candidate; a measured non-overlapping `E`; measured compilation,
profile, guard/dispatch, fallback, invalidation and reuse costs; resource and
quota accounting; and a conservative projection no slower than 80 s. A
candidate's actual matched cold median must then be `<= 80 s`, with no
correctness, service, memory, watchdog, GPU, or interactive regression. If the
projection or live run misses that bar, report the achieved timing and do not
call the milestone passed. None of this authorizes a `60 s` promise.

## Cost and sensitivity ledger for G4

| Cost or uncertainty | Required treatment |
| --- | --- |
| Profiling / discovery | Measure instrumented and uninstrumented runs; include instrumentation overhead and avoid assuming profiles are free. |
| Compilation | Measure cold compile latency, CPU, code bytes, peak memory, and whether it blocks a critical dependency. Amortize only across observed reuse. |
| Guards / dispatch / exits | Include lookup, state validation, indirect target checks, side exits and actual-target dispatch in effective speedup or `H`, once. |
| Tier-1 fallback | Measure unsupported mix and fallback cost; no optimistic eligibility assumption for rejected operations. |
| Invalidation / coherence | Include code mutation, aliases, mappings, cross-page dependencies, invalidation work and recompilation. |
| Trace reuse | Measure hit/reuse distribution, lifetime and warm/cold difference. Do not reuse a trace in the model when its identity or generation changed. |
| Memory | Track code, metadata, compiler scratch and peak process/cgroup use against the existing limit; include eviction/recompile churn and pressure effects. |
| Multiprocess / threads | Measure contention, shared compiler/cache behavior and per-process invalidation; do not multiply one process's speedup across overlapping work. |
| Quota / throttling | Use the reference quota and measured throttling. CPU savings only shorten wall time when they affect a critical dependency or release contention. |
| Dependency overlap | Trace the Home A dependency graph and attribute wall intervals once. Independent parallel work can hide CPU savings; serialized work can expose them. |
| Correctness / production controls | Include safe state recovery, signal/fault/SIGSYS behavior, fork/COW, W^X, bounded cache, rollback and disabled-path validation before G5. |

The ledger makes explicit why subtracting all of a thread's CPU or all
translation time from Home A is invalid. It also prevents the model from
counting a single compile, dispatch, or fallback penalty both inside `S` and
again in `H`.

## Current synthetic evidence

The raw local F1 benchmark identifies QEMU Y SHA-256
`fc15fabd587d2c9a62f6048c7683cc5187a2c05fdb089add73a8d9238477f080`. Its
five-iteration automatic calls fixture has median `0.080963 s` versus Y
`0.575576 s`, or `7.11x`; the contemporaneous pre-fix lifter median was `0.084917 s`. The initial
run measured corrected calls `0.082528 s` versus pre-fix `0.079858 s`; the
reversal is timing variation, not evidence that guards intrinsically speed up
or slow down this fixture. Both runs are retained. The
fixture's measured compile median is `17.76 us` and emitted code is `1,799`
bytes, but those figures omit live trace discovery, general entry guards/dispatch,
fallback frequency and cache/invalidation pressure. They do not determine
guest-wide `S` or `H`. The final indirect report is `build/phase-f-session/indirect/report.json`;
its source hashes match the current source. Across five repeats of one million
iterations with interleaved/alternating backend order, fixed-capacity-four PIC
results are `3.95x`, `3.26x`, and `2.13x` for 1, 2, and 4 targets. The all-hit
four-target row misses the G2 `3x` screen. Six and sixteen targets report
`2.69x` and `4.09x`, with fallback rates `31.25%` and `75%`; the latter is not
proof of compiled-target throughput. Earlier grouped and provisional reports
are retained; the final run implements interleaving and full provenance and was
not selected by timing. The variation reinforces that these short samples do
not establish stable general throughput. This semantic workload differs
from the original handwritten fixture: it uses native host target selection
and decoded BLR plus target body, while QEMU translates a C loop. It is useful
implementation evidence, not proof of general compiled-trace throughput. No
live guest coverage was measured.

## Decision matrix and gates

| Gate | Evidence and current status | Decision consequence |
| --- | --- | --- |
| **G0 — baseline integrity** | **Partial.** Historical S00 cold/warm timing records exist. QEMU Y artifact hash is verified in the local fixture record. A fresh matched S00 boot was not repeated. GPU access was confirmed outside the restrictive sandbox. The separately reproduced plugin fork assertion blocks live F1.6 profiling, not ordinary QEMU Y execution. | Maintain the historical reference, but do not call the current baseline reproducible or use an unmatched live run as an A/B. Restore the live path before boot-performance claims. |
| **G1 — architectural correctness** | **Narrow fixture pass only.** Host fixture checks cover selected semantics; they do not prove full architectural state, exceptions/signals, memory ordering, or unsupported-instruction behavior. Full G1 remains incomplete. | Continue bounded correctness work. No runtime integration or broad correctness claim. |
| **G2 — automatic performance** | **Partial bounded pass in the continuation; general acceptance unproven.** Fused capacity-four reaches 4.06x on four all-hit targets, but mono regresses against its control and sixteen targets fall to 2.48x with 75% fallback. The following unfused results are historical: Calls is `7.11x` in the latest five-iteration automatic fixture. At fixed capacity four the all-hit four-target row is `2.13x`; mono/bimorphic rows are `3.95x`/`3.26x`. Six/sixteen-target rows are `2.69x`/`4.09x` with 31.25%/75% fallback; the last cannot establish compiled-target speedup. The semantic workload has different dispatch structure from the original handwritten fixture. Representative compile/dispatch/guard/fallback costs remain incomplete. | No-go for F2 integration of the current implementation. Consider only research or a conditional C5 redesign; do not generalize fixture results or use `7.11x` as end-to-end `S`. |
| **G3 — guest representativeness** | **Insufficient evidence.** Dynamic guest eligibility, hot-trace reuse, target diversity, unsupported mix, critical-path `E`, sample coverage and representative instrumentation costs remain unmeasured. Synthetic overhead is measured and fails the 3% screen even with the new sampler. | No guest speedup or G4 forecast. Restore live instrumentation access and collect representative evidence. |
| **G4 — end-to-end feasibility** | **Insufficient evidence.** The sensitivity tables are arithmetic, not forecasts; required costs and overlap have not been measured. | Only a conditional `<=80 s` milestone is in scope after G3 and the cost ledger are measured. No Boot60 claim. |
| **G5 — production integration readiness** | **Design only.** F2 specifies important contracts; signal/exception recovery, complete invalidation, resource limits and regressions are not implemented/proven. | No production-path integration. F2 remains a design artifact pending G1, G3 and G4 evidence. |

| Decision | Trigger | Current recommendation |
| --- | --- | --- |
| **Continue narrowly** | Selected correctness work passes and a specific bounded experiment can resolve a named uncertainty. | Retain the correctness fixes; use the failed four-target screen to formulate a new dispatch/side-exit hypothesis. Keep research isolated from Y. |
| **Narrow scope** | Live guest coverage is sparse or only certain trace families are eligible. | Limit any later experiment to the demonstrated trace family and state contract; do not extrapolate to boot-wide savings. |
| **Research-only** | G2 current implementation fails or G3/G4 evidence is unavailable. | **Current overall disposition.** Research and fixture work may continue; no F2 integration, milestone forecast, or performance claim. |
| **Reconsider backend** | Final automatic calls or indirect results fail the G2 `>=3x` requirement after costs, or correctness fails. | Current general-PIC results trigger reconsideration of the implementation. A C5 concept remains conditional research, not a proven alternative; do not compensate with unsupported coverage assumptions. |
| **Maintain Y** | Live baseline cannot be reproduced, G1 fails, G2 misses, or G3/G4 show no meaningful savings after costs. | Keep QEMU Y as the only execution path and defer integration. |

G0 through G5 follow the Phase F decision rules: correctness failure blocks
performance claims; incomplete G3 is `INSUFFICIENT_EVIDENCE`; G4 supporting
only 75–80 seconds warrants reporting that actual intermediate milestone; G4
without meaningful improvement warrants no-go or evidence-based redesign; and
limited experimental integration requires all gates, explicit controls, and
isolated verification. The present evidence supports research-only, with Y
maintained as the execution path. The fused follow-up improves bounded G2 evidence without establishing general acceptance;
G3 and G4 remain insufficient, and G5 remains design-only. This does not
establish a no-go for the broader C5 concept, but it does reject F2 integration
of the current implementation. It does not support Boot60 or production
integration.

Boot success at Home A is distinct from interactive readiness. `A → B`,
observer upper bound `U`, browser receipt/presentation, actual input, service
health and soak remain separate outcomes. Browser receipt is not proof of
compositor presentation or health. See [Phase F2 integration
contract](LINUX_X86_PHASE_F2_INTEGRATION.md) for design-only integration
constraints.
