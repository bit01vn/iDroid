<!-- SPDX-License-Identifier: GPL-3.0-or-later -->

# Linux x86_64 Phase E — Critical-Path Evidence & Architectural Decision Gate (E09)

**Date:** 2026-12-31
**Branch / Base:** `linux_amd64` (`fbe286f2`, `50c5d69d`)
**Target:** Cold & Warm full-boot `U <= 60.0 s` on reference config `Y` (`i5-13500`, `CPUQuota=1600%`, `MemoryMax=16G`, NVIDIA Vulkan, private QEMU 10.2 `-O3 -march=native`, `384/80` TB, `128 MiB` surface, `pad-13` registry).

---

## 1. Verified Baseline & Critical-Path Breakdown (`Y`)

| Metric | Cold `S00` Median | Warm `S00` Median | `60 s` Target | Gap |
| --- | ---: | ---: | ---: | ---: |
| `F` (first frame encode) | `19.235 s` | `19.032 s` | `<= 15–17 s` | `-2–4 s` |
| `A` (Home A confirmed) | `83.349 s` | `73.121 s` | `<= 52 s` | `-21–31 s` |
| `B` (Home B confirmed) | `91.915 s` | `76.689 s` | `<= 58 s` | `-19–34 s` |
| `U` (Observer upper bound) | `91.986 s` | `77.150 s` | `<= 60 s` | **`-32.0 s` cold / `-17.2 s` warm** |

### 1.1 `E06` Startup Timeline (`t0 -> F`, `19.413 s` cold in `E06_E03`)
Measured with default-OFF `--boot-milestones` (`CLOCK_MONOTONIC` ns at source):
- `session_start_cmd -> exec_launchd`: `0.061 s -> 0.700 s` (`0.639 s`)
- `fsck_start -> fsck_end`: `1.045 s -> 1.254 s` (`0.209 s`)
- `exec_launchd -> spawn_SpringBoard`: `0.700 s -> 7.129 s` (`6.429 s`)
- `spawn_backboardd -> frame_1_encode`: `7.362 s -> 19.413 s` (`12.051 s`; `P03` shows `177.6 s` cgroup CPU and `15.6 s` throttled in `t0 -> F`, with `backboardd = 2.86 s`, `gpu-host = 0.37 s`, `SpringBoard = 0.06 s`)
- `first_connected_s`: `11.792 s` (panel link retry, non-blocking to guest frame production)

### 1.2 `E03` `SpringBoard` Main-Thread `F -> A` (`65.357 s` in `E06_E03`)
- `SpringBoard` main thread (`P03`): `runtime = 37.88 s` cold (`33.73 s` warm), `runqueue = 6.68 s` cold (`4.41 s` warm), `residual = 15.45 s` cold (`13.87 s` warm).
- `E03` classification (`E06_E03` cold): `majflt = 1` (no swap/disk thrash), `minflt ≈ 45k`, `voluntary_ctxt_switches ≈ 63.8k` (`futex_do_wait` across thousands of short IPC/`ulock_wait2` waits rather than a single long stall).
- `F02_CPU` (`CLOCK_THREAD_CPUTIME_ID` at `150,000` traps checkpoint): `SpringBoard` syscall bodies = `4.906 s` CPU across all threads (`851.08 s` wall); `D04` `other = 4.87%` (`~1.9 s` on main thread).

### 1.3 `E02` QEMU TCG CPU Profile (`D03` / `D04` on `SpringBoard` Main Thread)
- `jit` (translated guest code): `32.51%`
- `qemu` C code: `62.62%`, led by indirect-branch lookup (`helper_lookup_tb_ptr` `16.73%`, `interval_tree_iter_first` `5.65%`, `qht_lookup_custom` `4.74%`, `tb_htable_lookup` `0.92%`, `arm_get_tb_cpu_state` `0.73%`, `curr_cflags` `0.64%`) + `translate_s` (`8.65 s` cold / `7.55 s` warm TSC wall).

---

## 2. E09 Decision Matrix

| Candidate / Direction | Measured Hot Cost | Direct Critical-Path Savings | Indirect Savings (`runqueue`) | Overlap | Complexity | Correctness Risk | Expected Cold `U` | Expected Warm `U` | Status / Confidence |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `Z1` 2-way `CPUJumpCache` | `qht_lookup_custom` `4.74%` | `~0 s` | `~0 s` | — | Low | Low | `94.7 s` | `79.1 s` | **REJECTED** |
| `Z2` `exec_page_cache` | `pageflags_find` | `-0.7%` cold / `+1.4%` warm | `~0 s` | — | Low | Low | `90.9 s` | `78.2 s` | **REJECTED** |
| `Z3` Fixed-VA Hybrid Shared JIT | `translate_s` `8.65 s` SB / `230 s` F→A | Negative (`>100 s`) | Negative | — | High | High | `>100 s` | — | **REJECTED** |
| `Z4` `ikernel` syscall bodies | `4.91 s` (all SB threads) | `< 1.5 s` | `< 1 s` | Overlaps `exec_s` | Medium | Medium | `~90 s` | `~75 s` | **DEFERRED** |
| `E02-PFC` TLS `PageFlagsCache` (`-DIDROID_PAGEFLAGS_CACHE`) | `interval_tree_iter_first` `5.65%` | `-1.11 s` (`-1.20%`) cold `U` / `+0.36 s` (`+0.47%`) warm `U` | `~0 s` | Low | Low | Low (seqlock) | `92.02 s` | `77.26 s` | **REJECTED** (`<3%` gate) |
| `E02-JIT` Inline `tb_jmp_cache` in `GOTO_PTR` | `helper_lookup_tb_ptr` `16.73%` | `~3–5 s` | `~2–4 s` | Overlaps `E02-PFC` | Medium-High | Medium | `~83 s` | `~69 s` | **HYPOTHESIS** |

---

## 3. Architectural Assessment (Options A–F)

Even combining realistic savings from **Option A** (private TCG execution: `PageFlagsCache` + `a64-tb-state-inline` + `GOTO_PTR` fast-path, `~5–8 s` combined), **Option B** (startup dependency trimming, `~2–3 s`), and **Option E** (first-swipe `A->B` settling, `~4 s` cold), the **private QEMU 10.2 TCG** architecture on `i5-13500` (`CPUQuota=1600%`) has an empirical floor around **`~75–78 s` Cold** and **`~64–67 s` Warm** — still above the **`60.0 s` Cold/Warm** gate.

- **Option C / D (Process-local / immutable translation reuse):** Prior `Patch 22` and `Z3` proved that cross-process shared JIT in QEMU 10.2 user-mode incurs relocation, mapping-validation, and cache/lock contention overhead exceeding `translate_s` savings.
- **Option F (Alternative translation backend feasibility):** Reaching `<= 60 s` Cold on `x86_64` without weakening isolation or `CPUQuota=1600%` requires either:
  1. A **higher single-thread & multi-process JIT throughput engine** (e.g., an AOT/cached-binary translator or lower-overhead indirect-branch/register-mapped translator than QEMU 10.2 TCG), **or**
  2. **Reducing background daemon CPU fan-out** (`857 s` cgroup CPU across `210` PIDs) only where XNU/iOS semantics permit without breaking `SpringBoard` dependencies.
