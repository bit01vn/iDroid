<!-- SPDX-License-Identifier: GPL-3.0-or-later -->
# Linux x86 Shared Translation Architecture (Track A)

## 1. Root-Cause Analysis: Why `async` + `Patch 22` (`copy-goto-tb`) Lost to `private`

Empirical comparison on 16 GiB / 16 cores (`CPUQuota=1600%`):
- **`private` baseline:** `first_frame_s = 19.3s`, Home A `86s`.
- **`async` + `Patch 22` (`--mode async --async-fallback-mode 2 --async-fd-ownership`):**
  - Cold: `first_connected_s = 16.79s`, `first_frame_s = 58.93s`, Home `>180s`, `writer.stored = 106,584`, `cpu_throttled_usec = 51.85s`.
  - Warm: `first_connected_s = 26.05s`, `first_frame_s = 72.20s`, Home `>180s`, `writer.stored = 43,145`, `shared_core.tb = 612,032,512 bytes`, `cpu_throttled_usec = 94.76s`.

Exact technical causes observed in `tools/linux_x86/patches/qemu-10.2-shared-tb-{experimental,async,private-chaining,copy-goto-tb}.patch` and `tools/linux_x86/shared_tb/store.c`:

1. **`idroid_portable_tb` + `CF_PCREL` codegen penalty:**
   - Even though `copy-goto-tb.patch` clears `CF_NO_GOTO_TB | CF_NO_GOTO_PTR` in `cpu-exec-common.c`, `CF_PCREL` remains active for shared/precache TBs (`idroid_can_chain_indirect_private()` is false).
   - `tcg_out_branch()` in `tcg/i386/tcg-target.c.inc` still forces indirect calls via `TCG_REG_R10` (`idroid_tb_has_helper = true`), and `tcg_out_exit_tb()` emits a `movq` immediate (`exit_imm_offset[0..1]`) for every exit.
   - `cpu_tb_exec()` in `cpu-exec.c` still returns `NULL` when `idroid_portable_tb && (ret & ~TB_EXIT_MASK) == 0`, inhibiting `tb_add_jump()` chaining on `0`-exit paths.
2. **Per-TB `tb_gen_code()` + `idroid_pre_map_tb()` overhead on every miss (even warm):**
   - Every local `qht` miss enters `tb_gen_code()` -> `idroid_preload_tb()` -> `idroid_pre_map_tb()`.
   - `idroid_pre_map_tb()` computes CPU/content-ID digests (`IDPRE009`/`IDCRE009`), probes the `612 MiB` `shared_core.tb` store, `memcmp`s the payload, `memcpy`s `code_size + search_size` into `generated`, patches `exit_imm_offset[0..1]`, and calls `tb_reset_jump()` for `jmp_reset_offset[0..1]`.
3. **Writer IPC & `store.c` contention driving cgroup throttling:**
   - On cold boot (`106,584` stored) and warm boot (`43,145` stored), TBs are checksummed, packed into `4096`-byte buffers, and sent to `writer_daemon.c` -> `store.c` (`flock` + `write_all` + `ftruncate`).
   - Across 200+ QEMU processes, this extra CPU + lock/IPC contention saturated `CPUQuota=1600%`, causing `cpu_throttled_usec = 94.76s` on warm boot—making warm boot *slower* than cold (`72.20s` vs `58.93s`).

## 2. E01 Upper Bound (SUPERSEDED / INSUFFICIENT_EVIDENCE)

- **`D03` cold `SpringBoard` (`F->A = 64.12s`):**
  - `1,238,496` translations, `translate_s = 8.649s` (`13.4%` of `SpringBoard` F->A), `exec_s = 28.280s` (`43.9%`).
- **`C01` system-wide:** `210` PIDs, `857.08s` total cgroup CPU in `[F, A]`.
- **`D03/cold/session/tcg-diagnostics/`:**
  - Strict `[F, A]` (`64.120 s`): `192` PIDs, `22,980,608` translations, `230.074 s` summed `translation_batch` elapsed (`g_get_monotonic_time()`, not thread CPU).
  - Full session (historical): `531` files, `265` PIDs, `37,058,560` translations, `356.377 s` summed elapsed. Dividing full-session `356.377 s` by `[F, A]` `857.08 s` (`~41.6%`) was an **INVALID** mismatched-window ratio.

**Upper bound:** Eliminating translation CPU saves at most **8.65s** on `SpringBoard` F->A directly; cross-process duplication percentage and `80–90%` system-wide savings remain **UNPROVEN HYPOTHESIS (`INSUFFICIENT_EVIDENCE`)** because `D03` batch logs lack PC/mapping identity.

## 3. Architecture Comparison Matrix (A–F)

| Arch | Mechanism | Native Chaining (`GOTO_TB`/`GOTO_PTR`) | Warm Lookup Cost | ASLR / Guest-Base Compatibility | Risk / Complexity | Expected Savings |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **A. Immutable code template** | Share read-only host code; no per-process patching | No (`CF_NO_GOTO_TB` / indirect) | Medium (`idroid_pre_map_tb` + `memcmp`) | High (PCREL) | Low | Negative (`exec_s` regression > `translate_s` savings) |
| **B. Shared cache + local relocation** (`Patch 22`) | Copy host code to local buffer; patch `exit_imm_offset` & `jmp_reset_offset` | Partial (still `CF_PCREL` + `R10` helpers) | High (`memcpy` + `memcmp` + `tb_reset_jump` + writer IPC) | High | Medium | Negative (`58.9s`–`72.2s` vs `19.3s` private) |
| **C. Serialized IR + local codegen** | Cache TCG ops/IR; run backend register alloc & emit locally | Yes (full native) | High (backend emit + `tb_gen_code` still runs) | High | High | Low (~30–40% of `translate_s`, ~3s `SpringBoard`) |
| **D. Bounded hotspot pretranslation** | Pretranslate only top-N hot TBs at boot | Yes (if private) | Low | High | Medium | Low (hotspots are small; 37M TBs are long-tail) |
| **E. Fixed-VA shared translation** | Pin `dyld_shared_cache` at fixed guest VA & host `guest_base`; share mmap'd JIT code + `qht` | **Yes (full native, zero `CF_PCREL`)** | **Zero** (direct `qht` hit or pre-linked `GOTO_TB`) | Requires fixed `dyld_shared_cache` VA | High | **High** (~80–90% of `356s` `translate_s`, zero `exec_s` regression) |
| **F. Hybrid shared/private** | **Arch E for `dyld_shared_cache` only + `private` for main binary/JIT/anon** | **Yes (full native in both)** | **Zero** for shared cache; normal `private` elsewhere | **High** (only `dyld_shared_cache` needs fixed VA) | Medium-High | **Highest** (captures ~80–90% of `356s` `translate_s` with minimal ASLR risk) |

## 4. Recommended Z3 Prototype: Architecture F (Hybrid Fixed-VA `dyld_shared_cache` + Private Fallback)

- **Design:**
  1. Pin `dyld_shared_cache` to a deterministic guest VA and deterministic `guest_base` in `ikernel` / QEMU (`linux-user`), eliminating `CF_PCREL` and `idroid_portable_tb` completely.
  2. Map a single shared `memfd`/file-backed `code_gen_buffer` + `qht` (or read-only snapshot) for `dyld_shared_cache` TBs, using standard native `GOTO_TB`/`GOTO_PTR` chaining.
  3. Route all non-`dyld_shared_cache` code (main executables, `anon`/JIT pages) to standard `private` TCG translation.
- **Exact files to touch:**
  - `tools/linux_x86/patches/qemu-10.2-shared-tb-experimental.patch` (replace `idroid_portable_tb` / `CF_PCREL` path with `dyld_shared_cache` fixed-VA range check)
  - `accel/tcg/translate-all.c` & `accel/tcg/cpu-exec.c` (fast-path `dyld_shared_cache` `qht` lookup; private fallback otherwise)
  - `tools/linux_x86/shared_tb/store.c` (optional: offline/pre-warmed `dyld_shared_cache` JIT image instead of live `flock`+IPC)
- **Risk:** Medium-High — requires `dyld_shared_cache` guest VA + `guest_base` determinism across processes and clean invalidation on `munmap`/`mprotect` (though `dyld_shared_cache` text is immutable).
- **Expected savings:** Eliminates ~80–90% of `356.38s` system-wide `translate_s` (~285–320s cgroup CPU) and ~7–8s on `SpringBoard` F->A with **zero** `exec_s` regression.

## 5. Z3 RCA & Outcome (2026-12-31 — REJECTED for Throughput, Default-OFF)

- **Correctness fixes applied (`tools/linux_x86/patches/qemu-10.2-hybrid-shared-jit.patch`):**
  - Added `encode_search()` + `search_size` commit, `get_page_addr_code()` / `PAGE_EXEC` / `!(PAGE_WRITE_ORG)` checks before `idroid_hybrid_tb_lookup()`, `(image_id, image_offset)` file-mapping identity verification via `idroid_lookup_file_mapping()`, per-process `mprotect`/`munmap` taint bitmap, `PTHREAD_MUTEX_ROBUST` lock, `guest_base` mismatch guard, and atomic commit-on-success.
  - Regression suite (`tests/host/linux_x86/test_qemu_hybrid_shared_jit.py`): **5/5 PASS** (`0.363 s`).
- **Live Gate Results (`qemu-z3-fixed`):**
  - Fixed `fsck` (`pid 2`) `0x180600d48` spin and reached first frame (`21.85–22.87 s`, `0` sheds, `trans=50,000`, `hits=102,971`).
  - Failed Gate 5 (Home A): timed out at `>100–120 s` (vs `Y` `83.3 s` cold) even after removing `tb_add_jump()` global lock and hot-path atomic `shared_hits`/`shared_misses` counters.
- **Conclusion:** **REJECTED** for 60s boot target (kept default-OFF). Hypotheses for the regression (cross-process `tb_gen_code` mutex contention, per-lookup mapping validation, and `48 MiB` shared hash table L3 thrashing) were not isolated by standalone contention/L3 counters, as live Gate 5 already established `Z3` cannot beat `Y`.
