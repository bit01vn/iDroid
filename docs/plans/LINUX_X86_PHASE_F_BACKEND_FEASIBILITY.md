<!-- SPDX-License-Identifier: GPL-3.0-or-later -->

# Linux x86_64 Phase F — Alternative Translation Backend Feasibility & Performance Model

**Date:** 2027-01-01
**Branch / Base:** `linux_amd64` (`6b1cae34`)
**Primary KPI:** Cold & Warm **Home A `<= 60.0 s`** (`Boot 90s Home A` **PASSED** in Phase 47; `B`, `U`, and browser end-to-end are mandatory regression guards; `Full interactive <= 60 s` is a separate stretch goal).

---

## 1. Current Architecture

- **Guest execution:** Unmodified iOS/iPadOS (`iOS 27.2.1` / `24B156`) arm64e user-space processes + static arm64 `ikernel` (`kernel/`, C++20) running under **private QEMU 10.2 `linux-user` TCG** (`-O3 -march=native`, `384 MiB` foreground TB / `80 MiB` background TB, `--syscall-user-dispatch` / `SIGSYS`, `fork()` + COW, shared memory arena).
- **Host graphics & I/O:** `gpu-host` (`reims-vgpu` + `metal2vulkan` -> NVIDIA Vulkan, `128 MiB` surface RAM), `web-panel`, `exec-validation-helper`, `shared-tb-writer`.
- **Resource envelope (`Y`):** Ubuntu native, Intel Core i5-13500 (12 P-cores `0-11`, 8 E-cores `12-19`), NVIDIA Vulkan, `MemoryMax=16G`, `CPUQuota=1600%`, `pad-13` registry, no snapshot/resume.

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
- `t0 -> 14 s`: `97.85 s` cgroup CPU (`7.5x` cores), `6.88 s` throttled.
- `14 s -> F`: `95.98 s` cgroup CPU (`16.0x` cores), `12.86 s` throttled (`ikernel` `1.97 s`, `gpu-host` `0.31 s`).
- `F -> A` (`64.02 s`): `969.42 s` cgroup CPU (`15.1x` cores), **`81.65 s` throttled** (`75%` of total run throttling; `ikernel` `17.60 s`, `gpu-host` `4.46 s`, remaining `~97.7%` is guest daemon + widget execution under QEMU).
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

## 6. Performance Model (`new_time = unaffected_time + accelerated_time / speedup`)

Starting from Cold `Home A = 85.0 s` (target `60.0 s`, gap `25.0 s`):
- **Conservative model** (only `SpringBoard` main thread TCG `36.0 s` + `t0 -> F` guest TCG `18.5 s` = `54.5 s` accelerated; `30.5 s` unaffected waits/host/syscalls):
  - `1.25x`: `30.5 + 54.5 / 1.25 = 74.1 s`
  - `1.50x`: `30.5 + 54.5 / 1.50 = 66.8 s`
  - `2.00x`: `30.5 + 54.5 / 2.00 = 57.75 s` (**`<= 60 s`**)
  - `3.00x`: `30.5 + 54.5 / 3.00 = 48.7 s`
- **System-wide guest scaling model** (worker/IPC waits `~15.4 s` + runqueue `~6.7 s` also scale because all 210 guest PIDs run faster under `CPUQuota=1600%`; `accelerated_time ≈ 78.0 s`, `unaffected_time ≈ 7.0 s`):
  - `1.25x`: `7.0 + 78.0 / 1.25 = 69.4 s`
  - `1.50x`: `7.0 + 78.0 / 1.50 = 59.0 s` (**`<= 60 s`**)
  - `2.00x`: `7.0 + 78.0 / 2.00 = 46.0 s`
  - `3.00x`: `7.0 + 78.0 / 3.00 = 33.0 s`

---

## 7. Required Speedup

- **Required guest-execution speedup over private QEMU 10.2 TCG:** **`~1.5x` (system-wide) to `~1.9–2.0x` (critical-path-only)** to reach Cold `Home A <= 60.0 s` without changing firmware behavior or `CPUQuota=1600%`.
- **Evidence status:** Synthetic benchmark below identifies where that `2x+` speedup is physically available; actual end-to-end iOS speedup remains `INSUFFICIENT_EVIDENCE` until a Tier-2 trace/region lifter PoC is built.

---

## 8. Candidate Selection

**Selected direction: C5 (Tiered DBT: private QEMU `linux-user` Tier-1 + Trace/Region Tier-2 optimizer using Cranelift C4 or custom x86_64 trace JIT), optionally paired with C6/C7 immutable persistent artifacts.**
- Preserves 100% of QEMU's verified `fork`/COW, `SUD`, `SIGSYS`, `mprotect`, and PAC/ARM64e semantics in Tier-1 while targeting hot cross-block traces (`bl`/`ret` + `br xN` indirect dispatch).

---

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

### 9.1 Milestone F1 Tier-2 Trace PoCs (`tests/host/linux_x86/`)
- **`tier2_trace_poc.c` (register-allocated x86_64 trace emitter, `compile_us=7.17 µs`, `code_bytes=435`):**
  - `int_direct`: `0.067614 s` (`1.36x` vs QEMU `Y`)
  - `calls` (`bl`/`ret` inlined): **`0.035329 s`** (**`16.61x` vs QEMU `Y` `0.586770 s`**)
  - `indirect` (4-entry PIC): **`0.028716 s`** (**`14.14x` vs QEMU `Y` `0.405965 s`**)
- **`a64_trace_lifter_poc.c` (automatic AArch64 32-bit opcode decoder -> cross-block `BL`/`RET` trace lifter, `compile_us=14.48 µs`, `code_bytes=1437`, unoptimized `GuestState` load/store):**
  - `int_direct`: `0.081678 s` (`1.13x` vs QEMU `Y`)
  - `calls` (`bl`/`ret` auto-inlined): **`0.075728 s`** (**`7.75x` vs QEMU `Y` `0.586770 s`**), bit-exact `sink` verified (`A64_LIFTER_OK`).
- **Milestone F1 Gate (`>= 3x` on `calls`/`indirect`):** **PASSED** (`7.75x–16.61x`).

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
