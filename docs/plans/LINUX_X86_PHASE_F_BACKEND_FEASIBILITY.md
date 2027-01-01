<!-- SPDX-License-Identifier: GPL-3.0-or-later -->

# Linux x86_64 Phase F — Alternative Translation Backend Feasibility & Performance Model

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


**Date:** 2027-01-01
**Branch / Base:** `linux_amd64` (`6b1cae34`)
**Primary KPI:** Cold & Warm **Home A `<= 60.0 s`** (`Boot 90s Home A` **PASSED** in Phase 47; `B`, `U`, and browser end-to-end are mandatory regression guards; `Full interactive <= 60 s` is a separate stretch goal).

---

## 1. Current Architecture

- **Guest execution:** Unmodified iOS/iPadOS (`iOS 27.2.1` / `24B156`) arm64e user-space processes + static arm64 `ikernel` (`kernel/`, C++20) running under **private QEMU 10.2 `linux-user` TCG** (`-O3 -march=native`, `384 MiB` foreground TB / `80 MiB` background TB, `--syscall-user-dispatch` / `SIGSYS`, `fork()` + COW, shared memory arena).
- **Host graphics & I/O:** `gpu-host` (`reims-vgpu` + `metal2vulkan` -> NVIDIA Vulkan, `128 MiB` surface RAM), `web-panel`, `exec-validation-helper`, `shared-tb-writer`.
- **Resource envelope (`Y`):** Ubuntu native, Intel Core i5-13500 (12 logical CPUs on 6 P-cores `0-11`, 8 E-cores `12-19`), NVIDIA Vulkan, `MemoryMax=16G`, `CPUQuota=1600%`, `pad-13` registry, no snapshot/resume.

---

## 2. Measured Bottlenecks (`Y` Baseline)

- **`S00` Median (`Y`):** Cold `F=19.235 / A=83.349 / B=91.915 / U=91.986 s`; Warm `F=19.032 / A=73.121 / B=76.689 / U=77.150 s`.
- **Recent `Y` controls (`Y05`–`Y08`):** Cold `A = 83.903–87.006 s`, Warm `A = 72.911–73.829 s`.
- **`D04` `SpringBoard` main thread CPU breakdown:** `32.51%` JIT code, `62.62%` QEMU C code (`helper_lookup_tb_ptr` `16.73%`, `interval_tree_iter_first` `5.65%`, `qht_lookup_custom` `4.74%`, `tb_htable_lookup` `0.92%`, `arm_get_tb_cpu_state` `0.73%`, `curr_cflags` `0.64%`), `4.87%` other (`F02_CPU` sampled `4.906 s` syscall body CPU across all `SpringBoard` threads at 150k traps).
- **`E03` `SpringBoard` main thread `F -> A` (`Y` cold):** `runtime ≈ 37.88 s` (`33.73 s` warm), `runqueue ≈ 6.68 s` (`4.41 s` warm), `residual ≈ 15.45 s` (`13.87 s` warm; `majflt=1`, `minflt≈45k`, `voluntary_ctxt_switches≈63.8k` `futex_do_wait` across short IPC/`ulock_wait2` waits).
- **Rejected QEMU micro-opts & scheduling tweaks:** `Z1` (2-way `JumpCache`), `Z2` (`exec_page_cache`), `Z3` (Fixed-VA Hybrid Shared JIT), `Patch 22`, `E02-PFC` (`-DIDROID_PAGEFLAGS_CACHE`), `E02-JIT` (inline `GOTO_PTR` TCG ops, `+2.33 s` cold `A` regression), `E_WIDGETS_01` (`+8.51 s` cold `A` regression), `E_BG_01` (`+2.20 s` cold `A` regression).

---

## 3. Startup Critical Path (`t0 -> 14s -> F`)

Verified on `Y07/cold` (`/tmp/ewidgets-eaddwnge/Y07/cold/`):
- `start_ns` (`t0`): `0.000 s` (`start.log` mtime `17:34:27.608Z`).
- `exec_launchd` (`E06_E03`): `0.700 s`; `fsck_start -> fsck_end`: `1.045 -> 1.254 s`.
- `spawn_SpringBoard` / `spawn_backboardd` (`E06_E03`): `7.129 s` / `7.362 s` (`t=0..6 s` averages only `1.11` host cores).
- `first_connected` (panel TCP): `11.746 s` (`Y07/cold`).
- First GPU pipeline (`newRenderPipelineStateWithDescriptor` in `gpu-host.log` `17:34:40.807Z` vs `start.log` mtime): `~13.20 s`.
- First frame `encode_done_ns`: `20.595 s` (`+7.40 s` after 1st GPU pipeline; `19.413 s` in `E06_E03`).
- **Recoverable host/GPU-pipeline upper bound:** `~1–3 s` (overlapping `web-panel`/`gpu-host`/`BootCacheWarmer` startup and avoiding cold pipeline stalls), insufficient by itself to reach `60 s`.

---

## 4. CPU Fan-out Evidence

Windowed cgroup breakdown (`Y07/cold/metrics.jsonl` + `c01-procs.jsonl`):
- `t0 -> 14 s`: `97.85 s` cgroup CPU, `6.88 s` throttled. Replay at base `d28139a0` covers `13.002650297 s` of the `14 s` window (92.876%): `7.5255` CPU per covered wall second; `6.9894` CPU per full-window second. Neither rate extrapolates the missing interval.
- `14 s -> F`: `95.98 s` cgroup CPU (`16.0x` cores), `12.86 s` throttled (`ikernel` `1.97 s`, `gpu-host` `0.31 s`).
- `F -> A` (`65.008393270 s` full window; `64.018711994 s` covered, 98.478%): `969.42 s` cgroup CPU (`15.1428` CPU per covered wall second; `14.9123` per full-window second), **`81.65 s` throttled** (`75%` of total run throttling; `ikernel` `17.60 s`, `gpu-host` `4.46 s`, remaining `~97.7%` is guest daemon + widget execution under QEMU).
- Top `F -> A` consumers (`c01-procs.jsonl`): `SpringBoard` (`87.98 s`), `chronod` (`52.79 s`), `identityservicesd` (`49.79 s`), `trustd` (`42.44 s`), `audiomxd` (`30.29 s`), `StocksWidget` (`27.04 s`), `duetexpertd` (`21.43 s`), `locationd` (`19.60 s`), `WorldClockWidget` (`17.90 s`), `geod` (`17.47 s`).
- **Respawn loop:** `/usr/libexec/asd` aborts `11` times in `Y07/cold/ikernel.log` (`namespace 1024 code 0x1: GS`, `8.12 s` CPU across 8 PIDs in `c01-procs.jsonl`, `~0.8%` of `F -> A` CPU). Fixing it is clean-up, not a `25 s` lever.

---

## 5. Backend Compatibility Matrix (ARM64/ARM64e -> x86_64 Linux)

| ID | Candidate | Direction / Mode | `fork`+COW & Signals | `SUD` (`SIGSYS`) | PAC / ARM64e | `mprotect` / Invalidation | License (`GPL-3.0-or-later`) | Verdict |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **C1** | Newer QEMU (`10.3`/`11.0`) | ARM64 -> x86_64 (`linux-user`) | Yes | Requires iDroid patch | Yes (non-QARMA5 PAuth) | Yes | GPL-2.0-or-later (compat) | **Baseline / Fallback** |
| **C2** | Dynarmic | ARM64 -> x86_64 (embedded) | **No** | **No** | **No** (incomplete) | Manual | 0BSD (compat) | **NO-GO** |
| **C3** | LLVM ORC JIT | Backend IR -> x86_64 | Host-managed | Host-managed | Lifter-dependent | Host-managed | Apache-2.0 w/ LLVM-exc (compat) | **Viable Tier-2 (heavy)** |
| **C4** | Cranelift | Backend CLIF -> x86_64 | Host-managed | Host-managed | Lifter-dependent | Host-managed | Apache-2.0 w/ LLVM-exc (compat) | **Viable Tier-2** |
| **C5** | **Tiered DBT (QEMU + Tier-2 Trace/Region)** | ARM64 -> x86_64 (`linux-user`) | Yes (QEMU Tier-1) | Yes (QEMU Tier-1) | Yes (QEMU Tier-1) | Yes (QEMU Tier-1) | GPL-3.0-or-later | **Best Architecture** |
| **C6** | Immutable Code Artifacts | Caching model | Needs COW/mapping ID | Compatible | Key/feature tagged | `mprotect` epoch | N/A | **Viable w/ C5/C7** |
| **C7** | Persistent Translation Reuse | Cross-boot process-local | Process-local, no snapshot | Compatible | Versioned by dyld+flags | `mprotect` epoch | N/A | **Viable w/ C6** |
| **C8** | Berberis / Box64 / FEX / Rosetta2 / KVM | Berberis: Android-only; Box64/FEX/Rosetta2: **x86_64->ARM64**; KVM: same-ISA | No | No | No | No | — | **NO-GO** |

---

## 6. Performance Model (`new_time = baseline_time - eligible + eligible / speedup + overhead`)

Starting from Cold `Home A = 85.0 s` (target `60.0 s`, gap `25.0 s`), using:
`new_time = 85.0 - eligible_critical_path_time + eligible_critical_path_time / speedup + overhead`:

| `eligible` | `speedup=1.5x` (`ov=0/3s`) | `speedup=2.0x` (`ov=0/3s`) | `speedup=3.0x` (`ov=0/3s`) | `speedup=5.0x` (`ov=0/3s`) | `speedup=7.0x` (`ov=0/3s`) |
| ---: | --- | --- | --- | --- | --- |
| `5 s` | `83.3 / 86.3 s` | `82.5 / 85.5 s` | `81.7 / 84.7 s` | `81.0 / 84.0 s` | `80.7 / 83.7 s` |
| `10 s` | `81.7 / 84.7 s` | `80.0 / 83.0 s` | `78.3 / 81.3 s` | `77.0 / 80.0 s` | `76.4 / 79.4 s` |
| `15 s` | `80.0 / 83.0 s` | `77.5 / 80.5 s` | `75.0 / 78.0 s` | `73.0 / 76.0 s` | `72.1 / 75.1 s` |
| `20 s` | `78.3 / 81.3 s` | `75.0 / 78.0 s` | `71.7 / 74.7 s` | `69.0 / 72.0 s` | `67.9 / 70.9 s` |
| `25 s` | `76.7 / 79.7 s` | `72.5 / 75.5 s` | `68.3 / 71.3 s` | `65.0 / 68.0 s` | `63.6 / 66.6 s` |
| `30 s` | `75.0 / 78.0 s` | `70.0 / 73.0 s` | `65.0 / 68.0 s` | `61.0 / 64.0 s` | **`59.3 / 62.3 s`** |
| `35 s` | `73.3 / 76.3 s` | `67.5 / 70.5 s` | `61.7 / 64.7 s` | **`57.0 / 60.0 s`** | **`55.0 / 58.0 s`** |

- **Milestone thresholds (`overhead = 1 s`, `speedup = 7.0x`):** `80 s` requires `eligible >= 7.0 s`; `75 s` requires `>= 12.8 s`; `70 s` requires `>= 18.7 s`; `65 s` requires `>= 24.5 s`; **`60 s` requires `>= 30.3 s`** (or `>= 29.17 s` at `0 s` overhead).
- **Guest coverage representativeness (F1.6):** Currently **`INSUFFICIENT_EVIDENCE`** — dynamic guest opcode mix, indirect-branch target diversity, hot-trace reuse, and unsupported instruction ratio on live iOS have not been profiled yet. We do **not** assume all `38 s` `SpringBoard` runtime or `18.5 s` startup is eligible for Tier-2.

---

## 7. Required Speedup

- **Required guest-execution speedup over private QEMU 10.2 TCG:** **`~1.5x` (system-wide) to `~1.9–2.0x` (critical-path-only)** to reach Cold `Home A <= 60.0 s` without changing firmware behavior or `CPUQuota=1600%`.
- **Evidence status:** Synthetic benchmark below identifies where that `2x+` speedup is physically available; actual end-to-end iOS speedup remains `INSUFFICIENT_EVIDENCE` until a Tier-2 trace/region lifter PoC is built.

---

## 8. Candidate Selection

**Selected direction: C5 (Tiered DBT: private QEMU `linux-user` Tier-1 + Trace/Region Tier-2 optimizer using Cranelift C4 or custom x86_64 trace JIT), optionally paired with C6/C7 immutable persistent artifacts.**
- Preserves 100% of QEMU's verified `fork`/COW, `SUD`, `SIGSYS`, `mprotect`, and PAC/ARM64e semantics in Tier-1 while targeting hot cross-block traces (`bl`/`ret` + `br xN` indirect dispatch).

---

## Current review qualification

The current integration decision is **NO-GO for F2 with this implementation**.
Final calls is `7.11x` in five interleaved fixture runs; automatic PIC at fixed
capacity four reaches `3.95x/3.26x/2.13x/2.69x/4.09x` for 1/2/4/6/16 targets.
The all-hit four-target screen misses 3x; the last row includes 75% decoder
fallback. A firmware-free test reproduces the plugin fork/thread assertion;
inline profiler overhead is +15.48%, above the 3% requirement. GPU availability
was confirmed outside the restricted sandbox. G3/G4 remain insufficient; no live
boot improvement or Boot60 success is claimed. See the current handoff and
linked focused reports before interpreting the historical decisions below.

The historical PASS labels below describe the fixtures tested at those checkpoints.
The later review reproduced BLR X30, XZR/SP and modified-LR RET defects outside
that corpus. The current working tree fixes them and expands verification; see
[correctness checkpoint](LINUX_X86_PHASE_F_CORRECTNESS.md). They did not affect
QEMU Y because the lifter has no production call sites. F1.6 remains
INSUFFICIENT_EVIDENCE, with live collection blocked and profiler overhead not
accepted. F2 remains DESIGN_ONLY; no standalone speedup proves Boot60.
The raw Y07 replay uses collector sample-start timestamps. The often quoted
`65.009 s` subtracts rounded F/A values; raw nanoseconds give `65.008393270 s`.
Run `python3 scripts/audit_boot60_windows.py /tmp/ewidgets-eaddwnge/Y07/cold`
to reproduce the separate window and covered denominators. Historical CPU
figures are preserved, with their denominators clarified rather than rescaled.

## 9. Synthetic PoC Results (QEMU `Y` vs Native `x86_64` Ceiling)

Self-written static benchmark (`/tmp/arm64_dbt_bench.c`, compiled with `aarch64-linux-gnu-gcc -O2 -static` vs `gcc -O2 -static` on `i5-13500`):

| Workload | Native `x86_64` | QEMU `Y` (`aarch64`) | Slowdown (`QEMU / Native`) | Implication |
| --- | ---: | ---: | ---: | --- |
| `int_direct` (ALU + loop) | `0.063373 s` | `0.092001 s` | **`1.45x`** | Single-block ALU is already near native. |
| `cond` (data-dependent) | `0.045218 s` | `0.056046 s` | **`1.24x`** | Conditional branches are fast in TCG. |
| `mem` (pointer-chase) | `0.056537 s` | `0.080262 s` | **`1.42x`** | Memory ops are near native. |
| `atomics` (`__atomic_fetch_add`) | `0.040164 s` | `0.101300 s` | `2.52x` | Moderate atomic overhead. |
| **`indirect` (`br xN` dispatch)** | `0.021504 s` | `0.405965 s` | **`18.88x`** | **#1 bottleneck** (`helper_lookup_tb_ptr`). |
| **`calls` (`bl` / `ret` tree)** | `0.036049 s` | `0.586770 s` | **`16.28x`** | **#2 bottleneck** (no return-stack / trace inlining). |
| **`simd` (NEON-vectorizable)** | `0.012334 s` | `0.189460 s` | **`15.36x`** | **#3 bottleneck** (SIMD lowering). |
| `cold_blocks` (1000 distinct blocks) | `0.000008 s` | `0.003803 s` | `475x` | Cold TCG translation latency. |
| `fork_multi` (4 procs) | `0.020333 s` | `0.131269 s` | `6.46x` | Process-local fork + execution. |
| **Total (`maxrss`)** | `0.295574 s` (`748 KB`) | `1.650618 s` (`133,552 KB`) | `5.58x` | — |

**Key takeaway:** Single-block TCG optimizations (`Z1`, `Z2`, `E02-PFC`, `E02-JIT`) failed because straight-line TCG is already `1.24x–1.45x` of native, whereas **`calls` (`16.28x`) and `indirect` (`18.88x`)** cross TB boundaries and force `helper_lookup_tb_ptr` / CPU state flushes. Only **cross-block trace/region compilation** (inlining `bl`/`ret` with a host shadow return stack and polymorphic inline caches for `br xN`) addresses the `16x–19x` gap.

### 9.1 Milestone F1 Reproducible Benchmark & Correctness Gates (`scripts/bench_tier2_f1.py --iters 5`, `-O2`)
- **QEMU `Y` (`fc15fabd...`, 5-iter median):** `int_direct = 0.087397 s`, `indirect = 0.396837 s`, `calls = 0.582389 s`.
- **`tier2_trace_poc.c` (handwritten ceiling, `compile_us = 7.52 µs`, `code_bytes = 435 B`):**
  - `int_direct = 0.064589 s` (`1.35x`), `calls = 0.035527 s` (**`16.39x`**), `indirect = 0.028334 s` (**`14.01x`**).
- **`a64_trace_lifter_poc.c` (automatic AArch64 lifter via `a64_trace_lifter.c`, `compile_us = 16.06 µs`, `code_bytes = 1488 B`):**
  - `int_direct = 0.080851 s` (`1.08x`), `calls = 0.078232 s` (**`7.44x`**).
- **F1.1–F1.5 Verification:**
  - Handwritten performance ceiling: **PASS**.
  - Automatic `calls` throughput fixture: **PASS** (`7.44x`).
  - Automatic indirect dispatch: **PASS** for correctness (`BLR` monomorphic/bimorphic, `BR` 6-target differential vs `QEMU Y`); **NOT IMPLEMENTED** for inline-PIC throughput.
  - Architectural correctness & Sanitizers (`test_a64_trace_lifter.c`, `test_a64_diff_qemu.py` — 10 `SUPPORTED_AND_MATCHED` + 1 `UNSUPPORTED_AND_REJECTED`): **PASS** (`-Wall -Wextra -Werror -fsanitize=undefined,address`).
  - Guest coverage representativeness (F1.6): **`INSUFFICIENT_EVIDENCE`**.
  - Production integration (F2): **DESIGN ONLY / BLOCKED** until F1.6 guest coverage is measured.

---

## 10. Estimated Integration Cost

- **High (multi-week):** Requires a hot-trace profiler in QEMU TCG (`tb_exec_count`), an AArch64-to-CLIF (or direct x86_64 trace) lifter for integer/branch/call/NEON subsets, `CPUARMState` sync on side-exits (`SIGSYS`, faults, `mprotect` invalidation), and a shadow return-address predictor/inline cache.

---

## 11. Risks & Limitations

- Side-exit state synchronization (`NZCV`, `TPIDR_EL0`, PAC bits, `SUD` `ucontext`) on signals/exceptions.
- Self-modifying code / `dyld` lazy-binding / `mprotect` invalidation of multi-block traces.
- Compilation latency of Tier-2 if triggered on cold blocks (must threshold strictly on hot traces).

---

## 12. Decision: **CONDITIONAL GO (C5 Tiered Trace/Region DBT)**

- **NO-GO** for Dynarmic (C2), Berberis/Box64/FEX/Rosetta2/KVM (C8), and further single-block QEMU micro-opts (`Z1`/`Z2`/`Z3`/`E02-PFC`/`E02-JIT`).
- **CONDITIONAL GO** for **C5 (QEMU Tier-1 + Hot-Trace Tier-2 with shadow return stack & polymorphic `br xN` inline cache)**, gated on an isolated synthetic trace-lifter PoC proving `>= 3x` speedup on `calls` + `indirect` before touching `ikernel` or live boot.

---

## 13. Next Implementation Milestones

1. **Milestone F1:** Build an isolated Tier-2 trace-compilation PoC (targeting `bl`/`ret` shadow stack + polymorphic `br xN` inline cache) and benchmark against `QEMU Y` on `arm64_dbt_bench.c` (`calls` + `indirect`).
2. **Milestone F2:** If F1 achieves `>= 3x` on `calls`/`indirect` with low compile overhead, design the `CPUARMState` side-exit & `mprotect`-invalidation contract (`docs/contracts/substrate.md` compliant).
3. **Milestone F3 (parallel low-risk cleanup):** Investigate `/usr/libexec/asd` `namespace 1024 code 0x1: GS` abort loop (`11` aborts/boot) and `gpu-host` `CLOCK_MONOTONIC` pipeline-compile milestones.
