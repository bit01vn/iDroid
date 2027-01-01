# iDroid Linux `x86_64` Port — Progress & Handoff

## RUNTIME DEPLOYMENT & USER-PATH RECOVERY VERIFIED (2027-01-01)

- **Base HEAD:** `39eb4ab6` (plus SOLID runtime preflight/sync/registry protection commit).
- **Actual Deployed Runtime (`~/.local/share/idroid-x86/runtime/`):**
  - `bin/ikernel`: `b13fda4b3f96a921406288346681b4e149e4a95d70bf1578271a125a1497059f` (synced from `build/linux-arm64/ikernel`)
  - `bin/fwprep`: `a38ed9efee86a021c4caf833b0bd0b494d40657a8f04ff20edcbfc4c2d5cd044` (synced from `build/linux-x86_64/fwprep`)
  - `bin/qemu-aarch64`: `fc15fabd587d2c9a62f6048c7683cc5187a2c05fdb089add73a8d9238477f080` (synced from QEMU Y `build/host-kernel-tools/qemu-native-o3-build/qemu-aarch64`)
  - `bin/gpu-host` (PRESERVED): `c1a117b0460c0f7166992889192328a0ccdf8aa4d68f4098365e6a9ae12d0372`
  - `lib/libreims_vgpu.so` (PRESERVED): `62f091a7cb38fbe441044d4d1732cb6ba2a9941785489f39eda21049cf5179c4`
- **Registry (`~/idroid-ipad/root/System/Library/Caches/idroid/`):**
  - Source & effective version: `pad-13` (`unserved_display_pipe=false`, `ext-display-subsystem` absent).
  - Rollback backups:
    - Runtime binaries: `~/.local/share/idroid-x86/runtime/backups/sync-20270101-125500/`
    - Registry (`pad-12`): `~/.local/share/idroid-x86/runtime/backups/registry-pad12-20270101/`
- **Permanent Regression Prevention:**
  - Added SOLID preflight & transactional sync under `tools/linux_x86/{domain,application,infrastructure}/` and `tools/linux_x86/runtime_preflight_cli.py`, integrated into `scripts/idroid-x86`, `scripts/idroid-x86-ikernel`, and `tools/linux_x86/linux_session.py` (emits `runtime-manifest.json` per boot, refuses stale binaries/registries, preserves `gpu-host` by default on `install-runtime`).
- **Normal User Launch Path Verification (`./scripts/idroid-x86 session start --root ~/idroid-ipad/root --gpu --translation-cache-mib 384 --surface-ram 128`, `IDROID_QEMU_BG_TB_MIB=80`):**
  - `runtime-manifest.json` confirmed `overall_valid=true`, `gpu_host_preserved=true`, `pad-13`, `NVIDIA Vulkan ICD`, `host-network` + `host-audio` alive.
  - `F_encode=17.549 s`, `Home A=77.060 s`, `Home B=86.077 s` (`b_confirmed`, distance `0.47`), `ChronodWidgetExtensionWatchdog=0`, `shed=0`, `gpu_device_lost=0`.
- **2 Independent Cold/Warm Acceptance Pairs (Installed Runtime, `--full-host-services`, `--refresh-registry`, `--observe-home`, `--soak-after-b`, `CPUQuota=1600%`, `MemoryMax=16G`):**
  - Pair 1 (`/tmp/idroid-user-accept-1`): Cold `F_poll=18.974 s`, `A=73.507 s`, `B=77.958 s`, `U=78.207 s`; Warm `F_poll=18.942 s`, `A=71.803 s`, `B=76.184 s`, `U=76.763 s`.
  - Pair 2 (`/tmp/idroid-user-accept-2`): Cold `F_poll=18.952 s`, `A=71.991 s`, `B=76.630 s`, `U=77.013 s`; Warm `F_poll=19.981 s`, `A=72.079 s`, `B=76.062 s`, `U=76.782 s`.
- **Verdict Breakdown:**
  - `TIMING_RECOVERED`: **PASS** (Cold F ~19s <=22s, Warm F ~19-20s <=21s, Cold A ~72-73.5s <=90s, Warm A ~71.8-72.1s <=80s).
  - `MEMORY_RECOVERED`: **PASS** (jetsam shed 34–51, `oom=0`, `oom_kill=0`).
  - `DEPLOYMENT_VERIFIED`: **PASS** (`runtime-manifest.json` + SHA256s + `pad-13`).
  - `WATCHDOG_NON_REGRESSION`: **PASS** (`ChronodWidgetExtensionWatchdog=1` per run in accept-1/2, `0` in normal boot; `healthy=unknown` preserved in `report_boot60.py`).
  - `FULL_SERVICE_VERIFIED`: **PARTIAL** (`host-network` and `host-audio` alive before stop; functional audio/network/Settings not exercised by automated script).
  - `VISUAL_ACCEPTANCE`: **PASS** (`a/b-confirmed` distance ~0.47, `gpu_device_lost=0`).

## URGENT PERFORMANCE REGRESSION — RESOLVED (2027-01-01)

- **Regression:** Cold first frame jumped `+29.58 s` (`20.595 s -> 50.171 s`), Home A jumped `+34.35 s` (`85.604 s -> 119.956 s`), `memory.events.max` jumped `0 -> 1449..2532` (16.000 GiB), and visual flicker/blur appeared from logo to Home.
- **Root Causes (verified by controlled bisection):**
  1. **+30s first frame & flicker/blur:** `S6` ran with stale `~/.local/share/idroid-x86/runtime/bin/fwprep` (Dec 28, `4f7ad767...`), which returned `exit 0, output_bytes=0` and left `registry.version=pad-12` with `unserved_display_pipe=true` in the overlay, whereas `Y07` used `build/linux-x86_64/fwprep` (Dec 31, `pad-13`, `unserved_display_pipe=false`). Additionally, `scripts/validate_async_ui.py:refresh_registry_overlay` did not fail when `unserved_display_pipe.merged_after` remained `True` (fixed in `0eb7dd79`, RED->GREEN `41 tests OK, 4 skipped`).
  2. **16 GiB memory ceiling (`memory.events.max=1449..2532`):** `S6` ran with older `~/.local/share/idroid-x86/runtime/bin/ikernel` (Dec 28, `d4933236...`, jetsam shed at level 20) instead of `build/linux-arm64/ikernel` (Dec 31, `b13fda4b...`, jetsam shed at levels 11/5). Swapping to `build/linux-arm64/ikernel` restored `memory.events.max=0` (`15.29–15.44 GiB`).
  3. **Side finding (`gpu-host`):** `build/gpu-fresh-locked-20261229/host/bin/gpu-host` (`8eded485...`) produced black wallpaper and glyph noise in `idroid-bisect-pad13`; `~/.local/share/idroid-x86/runtime/bin/gpu-host` (`c1a117b0...`) renders cleanly.
- **Recovered Baseline (2 independent cold/warm pairs, QEMU Y `fc15fabd`, `build/linux-arm64/ikernel`, `runtime/bin/gpu-host`, `build/linux-x86_64/fwprep` `pad-13`, `--gpu-host-any-core`, `CPUQuota=1600%`, `MemoryMax=16G`, TB 384/80, Surface 128):**
  - **Run 1 (`/tmp/idroid-recover-1`):**
    - Cold: `F_encode=20.892 s`, `F_poll=21.824 s`, `Home A=87.690 s`, `F->A=66.798 s`, `Home B=96.036 s`, `U=96.482 s`, `peak=15.312 GiB`, `memory.events.max=0`, `oom=0`, `oom_kill=0`, `exits=(0,0,0)`.
    - Warm: `F_encode=19.874 s`, `F_poll=20.853 s`, `Home A=75.806 s`, `F->A=55.932 s`, `Home B=80.127 s`, `U=80.189 s`, `peak=15.438 GiB`, `memory.events.max=0`, `oom=0`, `oom_kill=0`, `exits=(0,0,0)`.
  - **Run 2 (`/tmp/idroid-recover-2`):**
    - Cold: `F_encode=20.396 s`, `F_poll=20.839 s`, `Home A=86.285 s`, `F->A=65.889 s`, `Home B=94.350 s`, `U=94.760 s`, `peak=15.286 GiB`, `memory.events.max=0`, `oom=0`, `oom_kill=0`, `exits=(0,0,0)`.
    - Warm: `F_encode=19.597 s`, `F_poll=19.832 s`, `Home A=74.460 s`, `F->A=54.863 s`, `Home B=78.131 s`, `U=78.732 s`, `peak=15.286 GiB`, `memory.events.max=0`, `oom=0`, `oom_kill=0`, `exits=(0,0,0)`.
- **Decision:** Baseline recovered within all recovery gates (Cold F 19–22 s, Warm F 18–21 s, Cold A <=90 s, Warm A <=80 s, `memory.events.max=0`). Safe to resume Boot 60s work after syncing `~/.local/share/idroid-x86/runtime/bin/{ikernel,fwprep}` if scripts invoke them directly.

## Current Status (2027-01-01 — SUPERSEDED by Root Cause & Recovery sections above)

> **SUPERSEDED:** The attribution below blaming the entire delay on `16 GiB` memory pressure was superseded by controlled bisection: registry `pad-12` / unserved display pipe (`ext-display-subsystem`) caused the `+30 s` first-frame regression and flicker/blur, while old `ikernel` (`d4933236...`) caused the `16 GiB` memory ceiling (`memory.events.max > 0`). Benchmark recovery did not automatically mean persistent user runtime deployment was complete; see the top section for verified user-path deployment.

- **Base / Session Commits:** `51286e7b` (Group 1 A64 lifter & diff tests), `d5b22e50` (Group 3 PIC fixtures), `6e7d8ee5` (Group 5 F1.6 profiler & overhead screen), `8810236a` (Group 4 QEMU postfork reset patch & fixtures), `9b9c98b0` (Group 2 Boot60/Boot90/browser identity validation fix), `947517f0` (GPU startup monotonic milestones, default OFF).
- **Working Tree:** `docs/plans/LINUX_X86_REVIEW_VI.md` left untracked (pre-existing doc, ownership unverified).
- **Current Baseline (QEMU Y `fc15fabd`, `CPUQuota=1600%`, `MemoryMax=16G`, TB 384/80, Surface 128, pad-13):**
  - Historical S00: Cold F/A/B/U `19.235 / 83.349 / 91.915 / 91.986 s`; Warm `19.032 / 73.121 / 76.689 / 77.150 s`. Historical Y07 Cold: `F_encode=20.595 s`, `Home A=85.604 s`, peak `15.72 GiB`, `memory.events.max=0`.
  - Fresh live Y control (`/tmp/idroid-s6-y-control`, `--full-host-services`): Cold `F=50.922 s`, `Home A=119.811 s`, `Home B=123.419 s`, `U=124.090 s`, `A->B=3.608 s`, `peak=16.000 GiB`, `memory.events.max=2532`, `exits=(0,0,0)`; Warm `F=50.897 s`, `Home A=116.323 s`, `Home B=120.511 s`, `U=121.193 s`, `A->B=4.188 s`, `peak=16.000 GiB`, `memory.events.max=1893`, `exits=(0,0,0)`.
  - Fresh Y07-matched cold (`/tmp/idroid-s6-y-match`, no `--full-host-services`): `F=50.909 s`, `Home A=119.956 s`, `Home B=125.614 s`, `U=126.348 s`, `A->B=5.658 s`, `peak=16.000 GiB`, `memory.events.max=1449`, `exits=(0,0,0)`.
  - **Deviation RCA:** Both fresh runs hit the `16 GiB` cgroup ceiling (`memory.events.max > 0`), causing kernel memory reclaim/swap thrashing that delays first frame (`50.9 s` vs `20.6 s`) and Home A (`120.0 s` vs `85.6 s`). No S7 candidate was run against this >5%-deviated baseline.
- **Gates:** `G0 PARTIAL`, `G1 PASS` (tested subset), `G2 PARTIAL / research-only`, `G3 INSUFFICIENT_EVIDENCE`, `G4 INSUFFICIENT_EVIDENCE`, `G5 DESIGN_ONLY`. **F2 IMPLEMENTATION NO-GO.**
- **Verified Results:**
  - Boot60/Boot90/browser/audit: `42 tests OK` (`test_report_boot60.py`, `test_report_boot90.py`, `test_report_boot60_browser.py`, `test_audit_boot60_windows.py`); fixed `first`/`confirmed` `stream`/`generation`/`revision`/same-revision timestamp contradiction false positives and added `--mode home-a`.
  - Full scripts suite: `497 tests OK, 5 skipped` (`PYTHONPATH=.:scripts python3 -m unittest discover -s scripts -p 'test_*.py'`).
  - A64 lifter & differential: `TEST_A64_TRACE_LIFTER_ALL_PASS` (GCC ASan/UBSan, `detect_leaks=0`), `test_a64_diff_qemu.py` (`1 test OK`), `test_indirect_pic_auto.py` + `test_indirect_pic_fused.py` (`2 tests OK`).
  - F1.6 profiler overhead verdict: **STOP** current QEMU plugin sampling (`+6.92%..+14.26%` process-wall overhead, dominated by per-TB inline decrement + conditional check in `f1_6_sampled_profile.c`).
  - Translation substrate: 3 pre-existing baseline QEMU `linux-user` failures (`translated_shared_clone_test.c` with/without `--sigchld`, `translated_private_files_test.c`) identical on Y and repaired QEMU.
- **Blockers:**
  1. Live boot hits `MemoryMax=16G` (`memory.events.max=1449..2532`), inflating `F` and `Home A` by ~30–34 s vs historical Y07.
  2. `build/linux-gpu/host/lib/libreims_vgpu.so` ABI (`RvgGraphicsDeviceConfig`) mismatches `build/gpu-patches/reims-vgpu` headers (`status 1` on `rvg_graphics_device_create`), blocking `IDROID_GPU_STARTUP_TRACE=1` live boot until `libreims_vgpu_c.so` is rebuilt from `build/gpu-patches/reims-vgpu`.
- **Next Action:** Rebuild `libreims_vgpu_c.so` from `build/gpu-patches/reims-vgpu` so `gpu-host --trace-startup` runs cleanly, and diagnose why current guest/host working set crosses `16 GiB` (vs Y07's `15.72 GiB`) before screening an S7 startup optimization.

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


## 2027-01-01 — Phase F review checkpoint (current working tree)

**Quyết định hiện tại:** C5 tiếp tục ở mức nghiên cứu; chưa cho phép tích hợp F2.
Không có phép đo boot live mới hoặc bằng chứng đạt Home A ≤60 s trong phiên này.
Các checkpoint bên dưới giữ nguyên làm lịch sử; nhãn PASS cũ chỉ áp dụng cho
bộ fixture và cấu hình của chính checkpoint đó.

1. **Identity:** `linux_amd64`, base HEAD `d28139a038beb6af4ef1da5168daa2f85506596e`,
   cộng working tree chưa commit. `docs/plans/LINUX_X86_REVIEW_VI.md` đã có sẵn,
   chưa được theo dõi lúc bắt đầu và được giữ nguyên. Harness: Codex; exact lead
   model unknown; bảy tác nhân phụ thực tế dùng `gpt-6-luna`, tối đa ba chạy đồng
   thời. Không commit/push/publish, không đổi runtime sản phẩm.
2. **Baseline:** hash QEMU Y được kiểm tra lại:
   `fc15fabd587d2c9a62f6048c7683cc5187a2c05fdb089add73a8d9238477f080`.
   CPU i5-13500 khớp; metadata source xác nhận `iPad14,1`, `27.2.1` /
   `24B156`; phiên runtime STOPPED. S00 vẫn là bằng chứng lịch sử:
   cold F/A/B/U `19.235/83.349/91.915/91.986 s`; warm
   `19.032/73.121/76.689/77.150 s`. Không coi quota/RAM/GPU của S00 là cấu hình
   đang hiệu lực cho benchmark host tổng hợp.
3. **Hoàn tất:** sửa BLR X30, vai trò XZR/SP theo toán hạng, guard RET theo LR
   thực và runtime PC/exit tag, từ chối pair overlap không an toàn; mở rộng
   differential, prototype indirect guard/PIC cô lập, báo cáo KPI riêng, replay
   mẫu số CPU và thiết kế F2. Xem [correctness](LINUX_X86_PHASE_F_CORRECTNESS.md),
   [coverage](LINUX_X86_PHASE_F_GUEST_COVERAGE.md),
   [performance model](LINUX_X86_PHASE_F_PERFORMANCE_MODEL.md),
   [F2](LINUX_X86_PHASE_F2_INTEGRATION.md) và
   [GPU/stability](LINUX_X86_PHASE_F_GPU_STABILITY.md).
4. **Còn thiếu / BLOCKED:** GPU ban đầu bị sandbox che khuất; preflight
   ngoài sandbox xác nhận GTX 1660 Ti, driver `595.112.13`, `nvidia-smi` trả 0.
   Không thay GPU hoặc dùng software Vulkan. QEMU plugin đã tái hiện
   `plugins/core.c:292` với fork + parent thread + child pthread; Y qua cùng fixture.
   Profiler inline +15.48%, lấy mẫu target/100 +18.41%, đều trượt ngưỡng 3%. F1.6 chưa có dữ liệu live, cửa sổ F/A/B,
   mapping host TID, coverage critical path, trace reuse hoặc invalidation đầy đủ.
5. **Giới hạn correctness:** PoC chỉ có Z, không phải NZCV/FP/SIMD và cơ chế
   phục hồi signal/fault đầy đủ của QEMU. Oracle giữ x16/x17 làm scratch;
   so terminal state với pointer normalization có mô tả. ASan/UBSan không chứng
   minh leak sạch; LeakSanitizer tắt do giới hạn môi trường. Các lỗi đã sửa
   không phải nguyên nhân boot Y vì lifter chưa được dùng trong runtime.
6. **Benchmark đã xác minh:** năm lượt xen kẽ, single-process, GCC `-O2`,
   ngoài scope boot: QEMU calls median `0.575576 s`; auto trước sửa
   `0.084917 s`, sau sửa `0.080963 s` (`7.11x` so Y). Code `1488 → 1799 B`;
   compile+RX median sau sửa `17.76 us`. Lượt đầu sau sửa chậm hơn 3.34%,
   lượt cuối nhanh hơn 4.66%; không quy biến động đó cho guard hoặc kết luận
   latency compile cải thiện. Cả hai raw report được giữ lại.
   Số liệu này không phải tăng tốc boot. Chi tiết indirect/profiler và gate G2
   được chốt trong phần kết quả cuối của checkpoint bên dưới.
7. **Measurement:** Home A, A→B, B, U, browser receipt, service liveness và health
   được báo riêng; `pass` server vẫn giữ U≤60 s và kiểm tra toàn phiên cũ.
   Browser CLI yêu cầu cả health và dịch vụ. Không biến unknown thành PASS.
   Y07 cold raw F→A `65.008393270 s`, phủ `64.018711994 s` (98.478%),
   CPU `969.423154 s`; t0→14 s phủ `13.002650297 s` và CPU `97.851728 s`.
   `64.02 s` là phần có mẫu; `65.009 s` là hiệu hai số F/A đã làm tròn.
   `7.5255` CPU trên giây có mẫu khác `6.9894` CPU trên giây toàn cửa sổ 14 s.
8. **Gates:** G0 PARTIAL (hash/artifact được kiểm tra, live control chưa lặp lại);
   G1 chỉ PASS trong tập hỗ trợ được thử; G2 chưa được coi PASS tổng quát từ calls;
   G3/G4 INSUFFICIENT_EVIDENCE; G5 DESIGN_ONLY. Không có Boot60 acceptance.
9. **Reproduction / artifacts:** lệnh chính ở dưới và trong các tài liệu liên kết.
   Manifest, source/binary hashes, raw benchmark output, red regressions và replay
   nằm trong ignored `build/phase-f-session/`; profiler trong `build/phase-f1.6/`.
10. **Bước tiếp theo:** hoàn tất đường đo động có overhead và độ phủ được xác minh,
    giải quyết fork/thread và overhead profiler trước live, giữ Y làm đối chứng; chỉ
    dùng E trên đường găng và chi phí thực để chọn mốc 80/75/70/65/60 s.

```sh
python3 -m unittest discover -s scripts -p 'test_*boot60*.py'
python3 scripts/test_collect_cgroup_process_cpu.py
ASAN_OPTIONS=detect_leaks=0 python3 tests/host/linux_x86/test_a64_diff_qemu.py
python3 scripts/bench_tier2_f1.py --iters 5 \
  --out-dir build/phase-f-session/after --json-out build/phase-f-session/f1-benchmark.json
python3 scripts/audit_boot60_windows.py /tmp/ewidgets-eaddwnge/Y07/cold \
  --output build/phase-f-session/y07-windows.json
python3 -m unittest discover -s scripts -p 'test_analyze_f1_6_tb_profile.py'
```

### Kết quả chốt và trạng thái nghiệm thu

- **Verification PASS:** GCC/Clang strict unit binaries; GCC và Clang ASan+UBSan
  (LeakSanitizer tắt; Clang function metadata check không áp dụng tại biên JIT);
  15 fixture differential (14 supported matched, 1 unsupported rejected); PIC
  Clang sanitizer smoke; 75 test Boot60, 18 collector, 10 analyzer profiler.
  Toàn bộ `scripts/test_*.py`: 478 test, OK với 5 skip khi chạy ngoài sandbox.
  Lượt restricted trước đó có 25 socket PermissionError, không được tính PASS;
  log cả hai lượt được giữ lại. `git diff --check` sạch.
- **G2 FAIL cho screen PIC tổng quát hiện tại:** final interleaved 1M iterations ×
  5 repeats, capacity cố định 4: 1/2/4/6/16 đích đạt
  `3.95x / 3.26x / 2.13x / 2.69x / 4.09x` so QEMU Y. Bốn đích gần như all-hit
  vẫn trượt 3x; 16 đích có khoảng 75% fallback decoder. Không dùng kết quả đó
  thay thế throughput trace tổng quát. Lượt grouped và provisional được giữ
  trong `build/phase-f-session/indirect/`, không chọn theo tốc độ.
- **F1.6 diagnostic:** inline counters đếm đúng hai TB được nối trực tiếp,
  mỗi TB 9.999 lần trong fixture sạch. Cùng fixture fork/thread qua trên Y,
  nhưng binary bật plugin tái hiện assertion `plugins/core.c:292` và child status
  `0x86`. Runner trả 2 để báo gate failure. Kết quả root chạy lại trên module
  cuối ở `build/phase-f-session/final-profiler-fixture/`.
- **Overhead FAIL:** ba cặp synthetic, không plugin `1.4570 s`, inline counters
  `1.6826 s` (+15.48%), lấy mẫu target/100 `1.7253 s` (+18.41%); ngưỡng 3%.
  Bản callback đầu +108.5% chỉ là lịch sử. Không có số liệu guest live.
- **KPI không thay đổi:** S00 Home A cold/warm vẫn là `83.349/73.121 s` lịch sử,
  chưa đạt 60 s. Không có đo live mới cho B/U/browser/audio/network/Settings/Files
  hoặc health/soak; không coi các synthetic test là nghiệm thu các phần đó.
- **Quyết định:** **NO-GO tích hợp F2 với implementation hiện tại.** C5 chỉ tiếp
  tục nghiên cứu có điều kiện, với giả thuyết mới về dispatch/side-exit và đường
  profiler không lỗi, overhead đủ thấp. G3/G4 INSUFFICIENT_EVIDENCE; G5 DESIGN_ONLY.
  GPU thật khả dụng ngoài sandbox; không lấy giới hạn sandbox làm lỗi driver.

Lệnh bổ sung (fixture trả 2 khi tái hiện lỗi plugin là kết quả dự kiến):

```sh
python3 -m unittest discover -s scripts -p 'test_*.py'
python3 tests/host/linux_x86/test_indirect_pic_auto.py
python3 tests/host/linux_x86/bench_indirect_pic_auto.py \
  --iters 1000000 --repeats 5 --targets 1,2,4,6,16 --capacities 1,2,4,6 \
  --json-out build/phase-f-session/indirect/report.json
scripts/build_f1_6_profiler.sh
python3 scripts/test_qemu_f1_6_plugin_fixture.py \
  --out build/phase-f-session/final-profiler-fixture
```

### Historical checkpoint evidence (superseded where noted above)

**Tiếp theo — [Review pha 47 và kế hoạch boot toàn phiên ≤60 giây](LINUX_X86_BOOT_60S.md).**
Bắt đầu từ S00 với Y private 384/80. T11 ghi nhận median đến khi observer xác nhận
trang B là 95,292 s cold và 78,632 s warm. Chưa lượt nào đạt 60 s. T11 tắt
host audio/network và chưa đo hiển thị trên trình duyệt. Xem mục 2 của kế hoạch
mới về sai số đếm jetsam và abort. [Kế hoạch 90 giây](LINUX_X86_BOOT_90S.md)
giữ bằng chứng lịch sử, gồm Cold B và smoke UI trên Y còn mở.

> **Adjusted KPIs (Current):**
> - **KPI 1 — Primary Boot Performance (Home A):** Boot 90s Home A **PASSED** in Phase 47 (`83.349 s` Cold, `73.121 s` Warm on S00 `Y`). Current target: Cold & Warm **Home A <= 60 s** (`80s -> 75s -> 70s -> 65s -> 60s`), `IN_PROGRESS`.
> - **KPI 2 — Interactive Readiness (`A -> B`):** Measured separately (target `<= 3 s` if feasible).
> - **KPI 3 — Full Session (`B`, `U`, browser):** Retained as mandatory regression guards; full interactive `<= 60 s` is a separate stretch goal.

## 2027-01-01 — F1.1–F1.6 Correctness, Differential Testing, Reproducible Benchmark & C01 Coverage Fix

- **Branch / Base:** `linux_amd64` (`a0be8139`).
- **F1.1 & F1.2 (`tests/host/linux_x86/a64_trace_lifter.{h,c}`, `test_a64_trace_lifter.c`, `a64_trace_lifter_poc.c`) — PASS:**
  - Fixed architectural `BL` `x30 = pc + 4`, `ADD`/`EOR`/`SUB` `LSL`/`LSR`/`ASR` (`ROR` explicitly rejected), complete cold exit block lifting, `B .` budget exhaustion (`TRACE_ERR_BUDGET_EXHAUSTED`), UBSan signed left shifts, W^X & buffer/fixup bounds, and `BLR`/`BR` side-exits.
  - Verified with `gcc -Wall -Wextra -Werror -fsanitize=undefined,address` (`TEST_A64_TRACE_LIFTER_ALL_PASS`, `A64_LIFTER_OK`) and `clang -Wall -Wextra -Werror -fsanitize=undefined,address -fno-sanitize=function` (`TEST_A64_TRACE_LIFTER_ALL_PASS`).
- **F1.3 Reproducible Benchmark (`scripts/bench_tier2_f1.py --iters 5`, `tests/host/linux_x86/arm64_dbt_bench.c`, `-O2`, no sanitizers):**
  - `qemu_y` (`fc15fabd...`): `int_direct = 0.087397 s`, `indirect = 0.396837 s`, `calls = 0.582389 s`.
  - `tier2_poc` (handwritten ceiling): `int_direct = 0.064589 s` (`1.35x`), `calls = 0.035527 s` (`16.39x`), `indirect = 0.028334 s` (`14.01x`).
  - `a64_lifter_poc` (automatic A64 lifter): `int_direct = 0.080851 s` (`1.08x`), `calls = 0.078232 s` (**`7.44x`**), `compile_us = 16.06 µs`, `code_bytes = 1488 B`.
- **F1.4 & F1.5 Differential Testing (`tests/host/linux_x86/test_a64_diff_qemu.py` vs `QEMU Y`) — PASS (`11/11`):**
  - `10` `SUPPORTED_AND_MATCHED` (including `BL` `x30`, `LSL`/`LSR`/`ASR`, `CBZ`/`B.NE`, `STP`/`LDP`, `BLR` monomorphic, `BLR` bimorphic loop, `BR` 6-target dispatch) + `1` `UNSUPPORTED_AND_REJECTED` (`ADD` `ROR`).
- **C01 Independent Metric Coverage (`scripts/collect_cgroup_process_cpu.py`, `scripts/test_collect_cgroup_process_cpu.py`) — PASS (`18/18`):**
  - Decoupled `usage` and `throttled` interval validity/coverage (`usage_coverage`, `throttled_coverage`, `conflicting_duplicate_timestamps`) so missing `throttled` no longer drops valid `usage` intervals.
- **Current Phase F Gate Status:**
  - Handwritten performance ceiling: **PASS** | Automatic `calls` throughput fixture: **PASS** (`7.44x`) | Automatic indirect dispatch correctness: **PASS**, inline-PIC throughput: **NOT IMPLEMENTED** | Architectural correctness & Sanitizers: **PASS** | Guest coverage representativeness (F1.6): **`INSUFFICIENT_EVIDENCE`** | Production integration (F2): **DESIGN ONLY / BLOCKED** until F1.6 guest coverage is measured.

## 2027-01-01 — Phase F Backend Feasibility, Track A/B Verification & C01 Fixes

- **Branch / Base:** `linux_amd64` (`ffb3fee7` -> `6b1cae34`).
- **Measurement Fixes (`6b1cae34`, 34/34 unit tests PASS):**
  - `scripts/collect_cgroup_process_cpu.py`: Excluded `dt_ns <= 0` duplicate/decreasing intervals from `covered_ns` and deltas, incremented `skipped_intervals`, added `max_gap_ns`, and preserved `None` (`unknown`) vs `0` for missing `VmRSS` in `by_guest_name`.
  - `scripts/collect_linux_x86_ui_soak.py`: Added `ikernel_entry`, `fsck_start`, `fsck_end` parsing in `build_boot_milestones()`.
- **Track A & B Evidence (`Y07/cold` + `c01-procs.jsonl`):**
  - Verified `Y07/cold` startup: `first_connected = 11.746 s`, first `newRenderPipelineStateWithDescriptor` (`gpu-host.log` UTC vs `start.log` mtime) `~13.20 s`, `encode_done = 20.595 s` (`+7.40 s`), `Home A = 85.604 s`.
  - Windowed cgroup CPU (`Y07/cold`): `t0->14s` `97.85 s` (`6.88 s` thr), `14s->F` `95.98 s` (`16.0x` cores, `12.86 s` thr), `F->A` `969.42 s` (**`81.65 s` thr**, `75%` of total throttling). `/usr/libexec/asd` aborts `11` times (`namespace 1024 code 0x1: GS`, `8.12 s` CPU / 8 PIDs, `~0.8%` of `F->A`).
- **Track C / Phase F (`docs/plans/LINUX_X86_PHASE_F_BACKEND_FEASIBILITY.md`) — CONDITIONAL GO (C5 Tiered Trace DBT):**
  - Synthetic ARM64 vs native `x86_64` benchmark (`i5-13500`, `qemu-native-o3-build`): `int_direct` `1.45x`, `cond` `1.24x`, `mem` `1.42x`, `atomics` `2.52x`, **`indirect` (`br xN`) `18.88x`**, **`calls` (`bl`/`ret`) `16.28x`**, **`simd` `15.36x`**, `cold_blocks` `475x`, `fork_multi` (4 procs) `6.46x` (`maxrss 133.5 MiB` vs `0.75 MiB`).
  - **Milestone F1 PoCs (`tests/host/linux_x86/tier2_trace_poc.c`, `tests/host/linux_x86/a64_trace_lifter_poc.c`) — PASS (`>= 3x` gate):**
    - `tier2_trace_poc.c` (`7.17 µs`, `435 B`): `calls = 0.035329 s` (**`16.61x`** vs QEMU `Y`), `indirect = 0.028716 s` (**`14.14x`** vs QEMU `Y`).
    - `a64_trace_lifter_poc.c` (automatic AArch64 decoder -> cross-block `BL`/`RET` lifter, `14.48 µs`, `1437 B`): `calls = 0.075728 s` (**`7.75x`** vs QEMU `Y`), bit-exact (`A64_LIFTER_OK`).
  - Performance model requires **`~1.5x` (system-wide) to `~1.9–2.0x` (critical-path)** guest speedup over QEMU `Y` to reach Cold `Home A <= 60.0 s`.
  - **Status / Next:** `Boot 90s Home A` **PASSED**; `Boot 60s Home A` is **BLOCKED** on single-TB QEMU 10.2 TCG (`~84–87 s` Cold, `~73 s` Warm) pending **Milestone F2+** (designing `CPUARMState` side-exit & `mprotect`-invalidation contract for full C5 Tier-2 trace/region integration).

## 2027-01-01 — E_BG_01 & E_WIDGETS_01 Scheduling Screenings (`REJECTED`)

- **Branch / Base:** `linux_amd64` (`aad52d8d`).
- **E_BG_01 (`IDROID_E_CORES` adding `dasd,geod,mobileassetd,eligibilityd` to E-cores `12-19`, `/tmp/ebg-npbt7uw3`) vs `Y08` — REJECTED:**
  - `Y08`: Cold `F=19.906 / A=87.006 / B=95.353 / U=96.293 s` (`A->B=8.347 s`, `cpu=1552.78 s`, `thr=115.97 s`, `mem=15.27 GiB`, `shed=102`, `asd=11`); Warm `F=18.725 / A=73.829 / B=77.576 / U=77.582 s` (`A->B=3.748 s`, `cpu=1097.60 s`, `thr=57.18 s`, `mem=15.10 GiB`, `shed=35`, `asd=10`).
  - `E_BG_01`: Cold `F=19.418 / A=89.204 / B=96.146 / U=96.876 s` (**`+2.198 s` / `+2.53%` Cold `A` regression**, `A->B=6.942 s`, `cpu=1607.23 s`, `thr=122.93 s`, `mem=15.48 GiB`, `shed=104`, `asd=12`); Warm `F=18.658 / A=74.176 / B=80.757 / U=81.563 s` (**`+0.347 s` / `+0.47%` Warm `A` regression**, `A->B=6.581 s`, `cpu=1106.84 s`, `thr=57.47 s`, `mem=15.09 GiB`, `shed=35`, `asd=2`).
  - **Cause:** E-cores (`12-19`) already host 31 daemons including `SpringBoard` IPC dependencies (`trustd`, `locationd`, `identityservicesd`); adding 4 more active daemons increased E-core contention without reducing total cgroup CPU.
- **E_WIDGETS_01 (`--e-cores-widgets`, moving `.appex` widget extensions to E-cores `12-19` with `Y` QEMU `fc15fabd...`, `--boots 2`, profile OFF, `--soak-after-b`, `/tmp/ewidgets-eaddwnge`) vs `Y07` — REJECTED:**
  - `Y07`: Cold `F=20.595 / A=85.604 / B=95.173 / U=95.531 s` (`A->B=9.569 s`, `cpu=1554.44 s`, `thr=108.63 s`, `mem=15.72 GiB`, `shed=94`, `asd=11`); Warm `F=18.442 / A=73.166 / B=76.113 / U=76.929 s` (`A->B=2.947 s`, `cpu=1088.21 s`, `thr=59.28 s`, `mem=15.10 GiB`, `shed=34`, `asd=10`).
  - `E_WIDGETS_01`: Cold `F=20.158 / A=94.113 / B=97.336 / U=97.898 s` (**`+8.509 s` / `+9.94%` Cold `A` regression**, `A->B=3.223 s`, `cpu=1497.21 s`, `thr=90.01 s`, `mem=15.35 GiB`, `shed=96`, `asd=12`); Warm `F=18.694 / A=73.445 / B=77.907 / U=78.118 s` (**`+0.279 s` / `+0.38%` Warm `A` regression**, `A->B=4.462 s`, `cpu=1096.00 s`, `thr=57.46 s`, `mem=15.05 GiB`, `shed=34`, `asd=7`).
  - **Cause:** Even though cgroup CPU (`-57.2 s`) and throttling (`-18.6 s`) dropped, `SpringBoard` waits on widget `.appex` extensions before Home A completes; pinning them to E-cores starved critical-path widget rendering. Reverted `--e-cores-widgets` wrapper edits from `scripts/idroid-x86` and `scripts/validate_async_ui.py`.

## 2027-01-01 — E02-JIT Screening (`REJECTED`) & KPI 1 (`Home A <= 60 s`)

- **Branch / Base:** `linux_amd64` (`39d623cc`).
- **E02-JIT (`qemu-e02-jit` `16c16b0e...`, inline `tb_jmp_cache` lookup in `tcg_gen_lookup_and_goto_ptr()`, `TRANSLATED_INDIRECT_DISPATCH_OK` + `pageflags-cache stress: PASS`) vs `Y06` (`fc15fabd...`, `--boots 2`, profile OFF, `--soak-after-b`) — REJECTED:**
  - `Y06`: Cold `F=20.990 / A=84.354 / B=93.313 / U=93.667 s` (`A->B=8.958 s`, `cpu=1481.58 s`, `thr=107.10 s`, `mem=15.15 GiB`, `shed=95`, `asd=11`); Warm `F=18.143 / A=72.926 / B=76.227 / U=76.611 s` (`A->B=3.301 s`, `cpu=1097.28 s`, `thr=60.54 s`, `mem=15.14 GiB`, `shed=34`, `asd=7`).
  - `E02_JIT_01`: Cold `F=20.596 / A=86.684 / B=95.791 / U=96.471 s` (**`+2.330 s` / `+2.76%` Cold `A` regression**, `cpu=1515.11 s`, `thr=120.19 s`, `mem=15.49 GiB`, `shed=96`, `asd=11`); Warm `F=19.716 / A=73.518 / B=76.948 / U=77.650 s` (**`+0.592 s` / `+0.81%` Warm `A` regression**, `cpu=1119.94 s`, `thr=60.47 s`, `mem=15.13 GiB`, `shed=34`, `asd=10`).
  - **Cause:** ~15 extra TCG ops at every `GOTO_PTR` site bloated translated code (`+33.5 s` cgroup CPU, `+0.34 GiB` peak RAM) and hurt I-cache. Reverted `--goto-ptr-inline` from `validate_async_ui.py`.
- **Next:** Focus on **KPI 1 (`Home A <= 60 s`)** via **Priority 1 (`t0 -> F` `19.2 s`)** and **Priority 5 & 6 (`210`-PID background CPU fan-out `772 s` + scheduling/IPC)**.

## 2026-12-31 — Phase E0, E06, E03, E02-PFC Screening & E09 Architectural Gate

- **Branch / Base:** `linux_amd64` (`f5399ba1` -> `730f084f`, `079d454f`, `7f379b66`, `fbe286f2`, `50c5d69d`).
- **E0 Measurement Integrity (Committed):**
  - `730f084f` (`scripts/collect_cgroup_process_cpu.py`, `scripts/test_collect_cgroup_process_cpu.py` — **14/14 PASS**): Empty/single samples return `None` (`unknown`), `0->0` returns `0.0`, consecutive sample-pair checks detect mid-window resets (`100->200->10->150`) and intermediate `None`s, plus `coverage` (`covered_ns`, `window_ns`, `coverage_ratio`, `skipped_intervals`, `invalid_intervals`).
  - `079d454f` (`tests/host/linux_x86/test_qemu_hybrid_shared_jit.py`, `translated_hybrid_jit_test.c` — **5/5 PASS**): Default binary points to `build/host-kernel-tools/qemu-z3-fixed/qemu-aarch64` (no fallback to stale `qemu-z3-hybrid`), `test_fork_loop_stress` uses `memfd_create` file-backed mapping and asserts `shared_translated > 0`.
  - `7f379b66` (`docs/plans/LINUX_X86_{BOOT_60S_PROFILE_RESULTS,SHARED_TRANSLATION_ARCHITECTURE,HANDOFF}.md`): Synced `E01`, `Z3`, `F02` status.
- **E06 Startup Timeline (`E06_E03`, `/tmp/e06e03-2keng62b/E06_E03`, `fbe286f2`, default-OFF `--boot-milestones`):**
  - Cold `F/A/B/U = 19.413 / 84.770 / 93.484 / 93.721 s`.
  - Source `CLOCK_MONOTONIC` milestones relative to `start_ns`: `full_run_start -0.096 s`, `root_setup_start -0.031 s`, `session_start_cmd 0.061 s`, `exec_launchd 0.700 s`, `fsck_start 1.045 s`, `fsck_end 1.254 s`, `spawn_SpringBoard 7.129 s`, `spawn_backboardd 7.362 s`, `first_connected_s 11.792 s`, `frame_1_encode 19.413 s`. (`qemu_init`, `gpu_host_init`, `vulkan_init`, `first_gpu_client`, `first_surface`, `first_scanout` remain `UNKNOWN` without `gpu-host`/QEMU hooks.)
- **E03 `SpringBoard` Residual Classification (`E06_E03`, `50c5d69d`):**
  - `majflt = 1`, `minflt ≈ 45k`, `voluntary_ctxt_switches ≈ 63.8k` (`futex_do_wait` across thousands of short IPC/`ulock_wait2` waits rather than a single stall or swap/fault thrash).
- **E02-PFC Screening (`Y05` vs `E02_PFC_01`, `/tmp/e02pfc-eu0f2eva`, profile OFF, `qemu-e02-pfc` SHA256 `b3d08c95...`, `pageflags-cache stress: PASS`) — REJECTED:**
  - `Y05` (`qemu-native-o3-build` `fc15fabd...`): Cold `F/A/B/U = 19.777 / 83.903 / 92.995 / 93.135 s`, Warm `18.793 / 72.911 / 76.305 / 76.893 s`.
  - `E02_PFC_01` (`-DIDROID_PAGEFLAGS_CACHE`): Cold `18.860 / 83.606 / 91.674 / 92.021 s` (`-1.114 s` / `-1.20%` Cold `U`), Warm `19.564 / 72.993 / 77.233 / 77.257 s` (`+0.364 s` / `+0.47%` Warm `U`). Fails `>= 3%` screening gate.
- **E09 Architectural Gate (`docs/plans/LINUX_X86_PHASE_E_ARCHITECTURE.md`):**
  - Private QEMU 10.2 TCG on `i5-13500` (`CPUQuota=1600%`) has an empirical floor above `60 s` Cold (`~75–78 s` even with optimistic combined TCG/startup/swipe savings). Achieving `<= 60 s` Cold/Warm requires either a higher-throughput translation backend (Option F) or reducing `210`-PID background CPU fan-out (`857 s` cgroup CPU) where XNU semantics allow.

## 2026-12-31 — Phase A P0/P1 fixes & Z3 Hybrid Shared JIT RCA (Z3 REJECTED for throughput, kept default-OFF)

- **Branch / Base:** `linux_amd64` (`12123228` -> `ab4d9189`, `d1c05115`, `a055f805`).
- **Phase A measurement & correctness fixes (committed):**
  - `ab4d9189` (`kernel/syscall_profile.h`, `kernel/trap.cpp`, `kernel/ipc.cpp`, `kernel/proc.cpp`): Replaced signal-unsafe `dprintf()` in `SIGSYS` handler path with async-signal-safe `SafeBuf` + `write()`; added `CLOCK_THREAD_CPUTIME_ID` alongside `CLOCK_MONOTONIC` (sorting top entries by CPU time); added `reset_after_fork()`, zero-count division guard, and separate MIG overflow counters.
  - `d1c05115` (`scripts/collect_cgroup_process_cpu.py`, `scripts/test_collect_cgroup_process_cpu.py` — 9/9 pass): Distinguished `unknown` (`None`) from `0` for missing `/proc`/`cgroup` metrics, handled counter resets and duplicate timestamps.
  - `a055f805` (`docs/plans/LINUX_X86_SYSCALL_IPC_PROFILE.md`): Synced status from stale "Plan only" to implemented.
  - `tests/host/platform`: 17/17 C++ tests pass; `scripts` unit suite: 434 OK (5 skipped).
- **Phase B — Z3 Hybrid Shared JIT RCA & Gate Results (`tools/linux_x86/patches/qemu-10.2-hybrid-shared-jit.patch`):**
  - **Root causes of original `Z3` (`12123228`) `fsck` spin (`0x180600d48`) & isolation failures:**
    1. `tb_gen_code()` in `Z3` omitted `encode_search()`, leaving the unwind/PC-restore table unpopulated (`cpu_restore_state_from_tb` read zeros/garbage on faults/exceptions).
    2. `tb_htable_lookup()` bypassed `get_page_addr_code()` / `PROT_EXEC` checks and lacked file-mapping identity (`dev`/`ino`/`offset`), allowing `same_pc_different_mapping` and `non_exec` pages to execute wrong/shared TBs.
    3. No `mprotect`/`munmap` taint/invalidation, non-robust spinlock in `MAP_SHARED`, and metadata leak on codegen failure.
  - **Regression suite (`tests/host/linux_x86/test_qemu_hybrid_shared_jit.py`, `translated_hybrid_jit_test.c`):** Confirmed 3/5 RED on `qemu-z3-hybrid`; after SOLID fix (`build/host-kernel-tools/qemu-z3-fixed/qemu-aarch64`), **5/5 GREEN** (`0.363 s`).
  - **Live Gates on `qemu-z3-fixed` (`--hybrid-shared-jit`):**
    - Gate 3 (`launchd` + `fsck`) & Gate 4 (First Frame): **PASS** (`first_frame_s = 21.85–22.87 s`, `0` sheds, `trans = 50,000`, `hits = 102,971`, `priv = 34` at `25 s`).
    - Gate 5 (Home A): **FAIL / TIMEOUT (`>100–120 s` vs `Y` `83.3 s` cold)** even after removing `tb_add_jump()` global lock and hot-path `shared_hits`/`shared_misses` atomic increments (`cpu_usage_s = 896.9 s` in 120s).
  - **Verdict:** **REJECTED for throughput (kept default-OFF)**. `HYPOTHESIS` for regression: shared `TranslationBlock` lookup/mapping-validation + cross-process `tb_gen_code` mutex contention + 48 MiB shared hash table L3 thrashing (not measured with standalone contention/L3 counters) regressed `first_frame_s` (`+2.6 s`) and `Home A` (`>100 s` vs `83.3 s` Y).
- **Phase C — E01 strict `[F, A]` windowing (`/tmp/b60.s03.CPQTXB/D03/cold/session/tcg-diagnostics/`):**
  - Prior `356.377 s` (`265` PIDs, `37,058,560` translations) was full-session and dividing by `F→A` `857.08 s` cgroup CPU (`~41.6%`) was an `INVALID` mismatched-window ratio.
  - Strict `[F, A]` (`64.120 s`) in `D03` cold: `192` PIDs, `22,980,608` translations, `230.074 s` `translation_batch` elapsed sum (`g_get_monotonic_time()`, not CPU time). Cross-process unique vs duplicate TB rate is **`INSUFFICIENT_EVIDENCE`** (batch logs lack PC/mapping identity).
- **Phase D — F02 live `CLOCK_THREAD_CPUTIME_ID` profile (`F02_CPU`, `/tmp/f02cpu-ffm55v2p/F02_CPU`, `build/linux-arm64/ikernel` `ab4d9189`):**
  - Cold `F/A/B/U = 19.527 / 87.108 / 102.166 / 102.620 s` (`F→A = 67.581 s`).
  - `SpringBoard` (`pid 178`, sampled checkpoint at `150,000` traps across all threads — not full `F→A` dispatch+body overhead): **`total_cpu_ms = 4,906.08 ms` (`4.91 s`)** vs `wall_ms = 851,084.30 ms` (`workq_kernreturn` `1,196.6 ms` CPU / `616,559 ms` wall; `mach_msg2_trap` `847.6 ms` CPU / `112,582 ms` wall; `getdirentries64` `349.5 ms`; `getattrlist` `291.6 ms`; `kevent_id` `290.8 ms`; `open` `237.6 ms`; `stat64` `206.5 ms`; `ulock_wait2` `175.7 ms` CPU / `34,430 ms` wall). `backboardd` (`50,000` traps): `2,923.7 ms` CPU; `launchd` (`150,000` traps): `6,389.7 ms` CPU; `geod` (`300,000` traps): `3,377.4 ms` CPU.
  - **Verdict:** Syscall/IPC bodies at the `150k` trap checkpoint are `4.91 s` CPU across all `SpringBoard` threads (consistent with `D04` `other = 4.87%` ≈ `1.9 s` on main thread); `Z4` is **`DEFERRED`** pending new dispatch evidence.
- **Next (Phase E):** Profile `E06` (`t0 → F` `19.2 s`), `E03` (`SpringBoard` main-thread `14–16 s` residual), and `E02` (`helper_lookup_tb_ptr` `16.73%` + `interval_tree_iter_first` `5.65%` + `qht_lookup_custom` `4.74%`).

## Boot60 Track A (`E01`/`Z3` PoC), Track B (`F02` live syscall profile), and C01 collector

- **C01 official collector (`scripts/collect_cgroup_process_cpu.py`, `scripts/test_collect_cgroup_process_cpu.py` — 5/5 tests pass):** Replaced ad-hoc probe with bounded, PID-reuse-safe `/proc` + cgroup collector/summarizer (`--interval-s`, `--max-bytes`, `--duration-s`).
- **Track A (`docs/plans/LINUX_X86_SHARED_TRANSLATION_ARCHITECTURE.md`, `tools/linux_x86/patches/qemu-10.2-hybrid-shared-jit.patch`):**
  - **E01 full-session duplication (`D03/cold/session/tcg-diagnostics/`):** `531` files, `265` PIDs, `36,190` `translation_batch`es, **`37,058,560` translations**, **`356.377 s` total `translate_s`** (`~41.6%` of `857.08 s` cgroup CPU).
  - **Z3 PoC (`build/host-kernel-tools/qemu-z3-hybrid/qemu-aarch64`, SHA256 `dfa19374...`, `--hybrid-shared-jit`):** Hybrid Fixed-VA `dyld_shared_cache` shared JIT (`0x600000000000`, `-no-pie`, `guest_base=0x100000000000`, native `GOTO_TB`/`GOTO_PTR` chaining for shared-to-shared, `private` fallback). Passed 4-process `fork()` synthetic ARM64 loop fixture (`shared_hits > 0`, `0` new translations in child/process 2). On live guest boot (`Z3_01`, `Z3_PS3`), `launchd` and `fsck` (`pid 2`) executed `dyld` (`0x180484e47..0x180600d48`) with `hybrid_shared_jit=1 pid=25` confirmed, then `fsck` spun at `99.9%` CPU at guest PC `0x180600d48` (`cold produced no observed frame before deadline`). Status: **INCOMPLETE / IN-PROGRESS PoC** (needs investigation of `CF_PCREL` / `0x180600d48` loop in `fsck`).
- **Track B (`docs/plans/LINUX_X86_SYSCALL_IPC_PROFILE.md`, `kernel/syscall_profile.h`, `build/linux-arm64-prof/ikernel`):**
  - Added bounded default-OFF `--syscall-profile` (`IDROID_IKERNEL_SYSCALL_PROFILE=1`, logging `ikernel[prof]:` to `kLogFd=1000` at `50k`/`150k`/`300k` traps and `B_exit`).
  - Live cold `Y` boot `F02` (`/tmp/b60.f02.*/F02`, `SpringBoard` `pid 175`, `150,001` Darwin traps): `workq_kernreturn` (`9,719` calls, `559.39 s` thread-summed wall), `mach_msg2_trap` (`14,691`, `107.03 s`), `kevent_id` (`12,168`, `35.20 s`), `ulock_wait2` (`17,441`, `34.44 s`), `ulock_wait` (`455`, `10.40 s`), `ulock_wake` (`17,236`, `1.98 s`), `madvise` (`12,136`, `1.35 s`), `bsdthread_ctl` (`4,984`, `0.50 s`), `getattrlist` (`3,578`, `0.56 s`), `mach_port_deallocate` (`6,171`, `0.47 s`), `mig` (`< 0.6 s`). Confirms non-blocking `ikernel` trap CPU in `SpringBoard` is ~4–5 s across 150k traps, while `syscall_s` in `D03` is dominated by blocking/waiting (`ulock_wait2`, `mach_msg2_trap`, `kevent_id`).

## Boot60 Z2 valid rerun (`Z2_02` vs `Y04`), C01 210-PID accounting, and Phase B review

- **D01 (`Z2_02` vs `Y04`, profile OFF, `Z2` SHA256 `f8c4c91b...`) — REJECTED:**
  - `Z2_02` (`/tmp/b60.d01.u1r0R8/Z2_02`, `--exec-page-cache`): `effective_config.activation_evidence` confirmed `exec_page_cache=1` (`pid=26` cold, `pid=4594` warm). Cold `F/A/B/U = 19.945 / 81.677 / 90.595 / 90.890 s`, Warm `19.296 / 74.347 / 77.285 / 78.185 s`.
  - Paired control `Y04` (`/tmp/b60.d01.uMVwFo/Y04`): Cold `U = 91.577 s`, Warm `U = 77.114 s`.
  - Delta (`Z2_02 - Y04`): Cold `U -0.687 s` (`-0.75%`), Warm `U +1.071 s` (`+1.39%`). Fails the S07 `≥3%` cold improvement and warm non-regression gate; rejected.
- **C01 (`Y_C01`, `/tmp/b60.c01.*/Y_C01`) 210-PID cgroup CPU breakdown in `[F, A]` (`20.737 → 82.863 s`):**
  - Observed `857.08 CPU-seconds` across `210` PIDs: `SpringBoard 84.68 s` (`nice=0`), `chronod 50.40 s` (`nice=0`), `identityservicesd 47.18 s` (`nice=15`), `trustd 42.43 s` (`nice=0`), `audiomxd 30.18 s` (`nice=0`), `StocksWidget 24.39 s` (`nice=0`), `locationd 19.20 s` (`nice=15`), `geod 17.42 s` (`nice=0`), `launchd 16.61 s` (`nice=0`), `dasd 16.03 s` (`nice=0`), `duetexpertd 15.42 s` (`nice=15`), `runningboardd 15.41 s` (`nice=0`), `WorldClockWidget 15.05 s`, `homed 14.89 s`, `eligibilityd 13.74 s`, `PosterBoard 13.24 s`, `PerfPowerServices 12.44 s`, `CalendarWidgetExtension 12.28 s`, `backboardd 11.96 s`, `WeatherWidget 11.71 s`. Confirms 200+ independent QEMU TCG processes saturate `CPUQuota=1600%`.
- **Phase B code review findings:**
  - `[Medium]` `kernel/proc.cpp:630-652` (`ExecPriorityPolicy`) and `[Low]` `kernel/proc.cpp:2891-3004` (`WidgetSheddingPolicy`) apply unconditionally without gating to Linux x86_64 (altering arm64 behavior).
  - `[Verified Clean]` `sample_host_memory_window` (`fopen "re"`), `map_tsd_run` (`MFD_CLOEXEC | MFD_ALLOW_SEALING`), `is_internal_exec_fd` (`substrate_fds::owns`), `posix_spawn` (`snapshot_open_fds`), `linux_session.py` cleanup.
- **Test suites:** `scripts` `428 OK (4 skipped)`; `tests/host/linux_x86` `55 OK (32 skipped)`, `unit` `65 OK`, `integration` `93 OK (1 skipped)`.

## Boot60 Phase A (P0) fixes: A01 Z2 patch recovery, A02 activation, A03 host CPU, A04/A05 tests

- **A01 (`tools/linux_x86/patches/qemu-10.2-user-exec-page-cache.patch`, 87 lines):** Recovered full implementation (prior commit `f785c0e6` only had SPDX header) and rebuilt `build/host-kernel-tools/qemu-z2-pagecache/qemu-aarch64` (SHA256 `f8c4c91b29ac75086dc2e92cf52a94e19f87db2e66856025bc9c6ec7510c6dd7`). Static aarch64 `fork()` + `mmap(RWX)` → `mprotect(R)` (`SIGSEGV`) → `mprotect(RX)` fixture `PASS` both default OFF and `IDROID_QEMU_EXEC_PAGE_CACHE=1` (with `IDROID_QEMU_ACTIVATION_LOG` recording `exec_page_cache=1`).
- **A02 (`scripts/validate_async_ui.py`):** Prior `Z2_01` (`/tmp/b60.s07.VpV7Ev/Z2_01`) was **INCONCLUSIVE / INVALID** (reclassified from REJECTED) because `filtered_session_environment()` stripped `IDROID_QEMU_EXEC_PAGE_CACHE=1`. Added explicit default-OFF `--exec-page-cache` CLI flag, `requested_config` / `effective_config` + `activation_evidence` recording in `result.json`, and failure if activation is unverified.
- **A03 (`scripts/analyze_boot60_critical_path.py`):** Fixed `host_services_cpu` to parse `metrics.jsonl` via `sample_start_monotonic_ns`/`sample_end_monotonic_ns`, compute per-identity deltas of cumulative `cpu_seconds` (never summing cumulative counters), exclude `gpu-host` from `host_services_cpu_sum` (already in `tracked_processes`), and report `coverage`. Replayed `P03` cold `F→A`: `host_services_cpu_sum = 16.86 s` (`ikernel = 16.56 s`, `web-panel = 0.30 s`; `gpu-host = 3.89 s` excluded); warm `host_services_cpu_sum = 12.14 s` (`gpu-host = 4.41 s` excluded).
- **A04 (`scripts/test_host_wrapper.py`):** Added `'cgroupmemorytest'` and `'memoryswaptest'` to `EXPECTED_HOST_ORDER` after `'devicememorytest'` plus a regression test parsing `scripts/test-host.sh`.
- **A05 (`scripts/analyze_boot60_tcg_breakdown.py`, `scripts/analyze_boot60_cpu_samples.py`):** Validated every consecutive snapshot pair `(prev, curr)` inside `[F, A]` for mid-window counter resets (`100 → 200 → 10 → 150`) and duplicate timestamps.
- **Full `scripts` test suite:** `PYTHONPATH=.:scripts python3 -m unittest discover -s scripts -p 'test_*.py'` — **428 tests OK (4 opt-in skips)**.

## Boot60 Z2 rejection, S05/S06 evidence, and 60 s feasibility limit

- **S07 candidate `Z2` (`tools/linux_x86/patches/qemu-10.2-user-exec-page-cache.patch`, `build/host-kernel-tools/qemu-z2-pagecache/qemu-aarch64` SHA256 `24585a6c7c7389044c9c350be2c5e3db215344c64503f4c3f0a80284c053724f`, `IDROID_QEMU_EXEC_PAGE_CACHE=1`) — REJECTED:**
  - Correctness verified before boot: static aarch64 `fork()` + `mmap(RWX)` -> exec -> `mprotect(R)` -> `SIGSEGV` -> `mprotect(RX)` -> exec fixture `PASS` (both default OFF and `=1`), and `test_qemu_tcg_diagnostics.py` `3/3` pass.
  - `Z2_01` (`/tmp/b60.s07.VpV7Ev/Z2_01`, profile OFF): Cold `F/A/B/U` = `20.845 / 85.479 / 94.508 / 94.631 s`, Warm = `19.290 / 74.505 / 78.348 / 78.446 s`. Did not improve over Y baseline (`83.349 / 91.986 s` cold, `73.121 / 77.150 s` warm).
- **S05 (`t0 → F`) & S06 (`A → B`) artifact verification (`P03`, `Y03`):**
  - `Start → t0`: `full_run_start_ns` to `start_ns` is `99.8 ms` (`P03/cold`), well inside the `2 s` budget.
  - `A → B` 2-swipe cause: `retry_swipe_seconds = 3.0 s`. In `P03/warm`, `b.first` (`revision 46`) arrived `2.917 s` after attempt 1 dispatch (1 swipe). In `P03/cold` and `Y03/cold`, frame revision advanced slowly after attempt 1 (`6→9` in `4.77 s` in `P03/cold`; `7→8` in `3.21 s` in `Y03/cold`) with no `B` match before `3.0 s`, triggering attempt 2 (`+4.758 s` / `+4.715 s`).
- **60 s feasibility conclusion on `i5-13500` (`CPUQuota=1600%`, `MemoryMax=16G`, per-process QEMU private):**
  - **Not achieved (0/5 ≤ 60 s).** Even if `runqueue` (`6.7–7.9 s` cold) and `residual` (`15.5–16.1 s` cold) were reduced to zero, `SpringBoard` main-thread CPU (`37.9–39.0 s` cold) + `t0→F` (`19.2 s`) + `A→B` (`8.7 s`) = `~65.8 s > 60 s`. Local QEMU micro-optimizations (`Z1`, `Z2`) cannot close the `~32 s` cold / `~17 s` warm gap.
  - **Architectural directions for future work (with risks/limits):**
    1. *Fixed-VA shared `dyld_shared_cache` JIT cache* (avoiding Phase 46's `idroid_portable_tb`/`CF_NO_GOTO_TB` penalty by pinning shared cache VA and sharing native `GOTO_TB`/`GOTO_PTR` TBs across processes) — targets both `SpringBoard` `translate_s` (`8.65 s`) and the `790.8 s` unattributed cgroup CPU (`60.5 s` throttling); high complexity/risk around VA pinning and invalidation.
    2. *Reducing `ikernel` `seccomp` / IPC round-trips* (`229k` syscalls, `15.62 s` syscall wall in `D03` cold `F→A`).

## Boot60 P0 measurement corrections (D03, D04, D05, S04)

- **D03 windowing fix (`scripts/analyze_boot60_tcg_breakdown.py`, 6/6 unit tests pass):** Fixed `f_to_a` to select only snapshots strictly inside `[frame_1_encode_ns, home_a_published_ns]` (previous `<= F` selection started 11.084 s early in cold and 9.599 s early in warm), added `window_coverage` (`uncovered_head_ns`, `uncovered_tail_ns`), PID/TID & negative-delta/reset guards, and explicit `tsc_wall_note`. Replayed `D03`:
  - **Cold (`96.39%` covered, `52.863 s` TSC wall):** `exec_s` `28.280 s` (`53.50%`), `translate_s` `8.649 s` (`16.36%`), `syscall_s` `15.622 s` (`29.55%`, down from `27.213 s`), `lookup_s` `0.149 s`, `flush_s` `0.156 s`, `inv_s` `0.006 s`.
  - **Warm (`95.66%` covered, `45.360 s` TSC wall):** `exec_s` `23.914 s` (`52.72%`), `translate_s` `7.552 s` (`16.65%`), `syscall_s` `13.628 s` (`30.04%`, down from `24.402 s`), `lookup_s` `0.132 s`, `flush_s` `0.126 s`, `inv_s` `0.006 s`.
- **D04 sampler report fix (`scripts/analyze_boot60_cpu_samples.py`, 6/6 unit tests pass):** Separated `cumulative_through_a` (`total = 8,165`, `qemu = 5,111`, `pc_table_accounted_samples = 3,416`, `pc_table_truncated_samples = 1,695` due to top-32 truncation) from strict `[F, A]` `f_to_a` summary delta (`96.10%` covered, `total = 8,034`: `jit = 2,612` `32.51%`, `qemu = 5,031` `62.62%`, `other = 391` `4.87%`, `overflow = 0`). Added explicit caveats for 64-byte bucketization, top-32 truncation, timer bias, and shared QEMU functions (`interval_tree_iter_first`, `qht_lookup_custom` cannot be attributed exclusively to indirect branches without call-stack evidence).
- **S04 cgroup CPU attribution fix (`scripts/analyze_boot60_critical_path.py`, 6/6 unit tests pass):** Verified raw `P03` cold `F→A` `cgroup.cpu_stat.usage_usec` delta (`209684871 → 1092273066` = **`882.588 s`**, not `~730 s`). Replayed `P03` `F→A`:
  - **Cold:** `cgroup_usage_s = 882.588 s`, `tracked_process_cpu_s_sum = 91.789 s` (`SpringBoard = 80.517 s` [main `37.883 s`, workers `42.634 s`], `backboardd = 7.351 s`, `gpu-host = 3.346 s`, `asd = 0.575 s` [exited]), `unattributed_cgroup_cpu_s = 790.799 s`.
  - **Warm:** `cgroup_usage_s = 655.708 s`, `tracked_process_cpu_s_sum = 89.031 s` (`SpringBoard = 72.609 s`, `backboardd = 12.594 s`, `gpu-host = 3.828 s`, `asd = 0.0 s` [exited]), `unattributed_cgroup_cpu_s = 566.677 s`.
- **D05 5 s reboot RCA:** Both D05 runs died deterministically on the first `launchd` child (`pid 90`/`92`) after 10 `translation_batch`es (~60 ms translation CPU) while holding a shared-arena lock (`EOWNERDEAD` -> `launchd` `reboot(0xc00)` `status 0x5200`), with no `.smp.*` written. Diagnostic `SIGRTMAX` timer delivery (`qemu-10.2-tcg-cpu-sample.patch`) remains strictly opt-in/diagnostic-only and is never included in `Y` or optimization candidates.

## Boot60 S03 200 Hz CPU RIP sampling (`D04`) & Z1 2-way JumpCache rejection

- **S03 200 Hz `CLOCK_THREAD_CPUTIME_ID` RIP sampler (`tools/linux_x86/patches/qemu-10.2-tcg-cpu-sample.patch`, `scripts/analyze_boot60_cpu_samples.py`, 5/5 unit tests pass):**
  - `D04` (`/tmp/b60.s03.bohBfZ/D04`, `cold` completed A & B, then stopped at `cold TCG diagnostics log limit exceeded` 18 MiB > 16 MiB because `smp.*` emitted for all processes; `warm/` not run).
  - `D04` `SpringBoard` main-thread `F→A` (`8,047` CPU-time samples, `0` hash-table overflow, `4.86%` `other` unclassified, `build/boot60/d04-cpu-samples-cold.json`):
    - **Translated JIT code (`jit`):** `32.51%` (`2,616` samples).
    - **Indirect-branch lookup ecosystem (`29.41%`, ~11.5 s of ~39 s CPU):** `helper_lookup_tb_ptr` `16.73%` (`1,366` samples), `interval_tree_iter_first` `5.65%` (`461`), `qht_lookup_custom` `4.74%` (`387`), `tb_htable_lookup` `0.92%` (`75`), `arm_get_tb_cpu_state` `0.73%` (`60`), `curr_cflags` `0.64%` (`52`). Earlier `D03` missed this inside `exec_s` because `helper_lookup_tb_ptr` is called directly from JIT `GOTO_PTR`.
    - **Other QEMU:** `cpu_exec_setjmp.isra.0` `3.55%`, `liveness_pass_1` `1.90%`, `helper_rebuild_hflags_a64` `1.26%`, `interval_tree_insert` `1.13%`, `tcg_optimize` `0.81%`, `helper_guarded_page_check` `0.75%`, `tcg_cflags_set` `0.64%`, `tb_gen_code` `0.51%`.
  - Follow-up `D05` (filtering `smp_total >= 50` + adding `jmp_hits`/`jmp_misses` in `tb_lookup`) exited at 5 s twice (`pid 1` `reboot(0xc00)` after `thread 90/92` died) and was not used.
- **S04 cgroup CPU attribution (`P03` cold `F→A`):** Out of `~730 s` total cgroup CPU in `F→A`, `SpringBoard` (all threads) uses `80.54 s`, `backboardd` `8.82 s`, `gpu-host` `3.43 s`, `asd` `0.58 s`; the remaining `~637 s` (~87%) is spread across background daemons, driving `60.52 s` cgroup `throttled_usec` and `6.68 s` `SpringBoard` `runqueue`.
- **S07 candidate `Z1` (`tools/linux_x86/patches/qemu-10.2-jmp-cache-2way.patch`, `build/host-kernel-tools/qemu-z1-jmp2way/qemu-aarch64` SHA256 `cd61e25b...`) — REJECTED:**
  - 2-way set-associative `CPUJumpCache` (`16,384` sets × 2 ways) in `Z1_01` (`/tmp/b60.s07.T5oYuN/Z1_01`, profile OFF): Cold `F/A/B/U` = `20.942 / 86.578 / 94.515 / 94.738 s`, Warm = `19.339 / 74.737 / 78.322 / 79.100 s` (no improvement over Y baseline `83.349 / 91.986 s` cold, `73.121 / 77.150 s` warm).

## Boot60 S02/S03 critical-path diff and TCG CPU breakdown

- **S01 browser runs (`B02`–`B04`):** `B02` and `B03` both completed cold and warm full-service browser runs (`host-network` and `host-audio` identity-checked alive before stop, 30 s soak complete): `B02` start→A/click/B cold `87.808/93.539/96.964 s`, warm `74.391/97.544/101.071 s`; `B03` cold `86.271/90.657/95.357 s`, warm `75.643/75.773/79.422 s`. `B04` cold reached `home_a_stable` at `87.854 s` (`stream_id=164c0e3eb1584484b876ae27408e0725`) but timed out at 300 s without `trusted_next_click`, so `warm/` was not run.
- **S02 cold-vs-warm critical path (`scripts/analyze_boot60_critical_path.py`):** Added SOLID analyzer reusing `analyze_boot60_profile` and `analyze_boot60_health` (4/4 unit tests pass). On 2 s cadence `P03` (`build/boot60/p03-critical-path-diff.json`), `cold - warm` `F→A` (`+8.072 s`) splits into `SpringBoard` main-thread `runtime +4.150 s`, `runqueue +2.276 s`, and `residual +1.577 s`, alongside `+21.228 s` cgroup `throttled_usec` and `+52` `shed` lines (`87` vs `35`). `P02` (`build/boot60/p02-critical-path-diff.json`) agrees (`F→A +10.001 s`: `runtime +4.613 s`, `runqueue +2.788 s`, `residual +3.600 s`, `throttled_usec +23.304 s`, `shed +54`). `exec_launchd`/`spawn_backboardd`/`spawn_SpringBoard`/`first_gpu_submit` remain `unknown` because `ikernel.log`/`gpu-host.log` do not emit `ns=` markers.
- **S03 TCG CPU breakdown (`tools/linux_x86/patches/qemu-10.2-tcg-cpu-breakdown.patch`, `build/host-kernel-tools/qemu-tcg-diag-build/qemu-aarch64` SHA256 `23e29b9d...`):** Because `perf_event_paranoid=4` blocks `perf`, built an opt-in diagnostic QEMU binary (gated on `IDROID_QEMU_TCG_BREAKDOWN` / `IDROID_QEMU_TCG_DIAGNOSTICS`, leaving `qemu-native-o3-build` untouched) and `scripts/analyze_boot60_tcg_breakdown.py` (4/4 unit tests pass; 22/22 across boot60 suite).
- **D03 (`--tcg-diagnostics --boot90-profile`, `/tmp/b60.s03.CPQTXB/D03`) SpringBoard main-thread `F→A` breakdown (`tsc_hz ≈ 2.496 GHz`, wall-clock TSC inside each section):**
  - **Cold (`F→A = 64.12 s`, `runtime = 38.96 s`, `runqueue = 7.94 s`, `residual = 16.13 s`):** `exec_s` (translated guest + QEMU helpers + in-loop preemption) `28.311 s` (`43.9%`), `translate_s` `8.662 s` (`13.4%`, `1,238,496` TBs), `syscall_s` `27.213 s` (`42.2%`, `229,313` syscalls — includes `~16.13 s` blocked `residual`), `lookup_s` `0.149 s` (`0.23%`, `2.45M` calls / `1.24M` misses), `flush_s` `0.156 s` (`0.24%`, `0` serial / `2` queued capacity flushes), `inv_s` `0.006 s` (`0.01%`, `6,813` calls).
  - **Warm (`F→A = 55.19 s`, `runtime = 34.56 s`, `runqueue = 4.61 s`, `residual = 14.85 s`):** `exec_s` `23.946 s` (`42.6%`), `translate_s` `7.566 s` (`13.5%`, `1,249,845` TBs), `syscall_s` `24.402 s` (`43.4%`, `226,830` syscalls), `lookup_s` `0.132 s`, `flush_s` `0.126 s` (`0` serial / `2` queued flushes), `inv_s` `0.006 s` (`6,862` calls).
  - **Key S03 conclusion:** TB capacity flushes (`2` queued, `0.13–0.16 s`), TB lookup (`0.13–0.15 s`), and TB invalidation (`0.006 s`) are **not** the bottleneck (`<0.32 s` combined), so increasing `--tb-mib` past `384` has `<0.2 s` ceiling. The dominant CPU costs are translated guest execution + QEMU helpers (`~24–28 s` wall), TCG codegen (`7.6–8.7 s`), and `ikernel` syscall handling (`~10–11 s` non-blocked syscall wall). Next: split `exec_s` into translated JIT vs QEMU C helpers and profile `do_syscall` hotspots in `SpringBoard`.

## Boot60 browser reporting checkpoint

- Added `report_boot60_browser.py`, distinct from the server regression report. It verifies raw/embedded receipt identity, explicit full-run/phase timing reference, ordered A/click/B timestamps, service liveness, zero exits and 30 s post-B soak. Reports operator wait without subtracting it and returns nonzero when over 60 s or invalid.
- Two focused reporter tests pass, covering exact limit/+1 ns and malformed/missing/stale/future/identity evidence. B01 cold replay is structurally valid and over budget.
- B02 cold live repetition completed: pre-staging start→A/click/B 87.808/93.539/96.964 s, operator wait 5.731 s, click→B 3.425 s; both bridges verified alive, soak complete. Warm observation is in progress. These measurements include operator scheduling and decoded-bitmap semantics, not compositor presentation.

## Boot60 browser observer live smoke and reduced profile cadence

- Added default-off `--browser-observe`, mutually exclusive with server Home observer. A separate browser module samples decoded pixels of the existing MJPEG image, compares the reference ROIs, waits 1 s for A, requires one trusted pointer click on Next, then waits 1 s for B. The normal MJPEG/input path remains active. Receipt records carry host monotonic timestamps, stream/generation and explicit limits: no compositor proof or exact decoded frame revision association.
- Browser references/output are explicit, bounded and loopback/same-origin restricted. Packaging includes the JS asset. Validator waits for the ordered browser evidence before its 30 s soak and records browser readiness separately from server readiness. Observer status now has a separate element to avoid being overwritten by normal panel status.
- B01 `/tmp/b60.s02.C4hbOr/B01` cold live smoke succeeded: A receipt 87.735 s, trusted Next click 117.248 s, B receipt 121.155 s from pre-staging full-run start. Operator wait 29.513 s is retained, not subtracted. Click→stable B 3.907 s. Prep before phase t0 0.105 s. Exit statuses zero, soak completed, both host bridges identity-checked alive before stop. This is a successful instrumentation smoke, not ≤60 s or full-service functional acceptance. B02 cold/warm repetition is underway.
- Integration before the separate status-node correction: 86 Python tests passed (2 opt-in skips), browser policy and existing pointer Node tests passed. Status correction then passed its focused Python/Node checks. Broader post-integration checks remain before final closure.
- Reduced sampler cadence 2 s is now configurable and recorded. P03/C03 finished: cold A 81.777/81.941 s (-0.200%), warm 72.388/71.872 s (+0.718%), within the 3% screen in this one pair. P03 covered cold 60.018 of 61.820 s, runtime/runqueue/residual 37.883/6.684/15.452 s; warm covered 52.015 of 53.748 s, 33.733/4.408/13.874 s. This does not erase the earlier one-second warm deviation or establish statistical bounds.

## Boot60 S02 repeated profiling and TCG evidence

- P01/C01/P02/C02 completed, all eight phases timing-valid. Profile-minus-control A deltas cold -0.125%/-0.263%, warm -3.564%/+1.031%. One warm pair exceeds the absolute 3% screen. Reduced-cadence P03/C03 is in progress.
- P02 whole F→A cold 63.690 s, covered 63.030 s: runtime 38.296 / runqueue 7.618 / residual 17.115 s. Warm 53.689 s, covered 52.030 s: 33.684 / 4.830 / 13.516 s. Cold main-thread runtime alone exceeds the proposed 35 s F→A budget. Residual remains unclassified.
- C02 cold A/B/U 82.839/86.869/87.786 s is one successful cold B under 90; other runs remain above 90, so acceptance remains open.
- D01 completed both phases. Counter files are under `PHASE/session/tcg-diagnostics/`; initial parent inspection missed one directory level. SpringBoard has 512 capped batches per phase, 524288 recorded translations each, batch elapsed sums 4.003 s cold / 3.881 s warm through A. These incomplete measurements are not total wall time. Absence of capacity events in capped files does not establish no flush.
- Local outputs: `build/boot60/s02-comparison.json`, `p02-profile-summary.json`, `d01-tcg-summary.json`. Added read-only TCG schema/PID analyzer and focused test. Browser/cadence changes remain pending integration and live smoke.

## Boot60 S02 P01 profile checkpoint

- P01 `/tmp/b60.s02.1qGhdL/P01` completed cold/warm with profile. Cold F/A/B/U 19.891/83.472/91.832/92.566 s; warm 18.944/71.682/75.864/76.033 s. Controls C01/P02/C02 are still running; profiling overhead has not been accepted yet.
- Added paired profile/control comparison with both positive overhead and absolute >3% deviation flags. Five-second bins remain conservative; a separate whole-window aggregate avoids discarding intervals crossing internal bin boundaries without interpolating them.
- P01 cold F→A 63.582 s, covered 63.019 s (99.11%): SpringBoard main runtime 38.858 s, runqueue 8.062 s, residual 16.099 s. Warm F→A 52.738 s, covered 52.011 s (98.62%): runtime 33.213 s, runqueue 4.305 s, residual 14.492 s. Residual is not attributed to a particular service or futex dependency.
- Local `build/boot60/p01-profile-summary.json` preserves bin and whole-window measurements. Seven analyzer/comparison tests pass, including identity continuity and crossing/boundary cases. No full-boot improvement claim.

## Boot60 S01 full-services live checkpoint and end-to-end timing

- F01 `/tmp/b60.s02.TJaktZ/F01` completed two full-service phases. Cold F/A/B/U 19.728/87.362/94.206/94.809 s; warm 18.599/73.355/76.943/77.354 s. Observer B-confirmed with soak. Both bridge records present before stop; viewer showed Home B and host Ethernet route. Internet/audio functionality was not independently established.
- Browser inspection during cold soak confirmed decoded Home B. A previous-page click started transition just as scheduled shutdown disconnected the viewer; this is not a completed interaction test or precise browser timing measurement.
- New validator instrumentation captures `full_run_start_ns` after preflight and before output creation/unshare/staging, `root_setup_start_ns`, and explicit cold/warm timing references. It requires both bridges alive in full-services mode and records identity-checked liveness evidence. F01 predates these extra fields.
- Validation: 66 tests passed with 2 opt-in skips. S01 remains open for new-field live verification and timed browser presentation with stable image matching and actual viewer gesture. Existing server readiness remains separate.
- S02 P01/C01/P02/C02 interleaved profile/control sequence is running. No speedup claim or candidate deployment.

## Boot60 S00 completed · three cold/warm overlays

- Local runs: `/tmp/b60.s00.ozJrHM/Y01`, `/tmp/b60.s00.RXJXlM/Y02`, `/tmp/b60.s00.0i33F4/Y03`; private Y 384/80, surface 128, 16 GiB and quota 16 CPUs. Separate validator invocation and fresh overlay per run; warm reuses only its own overlay.
- Cold F/A/B/U medians: 19.235 / 83.349 / 91.915 / 91.986 s; max U 100.973 s. Warm medians: 19.032 / 73.121 / 76.689 / 77.150 s; max U 77.415 s. Historical F/A/U drift stays under 5% in both phases. Cold interaction remains variable, with Y02 A→B 14.002 s.
- All six phases structurally valid, B-confirmed, 30 s soak, start/stop/collector exits zero, observer poll errors zero. Memory max/oom/oom_kill deltas zero throughout; Y01 cold sock_throttled delta 18 is recorded, not hidden. Whole-session cold shed/asd counts 99/11, 93/9, 89/11; warm 34/10, 34/10, 34/9.
- All three registry proofs preserve source hashes/pad-12 and produce pad-13 overlay. Binary hashes match recorded Y. Manifest/summary/health live in `build/boot60/s00-{manifest,summary,health}.json`. Y01 predates new host boundary fields; attribution is unknown. Y02/Y03 show zero active-session error-bearing collector samples, with failures confined to prestart/stopping.
- Y03 cold had a brief browser visual inspection after B; no input was sent and the tab was closed. This confirms rendering only. Later invocations added measurement-only host boundary fields, with service flags unchanged.
- S00 timing baseline is usable. S01 full-services run F01 is underway. Full-session/browser acceptance and S02 live profiles remain pending.

## Boot60 S02 analysis tooling checkpoint

- Added `summarize_boot60_baseline.py` for three distinct recorded cold/warm overlays, complete timing groups, historical median drift and recorded registry evidence. Missing or invalid phases are retained and prevent valid group statistics.
- Corrected half-open wchan window boundaries in the profile analyzer to avoid counting one snapshot twice. Runtime/wait totals cover contained intervals only and do not estimate uncovered edges.
- Validation: baseline helper 2 tests passed; profile analyzer 3 tests passed, including boundary regression. Existing T05a replay confirms actual schema, process/thread identity guards and incomplete sampling coverage.
- S00 Y01 and Y02 completed cleanly; Y03 cold A/B/U 83.349/91.915/91.986 s. A browser visual check after B showed the correct rendered second Home page; this is not browser timing evidence. Y03 warm remains in progress.

## Boot60 reporter validation follow-up

- All swipe attempts now require ordered dispatch/completion evidence before B. Fatal log signals and positive cgroup counters remain unhealthy even when watchdog evidence also exists. CSV explicitly labels the limited health scan.
- Validation: 28 reporter/profile/enrichment/health tests passed. Full browser presentation, watchdog baseline comparison and clean GPU shutdown are still separate open requirements.

## Boot60 S01 instrumentation checkpoint

- Added validator `--full-host-services` and phase `host_start_ns`, `host_stop_ns`, `host_stop_complete_ns`. Boundaries refer to session commands, not user Start or browser presentation.
- Health analyzer now attributes error-bearing sample intervals before, during and after session commands. Boundary overlap and missing legacy timestamps remain unknown; sample counts stay separate from request totals.
- Added S02 conservative five-second profile windows and post-run sourced milestone enrichment. Process observation is distinct from spawn, and uncovered sampling intervals remain unknown.
- Validation: 53 selected tests passed with 2 opt-in skips; subsequent health attribution passed 5 focused tests. Full integration verification follows.
- S00 first cold A/B/U = 83.029/91.407/91.723 s. Warm and repeat overlays in progress. Y binary hashes match; manifest at `build/boot60/s00-manifest.json`.
- S01 remains open for full-service live verification and browser presentation. No speedup claimed. Luna/Terra implemented bounded modules; parent reviews and manages host runs.

## Boot60 implementation checkpoint · reporting and health analysis

- Implemented `scripts/report_boot60.py`, reusing boot90 artifact validation with a separate 60-second evaluation. Requires real B readiness bound, ordered frame/input timestamps, explicit 30-second post-B soak, cold/warm phases and unique resolved run paths. CLI returns nonzero when any phase fails.
- Implemented `scripts/analyze_boot60_health.py`, a separate read-only JSON analyzer for whole-session shed/asd/watchdog/crash matching lines, GPU shutdown marker and cgroup memory events. Missing evidence stays unknown. Line counts include soak and do not identify independent incidents.
- Validation: 18 unit tests passed across the two new modules and existing boot90 reporter. Replayed all five T11 Y overlays: 10/10 structurally valid, 0/10 within 60 seconds. Local outputs are `build/boot60/t11-replay.csv` and `build/boot60/t11-health.json`.
- Limitations: reporter watchdog health remains unknown pending baseline comparison. GPU shutdown classification, per-event timing, browser presentation and full-service instrumentation remain open. These tools validate recorded artifacts and do not establish full-session acceptance or a boot speedup.
- Model allocation requested by user: GPT-6 Luna implemented reporter, GPT-6.1 Terra implemented health analyzer. Parent reviewed and tested integration. No new live boots in this checkpoint.
- Next: complete S00 live baseline and remaining S01 full-session instrumentation before S02 profiling. Preserve private 384/80 control. The rest of S00–S08 remains open in [the boot60 plan](LINUX_X86_BOOT_60S.md).

## Private mode phase 47: T06/T08/T09 closure, HEAD ikernel parity, and SOLID jetsam/priority policies (`cc695920`)

- **T06/T08/T09 completed & committed (`2dabff71`, `02d9c90d`):**
  - **T06 (`build/boot90/T06-taskset16.md`):** `taskset -c 0-15` eliminated cgroup throttling (`~51 s -> 2.6 ms` cold; `~36.9 s -> 0.2 ms` warm) but moved `A_confirmed` only `98.732 -> 97.344 s` cold (`-1.4%`) and `86.352 -> 85.815 s` warm (`-0.6%`), rejected.
  - **T08 (`build/boot90/T08-service-wait.md`):** `SpringBoard` main TID is 68.3–72.3% CPU-bound in `frame_encode -> A_confirmed` with no multi-second service-wait stalls after `t=29 s`; exposed that prior `pad-13` runs used stale `build/sealed-tsd-candidate/ikernel` (`Dec 30 18:55`, missing 5 `HEAD` kernel commits), causing `memory.events.max = 9,932` and `2.3 GiB` swap in Cold `t=49–65 s`.
  - **T09 (`build/boot90/T09-ab-and-preframe1.md`):** Across 8 runs, `A -> B` takes `11.4–14.7 s` (2–3 swipe attempts spaced `~4.1 s` while fresh frames still classify as A); Pre-Frame-1 (`18.8–20.9 s`) has deterministic `first_connected_s = 11.79–11.81 s` (`connection_generation=12`, lazy `hostlink::start()` on detached thread + `1.0 s` retry sleep in `panel_bridge.py:215`, non-blocking to guest frame production).
- **Root-cause fix for `HEAD` `ikernel` + `pad-13` (`cc695920`, `build/boot90/T10-head-solid-policies.md`):**
  - Baseline `HEAD` `build/linux-arm64/ikernel` (`82323d3a...`) + `pad-13` eliminated `memory.events.max` (`9,932 -> 0`) and swap (`2,297 MiB -> 0.0 MiB`) and improved `frame_encode` (`20.26 -> 18.14 s` cold, `18.47 -> 16.55 s` warm), but regressed `frame_to_A` by `+10 s` due to a continuous 9–10 s `SpringBoard` `futex_do_wait` stall at `t=41–51 s` (triggered 4 s before jetsam by `d0360f09`/`d688b2df` starving `chronod`, `PosterBoard`, UI `.appex/`, and core daemons at `nice 15`) plus host-vs-guest capacity unit mismatch in `shed_levels()` (`4 GiB` scaling inflating `severe_pct` `6% -> 11%` on a `16 GiB` cgroup) and `WidgetSheddingPolicy` bypass in `shed_tier()`.
  - Implemented 3 SOLID policies with TDD unit tests (`17/17` C++20 platform seam tests + `136/136` Python tests):
    1. `WidgetSheddingPolicy` (`kernel/widget_shedding_policy.h`, `tests/host/platform/widget_shedding_policy_test.cpp`): defers boot-protected Home/Lock Screen widget/poster `.appex/` extensions during the 120 s boot grace window while `pct >= critical_pct`.
    2. `JetsamCapacityPolicy` (`kernel/platform/domain/policies/jetsam_capacity_policy.hpp`, `tests/host/platform/jetsam_capacity_policy_test.cpp`): separates guest-scaled 4 GiB `memorystatus` reporting from physical host/cgroup 16 GiB capacity thresholds (`severe_pct = 6%`, `critical_pct = 3%`, `low_ram = false`).
    3. `ExecPriorityPolicy` (`kernel/platform/domain/policies/exec_priority_policy.hpp`, `tests/host/platform/exec_priority_policy_test.cpp`): prevents `nice 15` / E-core starvation of `chronod`, `PosterBoard`, core protected daemons, and boot-protected UI `.appex/` while retaining `nice 15` for true background E-core daemons.
  - **Verified 2-boot `PRIO` result (`/tmp/b90.exec-prio-fix.20261231/run`, `ikernel` `985d9a94...`, 16 GiB / 16 CPU, `--soak-after-b --refresh-registry --boot90-profile`):**
    - **Cold:** `frame_encode = 18.570 s` (`-1.69 s` vs CTRL), `A_confirmed = 97.679 s` (`-9.09 s` vs HEAD, `-1.05 s` vs CTRL), `B_confirmed = 111.111 s` (`-10.28 s` vs HEAD, `-2.48 s` vs CTRL), `memory.events.max = 0`, `swap = 0.0 MiB`, `MobileGestaltHelper` sheds = `0`.
    - **Warm:** `frame_encode = 17.791 s`, **`A_confirmed = 84.899 s`** (`-9.52 s` vs HEAD, `-1.45 s` vs CTRL — **5.10 s under 90 s!**), `B_confirmed = 99.805 s` (`-14.12 s` vs HEAD), `memory.events.max = 0`, `swap = 0.0 MiB`.
- **Rejected experiments (cleanly reverted back to `cc695920`):**
  - `BootDaemonSheddingPolicy` (`/tmp/b90.boot-daemon-policy.20261231/run`): deferring `installd`/`installcoordinationd`/`MobileInstallationHelperService`/`systemstatusd`/`MTLCompilerService`/`datamigrator` + guarding `tier 1` fast respawns regressed Cold `A_confirmed` `97.68 -> 108.68 s` (`+11.00 s`) and Warm `84.90 -> 88.89 s` (`+3.99 s`, throttling `56.1 -> 71.0 s`).
  - `ExecPriorityPolicy` Tier-B `nice 5` (`/tmp/b90.nice5-tierb.20261231/run`): improved Warm `A_confirmed` to `84.276 s` (`frame_encode = 16.70 s`) and Cold `A_to_B` to `5.358 s` (first-swipe success once settled), but regressed Cold `A_confirmed` `97.68 -> 109.64 s` (`+11.96 s`, throttling `56.1 -> 72.7 s`); reverted cleanly to `cc695920` (`ikernel` SHA256 `985d9a94...`).
- **T07 closed (`e9a17d05`, `build/boot90/T07-asd-daemon.md`):**
  - Added SOLID opt-in bounded diagnostic arg forwarding (`scripts/ikernel_diag_args_policy.py`, `scripts/test_ikernel_diag_args_policy.py`, `--ikernel-diag-args` / `IDROID_SESSION_IKERNEL_DIAG_ARGS`, 38/38 + 34/34 tests passed).
  - Bounded trace (`--only asd --log missing,path,caller,trap`, `/tmp/b90.t07-asd-trace.20261231/run/cold/ikernel.log:9797-9813`) proved `/usr/libexec/asd` aborts (`ns 1024 code 0x1: GS`, `0.44–1.58 s` CPU total before A) immediately after `securityd` (task 46) returns `-25291` (`errSecNotAvailable`) on Keychain `genp` query `com.apple.asd` / `asd.uuid.data.a` (`AppleKeyStore` selectors 7 & 11 are already implemented in `kernel/iokit.cpp:7901-7931`). Not an `ikernel` ABI bug; per T07 rules, not swallowed or faked.
- **T05a Breakthrough — BOTH Cold & Warm `A_confirmed ≤ 90 s` achieved (`build/boot90/T05a-tb256-bg96.md`, on `PRIO` `cc695920`):**
  - Root-cause finding: QEMU's `idroid_apply_process_tb_cap` checks `if (mib < 4 || mib >= 128) return;`, so `--bg-tb-mib 128` was a no-op (all 150 background daemons expanded to 256 MiB, hitting `15.90 GiB` and `121` `level 0..4` sheds in Cold). Switching to **`--tb-mib 256 --bg-tb-mib 96`** (96 < 128, so background daemons actually cap at 96 MiB while foreground `launchd`/`SpringBoard`/`backboardd`/apps get 256 MiB) eliminated `SpringBoard`'s TB capacity flushes without memory pressure:
  - **2-boot `BG96` result (`/tmp/b90.t05a-tb256bg96.20261231/run`, `--tb-mib 256 --bg-tb-mib 96`, `ikernel` `985d9a94...`, 16 GiB / 16 CPU, `--soak-after-b --refresh-registry --boot90-profile`):**
    - **Cold:** `frame_encode = 18.903 s`, **`A_confirmed = 86.074 s`** (`-11.61 s` vs `PRIO`, `-12.66 s` vs `CTRL` — **3.93 s under 90 s!**), `B_confirmed = 93.692 s` (`A_to_B = 7.618 s`, `-17.42 s` vs `PRIO`), `memory.events.max = 0`, `swap = 0.0 MiB`, `max_mem = 15.60 GiB`, `sheds = 104`, `thr = 50.57 s`.
    - **Warm:** `frame_encode = 18.446 s`, **`A_confirmed = 74.428 s`** (`-10.47 s` vs `PRIO` — **15.57 s under 90 s!**), **`B_confirmed = 82.012 s`** (`B_upper = 82.843 s`, `A_to_B = 7.584 s`, `-17.79 s` vs `PRIO` — **7.99 s under 90 s!**), `memory.events.max = 0`, `swap = 0.0 MiB`, `max_mem = 15.17 GiB`, `sheds = 51`, `thr = 33.26 s`.
  - **2-boot `B384` repeat (`/tmp/b90.t05a-tb384bg80.20261231/run`, `--tb-mib 384 --bg-tb-mib 80`, `build/boot90/T05a-tb384-bg80.md`):**
    - **Cold:** `frame_encode = 20.997 s`, `frame_to_A = 65.120 s` (`-2.05 s` vs `BG96`), **`A_confirmed = 86.117 s` (≤ 90 s)**, `B_confirmed = 93.955 s`, `memory.events.max = 0`, `swap = 0.0 MiB`, `max_mem = 15.25 GiB`, `sheds = 85` (down from 104).
    - **Warm:** `frame_encode = 18.707 s`, `frame_to_A = 55.718 s`, **`A_confirmed = 74.424 s` (≤ 90 s)**, **`B_confirmed = 81.328 s`** (`B_upper = 81.802 s`, `A_to_B = 6.903 s` — **8.67 s under 90 s!**), `memory.events.max = 0`, `swap = 0.0 MiB`, `max_mem = 15.08 GiB`, `sheds = 35` (lowest ever).
  - **T11 5+5 Interleaved Acceptance Gate (`build/boot90/T11-5x5-acceptance.md`, `build/boot90/T11-5x5-all.csv`, `/tmp/b90.t11-gate.20261231/{X1..Y5}`):**
    - Compared **X** (`sealed-tsd-candidate/ikernel` + `--tb-mib 128`) vs **Y** (`PRIO` `cc695920` `ikernel` `985d9a94...` + `--tb-mib 384 --bg-tb-mib 80`), `pad-13` refresh, `--boot90-profile` OFF, `--soak-after-b`:
    - **Cold (n=5):**
      - `A_confirmed`: X median `99.633 s` (`0/5 ≤ 90 s`) vs **Y median `86.156 s`** (`min 84.128 s`, `max 86.426 s`, **`5/5 ≤ 90 s` — PASS, `-13.477 s`**).
      - `B_confirmed`: X median `113.302 s` (`0/5`) vs Y median `94.720 s` (`min 92.598 s`, `max 95.413 s`, `0/5` — `+4.720 s` over 90 s).
      - `memory_events_delta.max`: X `9,365–11,445` vs **Y `0–0`** (`oom = 0`, `oom_kill = 0`).
    - **Warm (n=5):**
      - `A_confirmed`: X median `89.741 s` (`3/5`) vs **Y median `74.199 s`** (`min 73.524 s`, `max 78.108 s`, **`5/5 ≤ 90 s` — PASS, `-15.542 s`**).
      - `B_confirmed`: X median `102.625 s` (`0/5`) vs **Y median `78.561 s`** (`min 76.167 s`, `max 84.488 s`, **`5/5 ≤ 90 s` — PASS, `-24.064 s`**; `B_upper` `5/5`, max `85.469 s`).
      - `memory_events_delta.max`: X `0–3` vs **Y `0–0`** (`oom = 0`, `oom_kill = 0`).
    - **Health (20/20 phases):** `valid = 20/20`, `soak_completed = 20/20`, `poll_errors = 0`, `crash/segfault/fatal/panic = 0`, `watchdog` `0–2` (≤ X `1–2`).
    - **Live 1-boot visual check (`/tmp/b90.live-demo.20261231/run`, `Y` profile-OFF):** Cold `frame_encode = 20.130 s`, `A_confirmed = 87.722 s` (`≤ 90 s`), `B_confirmed = 97.030 s`, `memory_events_delta = {max: 0, oom: 0, oom_kill: 0}`, `poll_errors = 0`, `watchdog = 0`; all guest processes, scopes, and ports (`19601–19603`) verified stopped cleanly.
- **Next:**
  - **T11 PASSES** for **Cold A (5/5)**, **Warm A (5/5)**, **Warm B (5/5)**, and all memory/stability invariants; **Cold B (`94.720 s` median)** is the only remaining criterion `+4.720 s` over 90 s (plus manual UI smoke check on Y). Next: return to T04 on Y baseline targeting Cold `A -> B` (`8.3–9.6 s`, 2nd swipe retry) or Cold `frame -> A` to bring Cold B `5/5 ≤ 90 s`, and wire validated `384/80` TB sizing cleanly via SOLID config policy once Cold B passes.

## Private mode phase 46: Patch 22 Async GOTO_TB bring-up, QEMU LTO/PGO/Clang trials, and build cleanup

- **Patch 22 (`tools/linux_x86/patches/qemu-10.2-shared-tb-copy-goto-tb.patch`, `build/host-kernel-tools/qemu-copy-goto-tb/qemu-aarch64`):**
  - Replaced `4 | idx` exit tagging with `exit_imm_offset[2]` relocation (`movabs rax, (uintptr_t)tcg_splitwx_to_rx(tb) + i` patched in `idroid_pre_map_tb`), fixed `cpu_tb_exec` to handle `(ret & ~TB_EXIT_MASK) == 0` for `TB_EXIT_REQUESTED`, and kept `CF_PCREL` enabled in `curr_cflags` (`cflags &= ~(CF_NO_GOTO_TB | CF_NO_GOTO_PTR)`) after bisecting an 8s `/sbin/launchd` crash (`host fault signal 11`) caused by clearing `CF_PCREL`.
  - `PYTHONPATH=scripts IDROID_TEST_PRIVATE_FALLBACK_CHAIN=1 python3 -m unittest scripts/test_qemu_tcg_diagnostics.py` passed `3/3` (`1.958 s`).
  - 2-boot Async validation (`/tmp/idroid-async-patch22-pcrel-v1`, `--mode async --async-fallback-mode 2 --async-fd-ownership --tb-mib 128 --surface-mib 128`, 16 GiB / 16 cores) completed both boots cleanly (`exit 0`, `memory_events_delta.max = 0`): Cold `first_connected_s = 16.79 s`, `first_frame_s = 58.93 s`, `writer.stored = 106,584`, `cpu_throttled_usec = 51.85 s`; Warm `first_connected_s = 26.05 s`, `first_frame_s = 72.20 s`, `writer.stored = 43,145`, `shared_core.tb = 612,032,512 bytes`, `cpu_throttled_usec = 94.76 s`. Neither reached Home within 180 s (`max_frames = 1`), confirming `async` (`idroid_portable_tb` + `pre_map_tb` + cgroup throttling) cannot beat `private` on single-core `SpringBoard` throughput.
- **Private-mode QEMU compiler & PGO trials (`--mode private`, `--tb-mib 128`, `--surface-mib 128`, 16 GiB / 16 cores):**
  - **GCC 13.3 `-O3 -march=native -mtune=native` + `--enable-lto` (`qemu-native-lto-build`):** Warm `first_connected_s = 11.79 s`, `first_frame_s = 44.87 s`, `Home A = 166.83 s`, `Home B = 171.15 s`, `cpu_throttled_usec = 5.67 s`; Cold did not reach Home in 180 s (`first_frame_s = 43.90 s`). Regressed vs non-LTO `o3native-v1`.
  - **GCC 13.3 PGO (`qemu-pgo-gen-build`):** `qemu-aarch64` exits guest processes via `_exit()` in `exit_group`, bypassing `atexit` `.gcda` flushing (`find /tmp/qemu-pgo-data -name '*.gcda'` stayed at 4 host-init files).
  - **Clang 18.1.3 `-O3 -march=native -mtune=native` (`qemu-clang-o3-build`):** Cold `first_connected_s = 11.80 s`, `first_frame_s = 44.88 s`, `Home A = 128.76 s`, `Home B = 157.50 s`; Warm `first_connected_s = 11.78 s`, `first_frame_s = 43.87 s`, `Home A = 127.62 s`, `Home B = 141.53 s` (collector exited 1 on warm cleanup). Matches GCC `o3native-v1` (`Home A = 125.11 s` warm, `129.09 s` cold).
  - **1-boot timeline check (`/tmp/idroid-timeline-o3native-v1`, GCC `-O3 -march=native`):** `first_connected_s = 11.79 s`, `first_frame_s = 43.88 s`, `frame_2 = 49.91 s`, `Home A = 129.75 s`, `Home B = 152.53 s`, `cpu_throttled_usec = 21.26 s`.
- **Next toward <= 90 s:** Compiler flags alone hit a ~125 s floor (`qemu-native-o3-build`). Closing the remaining ~35 s gap requires eliminating the `21–27 s` cgroup CPU throttling (`12 P + 4 E` core capping under 1600% quota and fixing `/usr/libexec/asd` `GS` abort-loops) and profiling/reducing `SpringBoard` work between `frame_1` (`43.87 s`) and `Home A` (`125.11 s`).

## Private mode phase 45: diag-90s profile, -O3 -march=native QEMU, and 125 s Home A floor

- **`diag-90s-v2` (`/tmp/idroid-diag-90s-v2`, `--boot-metrics`, `--observe-home`, 16 GiB / 16 cores):** FIFO fix in `c585dc23` allowed clean `boot_milestones` (`frame_1 = 43.59 s`, `frame_2 = 49.48 s`, `Home A = 128.66 s`, `Home B = 139.21 s`, `collector_exit = 0`). `/proc` sampling confirmed `SpringBoard` stayed at `nice 0` and `chronod`/`trustd`/`audiomxd`/`identityservicesd` ran at `nice 15`, while `SpringBoard` itself burned `82.83` CPU-seconds in the `45..130 s` window.
- **`bgtb64-v1` (`--bg-tb-mib 64` + `MobileGestaltHelper` protected):** `MobileGestaltHelper` sheds `2 -> 0`, total sheds `188 -> 126`, `memory_peak_bytes = 14.37 GiB` (`memory_events.max = 0`), `Home A = 131.03 s`.
- **`appex15-v1` (tested demoting `.appex` and `dasd`/`geod`/`sharingd` to `nice 15`):** cut `cpu_throttled_usec` to `7.48 s` (`nr_throttled = 123`), but regressed `Home A` to `149.78 s` due to XPC wait on demoted daemons; reverted in `kernel/proc.cpp` and `scripts/idroid-x86`.
- **`o3native-v1` (QEMU built with `-O3 -march=native -mtune=native` on i5-13500):** Cold `first_frame_s = 44.87 s`, `Home A = 129.09 s`, `Home B = 148.43 s`; Warm `first_frame_s = 43.87 s`, `Home A = 125.11 s`, `Home B = 139.62 s`, `cpu_throttled_usec = 26.72 s`, `memory_events.max = 0`.
- **Conclusion toward <= 90 s:** CPU throttling (`76.3 s -> 26.7 s`) and cgroup swap thrashing (`15,477 -> 0`) are resolved, leaving `SpringBoard`'s single-thread QEMU TCG execution (`82.83` CPU-s after Frame 1) as the primary barrier between `125 s` and `90 s`.

## Private mode phase 44: chronod nice +15 / E-core placement, Async Patch 21 trial, and web timer

- **`chronod` priority (`kernel/proc.cpp`, `exec_affinity`):** demoted `/chronod` to E-cores and `nice 15` when `g_e_core_programs` and `g_qos_nice` are enabled (preserving `test_session_forwards_hybrid_core_placement_flags_to_ikernel`). `scripts/build-linux-x86.sh` passed 15/15 C++20 and 136/136 Python tests.
- **2-boot Private validation (`/tmp/idroid-private-chronod-v1`, `--tb-mib 128`, `--observe-home`, 16 GiB / 16 cores):**
  - Cold: `first_connected_s = 11.82 s`, `first_frame_s = 44.89 s`, `Home A = 129.33 s`, `Home B = 144.17 s` (`start_exit=0`, `stop_exit=0`, `collector_exit=0`).
  - Warm: `first_connected_s = 11.79 s`, `first_frame_s = 44.89 s`, `Home A = 129.75 s`, `Home B = timeout` (`cpu_throttled_usec = 28.32 s`, `memory_events.max = 0`).
  - Confirms Private mode is bounded by single-thread `SpringBoard` TCG translation/execution (~45 s to frame 1, ~125–130 s to Home A) rather than background daemon contention alone.
- **Async Patch 21 2-boot check (`/tmp/idroid-async-patch21-2boot`, `--mode async --async-fallback-mode 2 --async-fd-ownership`):** timed out with no frame in 240 s.
- **`/usr/libexec/asd` RCA:** `B_abort_with_payload` (`kernel/bsd.cpp`) `namespace 1024 code 0x1: GS` corresponds to a userspace `MobileGestalt` / `GraphicsServices` abort.
- **Web UI timer (`docker/idroid_web_panel/page.html`):** added `#run-timer` (`00:00.0`) overlay on `#stage`; `scripts/test_web_panel_bridge.py` passed 18/18.

## Private mode phase 43: E-core/appex nice +15 demotion, full 2-boot pass, and Patch 21 QEMU host gates

- **`RLIMIT_NICE 0` discovery:** `ikernel.log` showed `QoS niceness off: RLIMIT_NICE 0 would not let a thread back to nice 0`, disabling `g_nice_usable` on Ubuntu and leaving all 155+ background daemons at `nice 0`.
- **Fix (`kernel/proc.cpp`, `exec_affinity`):** when `threads::g_qos_nice` is enabled, demote `--e-cores` daemons and non-app `.appex` extensions to `nice 15` via `setpriority(PRIO_PROCESS, 0, 15)` (permitted even when `RLIMIT_NICE == 0`).
- **2-boot Private validation (`/tmp/idroid-private-nice15-v1`, `--tb-mib 128`, `--observe-home`, 16 GiB / 16 cores):** BOTH `cold` and `warm` passed cleanly (`start_exit=0`, `stop_exit=0`, `collector_exit=0`, `home_observation_outcome="b_confirmed"`):
  - Cold: `first_connected_s = 11.80 s`, `first_frame_s = 44.87 s`, `Home A = 125.35 s`, `Home B = 166.77 s`.
  - Warm: `first_connected_s = 11.81 s`, `first_frame_s = 44.89 s`, `Home A = 128.11 s`, `Home B = 139.55 s` (`Home A -> Home B = 11.44 s`), `cpu_throttled_usec = 28.20 s` (`cpu_nr_throttled = 236`, down from `59.88 s` in `cgswap-v2` and `50.67 s` in `ecores-v1`), `memory_events_delta max = 0`, `sock_throttled = 0`.
- **Patch 21 (`tools/linux_x86/patches/qemu-10.2-shared-tb-private-pc-goto-tb.patch`, `scripts/build-qemu-shared-experimental.sh`):** implemented `idroid_cflags_for_pc` clearing `CF_PCREL | CF_NO_GOTO_TB | CF_NO_GOTO_PTR` for private-only PCs in mode 2; built cleanly and passed 31/31 `test_qemu_*.py` (1 opt-in skip) with `IDROID_TEST_PRIVATE_FALLBACK_CHAIN=1`, though a 60 s guest boot check (`/tmp/idroid-async-patch21-v2`) showed `first_connected_s = 49.93 s` (async cold still slower than private `11.80 s`).
- **`scripts/validate_async_ui.py`:** fixed `bounded_artifacts` `mkdir(parents=True, exist_ok=True)` and added opt-in `--async-fallback-mode` / `--async-fd-ownership` flags.

## Private mode phase 42: measurement harness, cgroup-aware swap pressure, and E-core daemon placement (128 MiB TB)

- **Measurement harness (Step 1 of `LINUX_X86_BOOT_30S.md`):** added `--boot-metrics` (`boot_milestones`) in `scripts/collect_linux_x86_ui_soak.py`, integrated `--observe-home` / `--reference-a` / `--reference-b` / `retry_swipe_seconds=3.0` in `scripts/validate_async_ui.py`, and added synthetic labeled-image suite and boundary tests in `scripts/test_observe_private_home.py`, `scripts/test_validate_async_ui.py`, and `scripts/test_collect_linux_x86_ui_soak.py` (39 tests: 38 passed, 1 opt-in skip).
- **Cgroup-aware swap pressure (`kernel/proc.h`, `kernel/proc.cpp`, `tests/host/memoryswaptest.cpp`):** `shed_under_pressure()` now uses the finite cgroup `memory.max` as `swap_basis_kb` when `window.limited` is true and engages `swap_pressure_policy` before the 60 s grace period when `pct < ondemand_pct` and `swap_used_pct >= 15` (with `cgroup_limited` lowering `fg_daemon_pressure` swap threshold from 45% to 25%). Verified in `/tmp/idroid-private-cgswap-v2/cold` (`--tb-mib 128`, 16 GiB / 16 cores): `memory_peak_bytes = 15.04 GiB`, `memory_events.max = 0`, `sock_throttled = 0` (vs `15,477` / `15,448` in `gap54`), `first_connected_s = 12.82 s`, `first_frame_s = 45.95 s` (cold shader cache), `Home A = 130.48 s`, `Home B = 150.97 s`, `cpu_throttled_usec = 59.88 s`.
- **E-core daemon placement (`scripts/idroid-x86`):** expanded default `E_CORES` with `audiomxd,UserEventAgent,PerfPowerServices,locationd,passd,imagent,amsaccountsd,searchd,searchpartyd,asd,PosterBoard` (keeping `chronod` excluded per `test_session_forwards_hybrid_core_placement_flags_to_ikernel`). Verified in `/tmp/idroid-private-ecores-v1/cold` (`--tb-mib 128`): `cpu_throttled_usec = 50.67 s` (`nr_throttled = 300`), `memory_peak_bytes = 14.75 GiB`, `memory_events.max = 0`, `first_connected_s = 11.80 s`, `first_frame_s = 45.91 s`, `Home A = 128.93 s`, `Home B = 138.96 s` (-12.01 s vs `cgswap-v2`).
- **Build & host tests:** `scripts/build-linux-x86.sh` passed (15/15 C++20 platform tests, 136/136 Python tests).
- **Open issue:** `collect_linux_x86_ui_soak.py` still exits `-9` during `stop_collector` inside `validate_async_ui.py` after `stop`, blocking `--boots 2` warm-phase completion.

## Async writer phase 41: Private mode baseline (45.96 s) and Patch-20 CF_PCREL+GOTO_TB revert

- Patch 20 (`qemu-10.2-shared-tb-local-goto-tb.patch`) enabled `GOTO_TB` alongside `CF_PCREL` for non-precacheable TBs, passed all 8 `test_qemu_*.py` modules (31/31), and ran the 20M-loop microbenchmark in 19.9 ms (down from 246 ms on Patch 19). However, on the real guest boot (`/tmp/idgototb-V9w2Gl`), `ikernel` failed at 47 s with `host fault signal 11 pc 0x4bc590 lr 0x4bb708 addr 0xf600 (/sbin/launchd)`. `CF_PCREL` + `GOTO_TB` is unsafe in QEMU user-mode; Patch 20 was reverted from `scripts/build-qemu-shared-experimental.sh` and deleted.
- A fresh 1-boot Private-mode baseline (`/tmp/idpriv-60BNvn/private`, `--mode private`, `--tb-mib 128`, `--soak-seconds 30`, using `build/sealed-tsd-candidate/ikernel` and `build/host-kernel-tools/qemu-private-chaining/qemu-aarch64`) completed cleanly (`start_exit=0`, `stop_exit=0`, `collector_exit=0`, 0 OOM/`memory.max` events):
  - `first_connected_s = 12.81` s, `first_frame_s = 45.96` s (`45.45` s in `metrics.jsonl`), whole-cgroup CPU `903.63` s (`ikernel` `21.0` s, `gpu-host` `3.78` s; first GPU activity at `+19.4` s), `/usr/libexec/asd` `abort_with_payload` occurred 6 times.
- Next boot-time work toward a 30 s target splits into two tracks:
  1. Close the Async-vs-Private gap (87.41 s -> ~46 s) safely without `CF_PCREL + GOTO_TB` (e.g. testing `idroid_cflags_for_pc` clearing `CF_PCREL | CF_NO_GOTO_TB | CF_NO_GOTO_PTR` for private-only PCs together with Patch 19's zero-rejection `idroid_private_indirect_target`).
  2. Reduce Private-mode boot time (45.96 s -> ~30 s) by addressing guest boot-time waste (such as `/usr/libexec/asd` crash-loops and widget watchdogs) and `ikernel`/TCG translation overhead.

## Async writer phase 40: universal GOTO_PTR indirect chaining and map cache expansion

- Boot bottleneck analysis of phase-39 warm logs (`/tmp/idsealed2-No7fQW/async/warm/`) showed `gpu-host` sat idle for ~57s before first GPU activity and compiled pipelines in milliseconds, while guest translation/execution remained the bottleneck (e.g. `pid=4328`: `key_calls=2,097,152`, `key_success=329,527`, `translate=1,283,132`, `prehit=169,236`, `map_refreshes=1,933`).
- An initial per-PC `idroid_cflags_for_pc()` prototype regressed boot (`first_connected_s` 55.89/58.99s, `first_frame_s` 140.36/138.49s, `private_indirect_rejected=13,860,111` in `pid=5414`) and was discarded.
- Patch 19 (`tools/linux_x86/patches/qemu-10.2-shared-tb-private-chaining.patch`) replaces it with universal `GOTO_PTR` indirect chaining (mode 2 leaves `CF_NO_GOTO_PTR` unset for both portable/imported and local TBs, `idroid_private_indirect_target` accepts all non-NULL TBs, `cpu_tb_exec` sets `last_tb = itb` and returns `NULL` when `(ret & ~TB_EXIT_MASK) == 0`, key tags bumped to `IDPRE008`/`IDCRE008`, `IDROID_MAP_CACHE_MAX` raised from 2048 to 8192).
- Build & validation (`build/host-kernel-tools/qemu-private-chaining/qemu-aarch64`, SHA256 `30ea99041a284511c11c7bf518861302a83c10cca77aa37104dbb9963fc7b953`): 8 `test_qemu_*.py` modules passed 31/31 with `IDROID_TEST_PRIVATE_FALLBACK_CHAIN=1` (`translated_file_generation_fixture.c` `--repeat` cap raised from 4096 to 16384 to test >8192 VMAs).
- Protected 2-boot cold/warm guest trial `/tmp/idgotoptr-RIpb86/async` (16 GiB / 16 cores, `--tb-mib 128`, bg 64, mode 2, `IDROID_QEMU_FD_OWNERSHIP=1`, 120s soak each, no `--require-home-marker`): both cold and warm exited zero (`start_exit=0`, `stop_exit=0`, `collector_exit=0`, 0 OOM/`memory.max` events).
  - Cold: `first_connected_s=23.81` (vs 28.82s in phase 39), `first_frame_s=88.18` (vs 94.26s), `writer.stored=85,921` (0 errors/rejects), store `351,576,064` bytes, cgroup CPU `2,857.95` s.
  - Warm: `first_connected_s=25.07` (vs 31.12s in phase 39), `first_frame_s=87.41` (vs 96.52s, **-9.11 s**), `writer.stored=86,962` (0 errors/rejects), store `707,297,280` bytes (`172,679` slots: `135,178` `IDCRE008`, `37,501` `IDPRE008`), `1,719` positive `prehit` lines (top `147,310` prehits / `19,295` sent), cgroup CPU `2,403.29` s (vs 2,504.13s).
- Normal-runtime experimental options remain OFF.

## Async writer phase 39: sealed TSD memfds and versioned content-based identity

`kernel/loader.cpp` (`map_tsd_run`) now creates completed `ikernel-tsd` memfds
with `MFD_CLOEXEC | MFD_ALLOW_SEALING` (falling back to `MFD_CLOEXEC` on
`EINVAL`) and seals them with `F_SEAL_SHRINK | F_SEAL_GROW | F_SEAL_WRITE |
F_SEAL_SEAL` only after all page writes succeed, preserving `MAP_PRIVATE` COW
edits and legacy fallback. Mutable arena/surface memfds (`shm.cpp`,
`commpage.cpp`, `vm.cpp`) remain unsealed.
`tests/host/linux_x86/unit/test_tsd_memfd_sealing.py` (2/2) and
`scripts/build-linux-x86.sh` (15/15 C++20 platform tests, 136/136 Python tests)
passed.

Patch 17 (`tools/linux_x86/patches/qemu-10.2-shared-tb-map-epochs.patch`) built
cleanly (`build/host-kernel-tools/qemu-map-epochs/qemu-aarch64`, SHA256
`4a9930b763d89a85218935647850ef5b589f35a3756316b80bf1747d71dc85df`) and passed
24/24 (1 opt-in skip) across 7 `test_qemu_*.py` modules.

Patch 18 (`tools/linux_x86/patches/qemu-10.2-shared-tb-sealed-content-id.patch`)
adds versioned content-based identity (`IDCRE005`/`IDCRE006`/`IDCRE007`) ONLY
after verifying full `F_SEAL_SEAL | F_SEAL_SHRINK | F_SEAL_GROW | F_SEAL_WRITE`
protection and hashing the full memfd contents (<= 256 MiB) once per lease,
omitting `device`/`inode`/`mtime`/`ctime` while retaining `file_generation.size`,
`norm.image_offset`, `cpu_digest`, and actual `guest[256]` /
`idroid_guest_subset` code-byte checks. Unsealed, regular, and
`F_SEAL_FUTURE_WRITE`-only files retain `IDPRE00*` and full `file_generation`.

Build & host validation
(`build/host-kernel-tools/qemu-sealed-content-id/qemu-aarch64`, SHA256
`31af6cae2cc5fb8cef51fa03496e20bcd704f33ebff5ee639efb7fdff988c6c9`;
`build/sealed-tsd-candidate/ikernel`, SHA256
`bb4e6dc69f5ed918da67bf40e5cd478184aaa97594e5829b904772e283c16303`):
`tests/host/linux_x86/test_qemu_sealed_content_id.py` passed all 6 required
cases (cross-inode reuse, changed contents, unsealed & future-write-only
rejection, COW, fork/FD reuse, CPU-model separation); 8 `test_qemu_*.py` modules
passed 30/30 (1 opt-in skip); `test_session_async_tb.py` +
`IDROID_TEST_PRIVATE_FALLBACK_CHAIN=1` `test_qemu_shared_fd_lifecycle.py` passed
12/12.

Protected 2-boot cold/warm guest trial `/tmp/idsealed2-No7fQW/async` (16 GiB /
16 cores, `--tb-mib 128`, bg 64, mode 2, `IDROID_QEMU_FD_OWNERSHIP=1`, 120s soak
each, no `--require-home-marker`): both cold and warm completed with
`start_exit=0`, `stop_exit=0`, `collector_exit=0`, 0 OOM/`memory.max` events.
Cold: `first_connected_s=28.82`, `first_frame_s=94.26`, `writer.stored=92,601`
(0 rejected/errors), store `364,863,488` bytes, cgroup CPU `2,938.54` s. Warm:
`first_connected_s=31.12`, `first_frame_s=96.52`, `writer.stored=6,559` (0
rejected/errors, down from 89,792 in patch-15), store `389,447,680` bytes
(+24.58 MB vs +358.18 MB in patch-15), cgroup CPU `2,504.13` s (-14.8% vs
cold). Store `shared_core.tb` contained `95,079` slots: `75,761` `IDCRE007` and
`19,318` `IDPRE007`. Warm `ikernel.log` recorded `1,622` positive `prehit`
profile lines (top snapshot `169,236` prehits / `779` sent). Note: first-frame
latency (`96.52` s warm vs `94.26` s cold) did not drop in this single
non-UI-marker run, and normal-runtime experimental options remain OFF.

## Async writer phase 38: cold/warm complete; backing identity blocks promotion

Patch-15 cold/warm in `/tmp/idleas-n9oviy7h/async` both completed the manual
Home gate and 120-second same-stream soak, with stop/collector exits zero and
no observed SIGSEGV/OOM. Settings watchdog occurred in BOTH phases: stream
continuity is not full UI or performance acceptance. Warm first connection/
frame was 31.10/99.49 seconds; ~180-second whole-scope CPU 2,438.23 CPU seconds,
versus cold 2,427.07. This did not establish a warm-boot speedup.

Cold writer reported 103,923 successful stored requests; warm 89,792; errors/
rejections zero in both. The SAME store device/inode persisted across phases.
Actual size grew 415,309,824 -> 773,488,640 bytes (~737.63 MiB), without padding.
Cold memory.max delta was 244, sock_throttled 933; warm deltas were ZERO.
The warm raw counters inherited cold totals and must not be counted again.
Sampled profiles had prehits in 387 cold / 351 warm PIDs and positive submission
snapshots in 61 each. These are snapshot observations, not exact final totals.

Metadata-only cache analysis (no guest instruction bytes inspected):

- 178,241 records used exe_base=0; 5,117 / 5,481 used the two QEMU host load
  bases. Helper-address keys therefore account for only ~5.6% of this store;
  their ASLR restriction is not the dominant explanation for warm growth.
- All 81,965 warm-new non-helper records had a new image identity or PC relative
  to the cold prefix. Generation grouping found 81,956 cold and 86,984 warm-new
  records on device 1, with new inode numbers even for the dominant same-size
  backing groups. Metadata does not prove those groups have identical bytes.
- Live patch-16 inspection identifies matching-size `memfd:ikernel-tsd` objects.
  Sampled memfd F_GET_SEALS values were 1 (F_SEAL_SEAL only), NEVER the complete
  immutable mask. `loader::map_tsd_run` creates these private executable backing
  copies without MFD_ALLOW_SEALING. Do NOT ignore inode/generation or assume
  immutable contents merely because the guest mapping is private RX.

Evidence: `helper-key-metadata.json`, `warm-key-metadata-comparison.json`,
`file-generation-groups.json` in the phase-15 trial, and
`/tmp/idanon-dwty_ffj/sealed-file-observations.json` for live seal checks.

Next safe persistent-key work: first make ONLY completed TSD-copy objects
sealable/immutable, preserving later MAP_PRIVATE COW edits and legacy fallback.
Never seal mutable arena/surface memfds. Then consider a versioned content-based
identity ONLY after verifying full write/grow/shrink/seal protection and actual
content; retain ordinary mutable-file generation and actual code-byte checks.
Require tests for changed contents, unsealed/future-write-only rejection,
cross-inode reuse, COW, fork/FD reuse and CPU-model separation before guest use.
No such identity relaxation is implemented in this milestone.

Patch-16 cold UI validation is now running separately at
`/tmp/idanon-dwty_ffj/async`, with identical finite bounds and immutable staged
binaries. Normal-runtime experimental options remain OFF; native smoothness,
real-browser timing and performance promotion remain open.

## Async writer phase 37: early rejection of already-private anonymous TBs

Patch 16 rejects PAGE_ANON mappings in multi-store mode before CPU digest and
/proc normalization. They cannot satisfy the retained-backing-file contract
and already fell back to private translation. Single-store experimental policy,
file-backed keys, CPU/file-generation validation and chaining fences are unchanged.
This removes work from a rejection path; it does not enable shared anonymous code
or alter the portable dispatch policy.

All 21 mode-2 translated gates passed; default 20 plus opt-in skip passed.
The new original fixture executes 1,024 anonymous RX function pages, revisits them,
changes code through RW/RX, checks the new result, and checks packed records contain
no anonymous-PC publication. Ownership-enabled metadata mutation/warm reuse and
synthetic ikernel cold/warm/writer-down also passed. Full 16-patch source prepares
at fuzz=0. Tests/benchmarks contain original code only, no firmware.

A separate 4,096-page fixture, two visits plus SMC, profiling OFF, measured total
CPU in ABBA order: 0.347318 / 0.107275 / 0.116158 / 0.349892 seconds
(patch-15 baseline / patch-16 / patch-16 / baseline). Samples used private caches
and ran under concurrent guest load. This narrow result supports the removed
anonymous-key overhead, not whole-boot, app, writer-only or animation latency.
Evidence: `/tmp/idroid-anon-reject-bench-pf341so2/{manifest,result}.json`.

Firmware status before patch-16 guest testing:

- Ownership-only control `/tmp/idown-_9lhy16d/async` completed its stream soak,
  stopped cleanly, writer stored 28,015 requests with zero errors/rejections.
  Settings watchdog remains. First connection/frame 26.89/82.18 s; ~180-second
  CPU 2,353.38 seconds. This was not a UI/performance pass.
- Fork-lease candidate `/tmp/idleas-n9oviy7h/async` cold completed Home plus
  120-second same-stream soak and clean stop. First connection/frame 28.82/94.20 s;
  ~180-second CPU 2,427.07 seconds. Writer reported 103,923 stored requests,
  zero errors/rejections; actual file size 415,309,824 bytes (requests need not
  be unique records). Cold memory.max delta 244, OOM zero, sock_throttled 933:
  resource pressure prevents a clean performance acceptance claim.
- Host /proc confirms SpringBoard/backboardd now retain BOTH the ikernel lease
  at FD 2000 and core reader at 2002. A SpringBoard sampled snapshot had 307,155
  prehits and 28,148 submissions; these are cumulative samples, not final totals.
  This is working child publication/import, not just live descriptor numbers.
- Warm is still running in the SAME overlay/store generation. Its raw memory
  counters inherit cold's totals; assess phase deltas, not raw values. Cache has
  exceeded 700 MiB without padding/preallocation. Warm UI/soak remains pending.

Normal-runtime async/ownership/fallback options remain OFF. Correct ownership
has exposed portable dispatch and key-building costs; performance promotion is
still blocked. Patch-16 full UI trial is the next isolated gate.

## Async writer phase 36: retain exact backing leases across negotiated fork

The ownership-only firmware control `/tmp/idown-_9lhy16d/async` confirms that
SpringBoard, backboardd and Preferences keep their shared_core reader at FD
2002. However, the parent has an ikernel backing lease at FD 2000 and those
children do not. The fork callback explicitly closed all leases, making inherited
code mappings ineligible even though the reader/socket survived. Early sampled
profiles showed only three sending processes among 286 observed PIDs. CPU over
the ~180-second control window was 2,353.38 CPU seconds, and Settings ended in
watchdog. Its full observation is still in progress; do not call it a UI pass.

Patch 15 retains the child's exact inherited backing-object references ONLY
with negotiated ownership and an unsplit FD table. Linux fork preserves these
open-file descriptions and mappings. Map-key caches and per-PID counters are
still reset, producer reconnect stays separate, and every key still verifies
the backing generation before/after reading code. Legacy/split-table behavior
keeps the previous conservative lease reset. No CPU/file-generation guard,
external-TB chaining fence, or close/reuse invalidation is relaxed.

A strengthened regression fails against immutable patch-14 QEMU (two child
lease-preservation failures, child sent=0) and passes after patch 15. It checks
child TB submission BEFORE any fresh file mapping, retained lease CLOEXEC,
new-object lease creation, close/reuse, dup replacement, range/split/CLOEXEC,
and 1024/2001 FD limits. Timeouts now kill the complete fixture process group
and core dumps are disabled. All 20 mode-2 translated gates passed; default
19 plus opt-in skip passed. Ownership-enabled warm/file-metadata mutation
generation test passed; ownership-enabled synthetic ikernel cold/warm/writer-
down passed. Full 15-patch source applies at fuzz=0 and matches the build.

Next gate: a fresh protected firmware overlay using patch 15, compared with
the ownership-only control. Retained cache resources can still expose portable
dispatch costs; correctness does not establish launch/animation performance.
All experimental normal-runtime defaults remain OFF.

## Async writer phase 35: explicit live FD ownership, host gates passed

Patch 14 introduces an optional read-only, versioned substrate FD query, with
one C-compatible protocol header shared by kernel and QEMU build. Kernel exec
housekeeping keeps only descriptors confirmed currently owned; it caches
capability availability, never per-FD membership. Unknown/failed queries are
unowned and preserve errno. Native/older substrates continue without the feature.
The optional contract is documented in `docs/contracts/substrate.md`.

`IDROID_QEMU_FD_OWNERSHIP=1` is default OFF and only available with async mode.
Readers/producers are moved with F_DUPFD_CLOEXEC to free slots >= 2000;
backing leases are duplicated directly there. Numeric range alone grants no
protection. Relocation failure retains legacy unprotected handle behavior;
lease allocation failure rejects caching of that mapping. Existing successful
close/dup/close_range forget hooks and split-table invalidation are unchanged.
Queries and registry mutation serialize under QEMU's mmap lock. Ordinary high
guest FDs and borrowed log/profile FDs are never claimed by the query.

Host validation: all 20 mode-2 translated gates passed, including the new real
kernel-adapter fixture. It checks fork cleanup, reader/producer preservation,
fresh backing leases, actual child TB submission after cleanup, close/reuse,
dup replacement, close_range, table split, CLOEXEC-only, feature OFF, and
RLIMIT_NOFILE 1024/2001 graceful failure paths. Default gates passed 19 plus
the intentional private-fallback skip before the final strengthened fixture;
the strengthened ownership fixture also passed. Native adapter capability,
errno/reuse/fork tests and existing exec/spawn cleanup tests all passed (3).
Static arm64 kernel built, and synthetic ikernel cold/warm/writer-down passed
with ownership enabled. Full 14-patch prepare applies at fuzz=0 and matches the
incremental source; manifest includes the shared protocol-header hash.

This establishes a correctness candidate, not a performance promotion. Retaining
child handles also retains portable/no-chaining costs and may increase cache
traffic/RAM; real firmware testing must keep finite resource and cache bounds.
No production runtime option has been enabled. Full UI/soak is the next gate.

## Async writer phase 34: spawn snapshot candidate passed guest validation

Candidate `9bc41aa1` ran at `/tmp/idfds-_04ijz10/async` with the same protected
source/private overlay, finite 16 GiB/16-core bounds, matched GPU pair, QEMU
and 128/64 MiB policy as phase 32. Settings tap near 217 seconds produced
black content at 20 seconds and visible General at 30 seconds. General
scrolling and Battery navigation visibly worked; Preferences was not observed
to terminate. Battery history still showed a spinner. This is an interaction
check, not a native-smoothness or complete Settings-service acceptance test.

Home plus 120-second same-stream soak passed, stop/collector exits zero.
No observed SIGSEGV/rejected indirect target; memory.max/OOM deltas zero;
writer stored 21,995 with zero rejected/errors. Metrics: 342 samples,
2,105,674 bytes. Test scope became inactive and ports 31880/31242 were free.
First connection/frame: 21.81/55.93 seconds, effectively unchanged from the
previous pilots. Whole-scope 180-second CPU was 1,775.40 CPU seconds, inside
the prior 128/64 range (1,689.37–1,859.31). No measured whole-boot improvement
is established by this single candidate run.

A separate original fixture embeds the old/new production sweep bodies with
stub subsystem bookkeeping and real Linux descriptors, 500 iterations under
private QEMU, no firmware and no fork cost. ABBA total CPU seconds were
0.129743 / 0.025374 / 0.028182 / 0.130487 (baseline/candidate/candidate/baseline).
This verifies reduced empty-slot work in that narrow fixture; it does not
measure complete kernel cleanup, async writer cost, app latency or animation.
Evidence: `/tmp/idroid-fd-sweep-bench-3owdp1ty/{manifest,result}.json`.

The kernel optimization keeps the existing ownership/close policy; translator
cache FD loss remains open. Async/fallback/larger-cache options remain OFF
in normal runtime. Next substantial gates remain the explicit descriptor
ownership contract, interleaved writer-policy A/B, real-browser input timing,
and widget GPU refusal RCA. The local GPU upstream trees have existing dirty
fixture/submodule state; preserve it when preparing any future GPU work.

## Async writer phase 33: avoid empty-FD work in spawn cleanup

The CLOEXEC_DEFAULT spawn path previously attempted cleanup of every descriptor
number 0–1023, then scanned /proc for higher descriptors. Under translation this
adds many unnecessary close attempts to every spawn. A small host-FD snapshot
helper now enumerates actual open descriptors, excludes its own directory FD,
and only supplies a complete snapshot. EINTR retries; partial/error reads leave
the caller's output unchanged and take the existing low/high sweep fallback.
The original close_unlisted policy and internal/keep-FD checks are unchanged.
Both forked spawn and SETEXEC reach this point after other guest threads ended.
This does not implement translator FD ownership or preserve child cache handles.

Host validation runs the actual production sweep body, with real low/high FDs
(including 1400–1800), kept/inherited and internal descriptors, SETEXEC hooks,
directory-open failure, interrupted/partial reads, descriptor reuse and fork.
The fixture makes three close attempts on the fast path versus over 1,000 on
fallback. All 16 native/translated combinations passed, as did the existing
exec-CLOEXEC reconciliation test. Static arm64 kernel build passed; synthetic
ikernel cold/warm/writer-down test passed. These are not full firmware ABI tests.

An isolated firmware candidate is staged for `/tmp/idfds-_04ijz10/async`, using
the same QEMU and 128/64 policy as phase 32. Kernel SHA256:
`f732ccb289a9d43dff4fce2bb754557568b41929c5fdcb30b2fac5b0eab66a1b`.
Baseline binary is retained in ignored `build/spawn-fd-baseline/ikernel`
(SHA256 `7100bde9773ab70688fd8acf20d7c2020b153885f0ad1a1c78c5204709c78a7e`).
Guest launch/soak and performance acceptance remain pending. Normal runtime
configuration has not changed; no firmware files are committed or restaged.

## Async writer phase 32: repeated Settings launch and interaction passed

Fresh cold repeat `/tmp/id128r-rc4wu5kt/async` used the identical patch-13
candidate and 128/64 MiB policy. Settings tap was submitted near 217 seconds
after collector launch, close to the first 128 MiB pilot. Its 20-second image
was black; the 30-second image visibly rendered General. This makes two
successful Settings cold launches in two isolated 128/64 pilots, versus the
failed 64 MiB launches. This is encouraging evidence, not randomized causal
proof or native-performance acceptance. General scrolling visibly moved the
content, and the Battery page rendered after a subsequent tap. No settings
switches were changed. Battery history still showed a spinner.

| Full-private diagnostic | Whole-scope CPU, ~180 s | Settings | 120 s stream soak |
| --- | ---: | --- | --- |
| 64 MiB repeat, phase 30 | 1,751.05 CPU s | watchdog | pass |
| 128/64 pilot, phase 31 | 1,859.31 CPU s | General visible between 30–45 s | pass |
| 128/64 cold repeat | 1,689.37 CPU s | General visible between 20–30 s | pass |

CPU variation is substantial; no claim that increasing the cache reduces
whole-boot CPU follows. Repeat first connection/frame: 21.86/55.98 seconds.
Stop/collector exits zero, no observed SIGSEGV or rejected indirect target,
memory.max/OOM deltas zero; writer stored 22,019 with zero rejected/errors.
Metrics stayed 2,109,868 bytes for 342 samples. Scope became inactive and both
test ports (31880/31242) were free after cleanup. Source firmware stayed behind
the runner's read-only mounts and only disposable overlays received writes.

The General swipe's 10-second observation contained 76 unique panel
publications: inter-publication median/p95/max 17.14/161.99/985.40 ms; JPEG
encode p95 7.08 ms, encoder queue p95 0.10 ms. This window includes idle or
unrelated frames and is NOT input-to-glass or browser presentation timing.
Evidence and exact scope: `cold/general-swipe-panel-window.json`. The visible
scroll checks support delivered gestures, not smooth continuous animation.

Remaining gates / next work:

1. Keep async, private fallback and larger-cache policy OFF in normal runtime.
   Run interleaved repeated 64/128 trials with fixed interaction timing and
   isolate writer-on/off from the broader shared-cache policy before promotion.
2. Fix the translator/kernel descriptor-ownership contract with explicit
   lifecycle tests. Spawn cleanup still loses child cache handles; private
   fallback limits the penalty but does not restore child publication/import.
   A 1 GiB file cap is a ceiling, not a growth target; do not fill/preallocate
   it merely to make the reported cache size larger.
3. Investigate widget GPU failures separately with the matched host/library
   pair. Phase-31 logs still show ASTC4x4LDR conversion refusal and a
   `primitive_color_fragment` pipeline refusal, plus widget watchdog restarts.
   Their coexistence does not prove the ASTC refusal caused the pipeline error.
4. Real-browser pointer/idle-reconnect acceptance and input-to-glass animation
   measurement remain open. API gestures, publication metrics and these short
   soaks do not satisfy native smoothness, full UI endurance, or a P3 gate.

## Async writer phase 31: 128/64 MiB pilot opened Settings; repeat required

Protected trial `/tmp/id128-3yah1ujt/async` used `--tb-mib 128`, background
cap 64, fallback mode 2, the same finite resources/GPU/source protections.
QEMU SHA256: `2dee42faf8dc1cf22e7153827061b39a925a097ca00e1b6e2c11103aebbdac8d`.
Snapshots confirmed the policy actually applied: 181 profiled processes had
67,108,819 usable bytes, four had 134,213,587 at the early observation.
SpringBoard (namespace PID 180) reached flush count 16 at 4,194,304 key calls,
versus 31 at that key-call milestone for the 64 MiB pilot (PID 179). Counts
include inherited history and all flush causes, not just capacity exhaustion.

Settings opened successfully in this pilot: sample at 30 seconds after tap
was still black; the 45-second sample visibly rendered General. Preferences
remained alive (namespace PID 5177) and used 134,213,587 bytes. Its 2M-key
snapshot had nine flushes versus 17 for the failed 64 MiB launch. A subsequent
Battery tap visibly switched content between the 3- and 6-second samples.
The battery history spinner remained; this does not verify that service or
establish input-to-glass latency. Launch/navigation are still far from native.

Home plus 120-second same-stream soak passed; stop/collector exits zero, no
observed SIGSEGV/rejected indirect target, memory.max/OOM deltas zero. Writer
stored 21,980, rejected/errors zero. Metrics: 343 samples, 2,105,254 bytes.
First connection/frame 21.81/55.93 s. CPU over 180.06 seconds was 1,859.31
CPU seconds, higher than the 64 MiB repeat (1,751.05); do not claim overall
CPU improvement from the larger cache. Normal runtime options remain OFF.

A fresh cold overlay repeat, identical candidate/settings, now runs at
`/tmp/id128r-rc4wu5kt/async` to test whether Settings launch is repeatable.
This is not acceptance of the async feature or a default cache-policy change.
The three existing opt-in TCG trace diagnostic tests also passed on patch 13.

## Async writer phase 30: repeated soak passed; background-cap bug fixed

`/tmp/idfc-xuuczhmt/async` completed the Home gate and 120-second same-stream
soak, with stop/collector exits zero. First connection/frame: 21.87/55.99 s;
180-second whole-scope CPU: 1,751.05 CPU seconds (previous mode-2 pilot
1,666.98). These two sequential pilots support investigation, not a controlled
writer-only A/B. Compacted metrics remained 2,038,326 bytes for 351 samples and
200 unique fresh frames. Five collector API errors include shutdown sampling;
the runner observed zero poll errors. Writer stored 21,985, rejected/errors zero;
memory.max/OOM deltas zero. Settings still failed launch/watchdog. SpringBoard
PID 179 snapshots showed 67,104,723 usable bytes and flush count rising to 62
by its 8M-key-call snapshot. Flush counts include pre-fork history and all flush
causes; this does not isolate capacity flushes or establish the watchdog cause.

Before a larger foreground-cache trial, a new translated role fixture exposed
that the existing background cap changed total_size without updating the actual
context: it compared code_gen_buffer to start_aligned, although QEMU moves region
zero past its generated prologue. Background and near-match names incorrectly
retained the 128 MiB context. Patch 13 now compares against after_prologue,
subtracts its offset from usable size, refuses unexpected context layouts or
already-used space beyond the proposed highwater, and holds QEMU's mmap lock
around shrink to serialize with user-mode translation. No region is expanded
or unmapped. Default background capping remains OFF; shrink cannot restore a
larger region inherited from an already-capped parent.

Validation after the fix: 19 mode-2 translated gates passed; default 18 plus
the fallback opt-in skip; full 13-patch series applies at fuzz=0. The behavioral
role test checks launchd/SpringBoard/Preferences retain 128 MiB, background and
SpringBoardX shrink to 64 MiB, disabled policy retains 128 MiB, and background
shrink succeeds with a concurrent translated worker. Runner/collector all 20
passed including user namespace; synthetic ikernel passed. The new end-to-end
collector regression verifies repeated 200-entry rolling windows stay within
the byte bound and preserve counters without mutating the API payload.

## Async writer phase 29: measure actual TCG capacity before changing limits

Patch 12 adds `tcg_thread_capacity_bytes` and `tb_flush_count_inherited` to
opt-in profiler snapshots only. The first reports the calling thread's usable
TCG region, not cache-file size; the process-wide flush counter includes history
inherited at fork and must be compared within one PID's observation window.
This adds no per-TB clocks or counters and changes no capacity/foreground policy.
The complete 12-patch series applies at fuzz=0 and matches the incremental build.

Translated gates passed: mode 2 all 18; default 17 plus the intentional fallback
skip. A new behavioral check requests 16 and 32 MiB, verifies usable capacity
within the expected size and confirms the observed increase. Existing CPU-model,
file-generation, SMC/remap and FD/fork gates remain intact.

Replaying phase-28 metrics with frame compaction reduces JSONL from 16,767,437
to 3,336,271 bytes while retaining all 528 fresh identified frames. Writer final
counters for that failed-soak diagnostic were 22,004 stored, zero rejected/errors.
A fresh protected 64 MiB mode-2 trial with capacity snapshots and bounded compacted
metrics starts at `/tmp/idfc-xuuczhmt/async`; soak and UI acceptance are pending.
No production option has been enabled. Luna and Terra exhausted their session
credits; root continues validation without additional agents.

## Async writer phase 28: mode-2 guest interaction; collector bound found

The protected mode-2 diagnostic `/tmp/idff-n4as39lj/async` reached its first
connection/frame at 21.80/55.92 seconds. Whole-scope CPU over 180.06 seconds
was 1,666.98 CPU seconds, versus 2,112.8 for the earlier routed-profile
control and 1,876.0 for mode 1. These are sequential single-run diagnostics,
not randomized repeated A/B or isolated writer cost. The same 64 MiB TCG,
16 GiB/16-core bounds, matched GPU pair and read-only source protections apply.

Visual checks confirmed forward and reverse Home paging at y=.585, including
the web button endpoints .82/.18. Files rendered the Recent view after tap;
the Browse control visibly selected, but its content had not switched at the
four-second snapshot. Settings did not finish launch: Preferences PID 326
was terminated by runningboardd (watchdog). This is not native UI acceptance.
No SIGSEGV or rejected private indirect target was observed; memory.max/OOM
counters remained zero. Production async and fallback options remain OFF.

The run is NOT a soak pass: after 564 collector samples the 16 MiB JSONL
bound was reached, before completing the manually started 120-second soak.
Session stop returned zero; collector exit 1 correctly failed the gate.
The API's rolling frame history was redundantly serialized on every poll.
The collector now records each identified frame once while retaining summary
statistics, epoch identity, total frame counters and the existing byte bound.
Rows explicitly mark compacted history and report the original window count.
Repeated idle polls and reconnect identity are covered by a regression test.
Runner/collector checks: 18 passed, one user-namespace opt-in test skipped.
Repeat the firmware soak with this bounded collection fix before acceptance.

## Async writer phase 27: direct fallback guest result; full-private gate passed

The mode-1 guest (`/tmp/idfb-58nwsf47/async`) completed Home plus 120-second
same-stream observation and clean stop/collector exits. No SIGSEGV appeared;
memory.max/OOM deltas were zero; writer received/stored 22,014, rejected/errors
zero. First connection/frame: 22.86/61.02 seconds, versus 23.88/73.16 for the
routed-profile control. Approximately 180-second whole-scope CPU fell from
2,112.8 to 1,876.0 CPU seconds (~11.2%). This is one sequential diagnostic
before/after, not repeated randomized A/B or isolated writer causality. Home
observation timing is manual. Settings still ended in watchdog, and paging
was not conclusively verified in this run. No native-smoothness claim follows.

Separate patch 11 extends the experimental option with mode 2. Only AFTER
the irreversible cache-loss latch, it restores ordinary private user-mode
PC policy and indirect lookup. The existing live-cache portable policy is
unchanged. Helper lookup still uses curr_cflags; an explicit target guard
rejects every external/imported or no-goto/PC-relative TB before indirect
entry. Private code is never published; mode-2 pre-latch keys use IDPRE007
(mode 1 IDPRE006, default IDPRE005). The corrected private NULL-exit semantics
from patch 10 remain required. This is not global chaining of shared code.

Indirect telemetry is sampled once per 1,024 successful target checks using
a thread-local tick; summaries report private_indirect_samples, not exact
hit totals. Fork resets ticks/counters. No per-execution atomic increment is
needed on the normal successful profiling path. The target fence remains
active regardless of profiling. All options remain default OFF.

Host validation: 17 mode-2 translated gates passed; the strengthened FD fixture
also passed SMC, fixed remap of RX code, indirect-call computation, warm import
before loss, private links afterward, nonzero guest_base rejecting old records,
and descriptor reuse/fork. Mode 1 passed all 17; default passed 16 plus the
intentional opt-in skip; synthetic ikernel passed; five repetitions of FD
range/loop/dup/fork passed on the final mode-2 source. Full series applies
at fuzz=0 from `/tmp/idroid-private-full-prepare/qemu-shared-run.f6WDP3/source`.

A separate original 2M indirect-call fixture, profiling OFF, measured CPU
seconds in order 0/1/2/2/1/0: 0.200/0.098/0.084/0.075/0.090/0.205.
These are narrow synthetic results under host test load, not UI latency.
Evidence: `/tmp/idroid-full-private-bench-enunm1zl`. Earlier per-call telemetry
biased the diagnostic call benchmark, so no speed claim uses those timings.

A fresh mode-2 firmware diagnostic now runs at `/tmp/idff-n4as39lj/async`,
with the same protected source/disk, GPU pair, 64 MiB TCG, 16 GiB/16-core
bounds and finite deadlines. Candidate SHA256:
`1d6fae9e455dc8baadbb4085cf674e84de0692979b203f5ac1854e246a0ef805`.
Guest acceptance remains pending; normal runtime async/options are OFF.

## Async writer phase 26: safe private fallback after descriptor loss (opt-in)

Routed-FD profiling (`/tmp/idpf-vxq0_0v0/async`) exposed 312 processes in
2,554 snapshots/summaries. SpringBoard reached a snapshot of 8,388,608 key
calls with zero successes/lookups/prehits/submissions; several other major
daemons had the same zero-success pattern. This supports the FD-loss/private
fallback diagnosis rather than synchronous writer cost in those processes.
The run reached Home, passed 120-second stream observation and cleaned up;
writer received/stored 21,904, rejected/errors zero; memory.max/OOM deltas zero.
The attempted exact old-button endpoint gesture was not visually confirmed;
paging acceptance still needs a repeated next/previous guest check.

Patch 10 adds DEFAULT-OFF `IDROID_QEMU_PRIVATE_FALLBACK_CHAIN=1`. If guest FD
operations destroy both reader and producer handles, it latches permanently
into private compilation for that process and descendants. It never reconnects
or reopens stale handles, stops creating file leases/publishing/importing,
and retains the existing FD invalidation, CPU-model and generation gates.
CF_NO_GOTO_PTR stays set. Direct links are allowed only between local private
TBs with neither endpoint marked no-goto or in an imported range. Existing
portable/imported mappings remain intact and unpatched. Enabled-mode cache
keys use IDPRE006, leaving default keys at IDPRE005. Profiling counts newly
patched private edges separately and resets that count at child fork.

The first host prototype FAILED the existing FD-close-loop test (SIGSEGV)
and was never enabled on firmware. Root isolated its cause: ordinary private
indirect-return exit `ret=0` was mistaken for a portable exit and assigned
`last_tb=itb`, permitting a nonexistent jump slot to be patched. Portable
fallback handling is now restricted to no-goto TBs; normal private NULL exits
retain upstream semantics. After this fix, all 17 opt-in translated tests
passed, default mode passed 16 plus the intentionally opt-in skip, synthetic
ikernel passed, and five repetitions of range/loop/dup/fork checks passed.
A strengthened warm-code regression verifies real prehits BEFORE descriptor
loss, successful new private links AFTER it, correct computation through an
indirect call, and intact reused descriptors across fork.

Original range-work fixture ABBA CPU seconds (same binary, 20M additions):
option OFF 0.313/0.300, ON 0.050/0.045. Its warm enabled run executed 635
import hits before fallback and created private links afterward. This narrow
fixture demonstrates benefit without claiming whole-guest/native speed.
Evidence: `/tmp/idroid-private-fallback-bench-jtxtg5sz`; failed-prototype debug
is `/tmp/idroid-fallback-debug-uapjn9k3` (no firmware involved).

An isolated one-boot firmware diagnostic is now running at
`/tmp/idfb-58nwsf47/async`, with 16 GiB/16-core caps, read-only source/disk,
profile fd 1000, finite deadlines and original matched GPU pair. Candidate:
`b92b94bca59c8a5d79b2bbbf58e22dc7a6ab2697009756c3cf0a341d64d14507`.
Guest acceptance is PENDING. Production async and this option remain OFF.
This prevents wasted portable-mode cost after failure; it does NOT restore
cache ownership/benefit in daemon children. A correct ownership protocol is
still required; moving descriptors high alone fails CLOEXEC_DEFAULT scanning.

## Async writer phase 25: cache-policy CPU cost and daemon FD loss identified

Luna supplied separate opt-in profile patch 9, applied after the existing
series at fuzz=0 with a manifest hash. Root reviewed/built it and added a
translated fork regression. Profiling is default OFF, samples 1/1024 key and
lookup calls, and separates monotonic elapsed from thread CPU nanoseconds
with independent sample counts. Inclusive key timing covers normalization
and generation checks; it is not standalone generation cost. Up to 20
power-of-two snapshots plus an exit summary are emitted per process; relaxed
loads/writes may be noncoherent or out of order. Child counters reset at fork,
lookup errno is preserved, and no compatibility or eligibility gate changed.

An original 20-million-iteration ARM64 two-block loop isolated an important
cost WITHOUT firmware or a running writer (AB/BA): private 0.030/0.034 CPU s,
private `-d nochain` 0.319/0.309 s, async writer absent 0.556/0.556 s. This
shows writer I/O is not necessary for the slowdown. Source confirms portable
mode globally sets CF_NO_GOTO_TB and CF_NO_GOTO_PTR; the feature also enables
PC-relative translation. The probe does not isolate every flag or quantify
their contribution to full boot. Evidence: `/tmp/idroid-chain-probe-kznofdeh`.
Do NOT simply restore indirect chaining: imported-code exits have special
return semantics and shared mappings must remain immutable/unpatched.

The first profile guest (`/tmp/idp-a8qkkj0w/async`) reached Home, passed its
120-second same-stream observation and cleaned up (both exits zero; scope
inactive). Preferences-specific trap/os_log showed startup making progress,
then runningboardd killed Preferences with watchdog; no single blocking cause
is yet established. This logging run is not a timing acceptance cohort.
Only launchd/one short child profile appeared. Targeted `/proc` inspection
showed daemon stderr at `/dev/null` (launchd fd 2 had also been reused), while
kernel log fd 1000 stayed valid. Launchd retained `shared_core.tb`, but
SpringBoard/backboardd/audiomxd did not. Kernel CLOEXEC_DEFAULT scans both low
and high descriptors and excludes only known internal ones, so merely moving
cache FDs high is NOT a complete lifetime fix. The existing cache invalidation
hooks intentionally fail closed when descriptors are reused; do not remove them.

The profiler now supports an explicitly supplied writable log FD via
`IDROID_QEMU_SHARED_TB_PROFILE_FD` (default stderr). It borrows, never owns or
duplicates that FD; output uses one bounded formatted write, preserves errno,
and falls back only on EBADF. This lets a test wrapper use existing protected
ikernel log fd 1000. Root fixed a DEVNULL test-helper assumption and a compile
warning. All 16 translated tests now pass, including FD routing/fallback,
CPU-model/file-generation/map/fork/FD lifecycle; synthetic ikernel also passed.
Prepared source: `/tmp/idroid-profile-final/qemu-shared-run.SALFNP/source`.
The updated routed-FD candidate still needs a full guest profile. Production
async is OFF; store recovery/chaining behavior remains unchanged at this stage.

## Async writer phase 24: restore ordered WebSocket input after idle close

A separate frontend defect was reproduced in the production page script:
the server closes an idle input WebSocket after 30 seconds, but a clean idle
close did not reconnect it. The next gesture could use the sequential HTTP
fallback until its queue drained, adding a request/response dependency per
transmitted move. This is a concrete avoidable path difference, not proof
that it explains all observed touch/animation delay.

The page now reconnects after a clean idle close using one bounded retry
timer, 0.5-to-5-second exponential backoff, resetting on successful open.
Hidden tabs suspend retries and reconnect when visible. A connection lost
mid-gesture or without release acknowledgement still becomes uncertain and
does NOT reconnect/replay input; existing contact ownership and HTTP fencing
are preserved. No heartbeat protocol, per-move ACK, guest switch, or backend
wire-format change was introduced.

A new JS regression failed on the old code (no socket created after clean
close), then passed after the fix. It verifies the next gesture uses WS,
backoff/reset, hidden-tab behavior and no replay/reconnect after uncertain
input. All six frontend test scripts passed, including ownership, recovery,
peripherals, location and network. This is script/transport validation;
physical browser-pointer-to-glass acceptance is still open. Installed Firefox
could not run here: snap launcher lacks its required capability in the tool
context, and its direct binary requires GLIBC_2.42. No browser sandbox/system
policy was weakened and no new browser or driver was downloaded.

## Async writer phase 23: correct web Home-page gesture region

The protected private input diagnostic completed its 120-second same-stream
observation and clean shutdown (session/collector both zero). Its final ten
down/up timeline samples all queued successfully, source-to-HID intervals
0.109–1.662 ms. These are enqueue timings only; move consumption and rendered
latency are not inferred. Files rendered actual Recent content and visibly
selected Browse after a separate tap. Settings launched as Preferences and
was killed by runningboardd with watchdog 0x8badf00d. That failure occurred
with the entire shared-cache feature OFF, so it is not unique to Async Writer.

A concrete panel-control issue was reproduced: horizontal gestures at the
old lower-screen region did not visibly page, whereas a gesture at y=0.585
(between the icon rows, above the floating dock) changed Home to page two.
The built-in Previous/Next Home Page buttons used y=0.81. Their normalized
gesture now uses the verified central strip, keeping direction and duration.
There is no device-name branch or change to raw pointer coordinates/protocol.
Guest evidence confirms the central-region forward gesture; reverse paging
with the exact button endpoints still needs the next guest trial because the
private diagnostic had already cleaned up before the reverse request.

Browser ownership/recovery/input VM checks and all 17 TCP/HTTP bridge tests
pass with the corrected route payload. This addresses the built-in paging buttons, not a blanket fix for
physical browser dragging, animation pacing, or Settings startup. A later
profiled guest will also collect Preferences-specific startup calls; watchdog
limits and CPU/file-generation safety gates must not be relaxed to hide it.
Raw diagnostic media/stacks remain only under `/tmp/idt-6_9a3ya8`.

## Async writer phase 22: locate input delay beyond panel-to-HID delivery

Terra remains out of workspace quota, so root did not retry paid work. Luna
is implementing opt-in low-volume cache profiling; root is running a private
(no shared-cache feature) input/app diagnostic at `/tmp/idt-6_9a3ya8/private`.
It retains read-only source/disk bindings, a disposable overlay/sparse disk,
16 GiB/16-core scope, a finite 600-second Home deadline and 120-second short
soak. The pinned QEMU and matched runtime GPU pair are unchanged. Existing
`--log timeline` is injected only for this diagnostic, so its timings are not
an acceptance A/B cohort. No production defaults or firmware data changed.

After visual Home verification, a 0.5-second horizontal swipe and a Files tap
were sent separately. All four down/up timeline records reported queued=1.
Source-to-HID-result intervals were approximately 1.662/0.212 ms (swipe) and
0.127/0.140 ms (Files tap). These are timestamps through HID enqueue, not
input-to-glass latency or proof that every swipe move was consumed. Page
navigation was not visually verified. Files did start, showed a black launch
screen, and later rendered its actual Recent view. The observation was about
92 seconds after the tap and included a diagnostic stack request; it is not
a clean measured app-ready latency. Its Browse control also visibly changed
selection after a separate tap; completion of Browse content remains open.
This evidence moves investigation downstream of transport/HID enqueue for
these samples; it does not establish the guest-side root cause.

The log pump now makes each drained, byte-capped FIFO chunk visible immediately
instead of buffering small timeline/profile records until later activity or
shutdown. No fsync/per-record logging was added. A regression checks a small
record can be read while the pump is still alive. Root passed all 18
runner/collector tests including the real user/mount/PID namespace test.
The active diagnostic started before this harness change and still has the
old buffering; subsequent trials will have live visibility.

## Async writer phase 21: rebuilt fast-miss candidate passes protected guest smoke

The separate `fast16c` cold diagnostic reached visually verified Home and
passed the 30-second same-stream soak. First connection/frame were
23.83/74.12 seconds. Manual Home verification was at 255.58 seconds after
launch; inspection timing is not a precise readiness measure. Writer final
counters: 21,697 received/stored, zero rejected/errors. The whole-run scope
recorded zero memory.max/OOM events. Session stop and collector exited zero;
root independently verified the scope inactive and both ports without
listeners. Runtime/source Data/disk and the original pilot binary remain
unchanged. Only ignored build and temporary artifacts contain candidate media.

Its approximately 180.10-second window consumed 2,217.23 CPU seconds versus
2,198.11 for the old async cold pilot. First-frame difference was about one
second. With one sample per candidate, these numbers establish no whole-boot
improvement; the host microbenchmark benefit does not imply UI acceleration.
The change is retained for its tested removal of unnecessary syscalls, not as
a claim of native responsiveness. No warm/full app/endurance acceptance was
performed for this new candidate. Production async remains OFF.

Current validated scope: five successful protected Home/short-soak boots
(private cold/warm, old async cold/warm, new async cold), six native suites
and the same six under ASan/UBSan, 13 translated compatibility/fork/map/FD tests,
one synthetic ikernel cold/warm/writer-down test, and 17 runner/collector tests
including real namespace/source/disk isolation. Setup failures are documented
separately and are not successful guest trials. Raw logs/images stay in `/tmp`.

Next gates, in order:

1. Add low-volume summary counters for prehit/translate, lookup miss and
   generation-key cost in a diagnostic candidate; distinguish producer drops
   from writer accepts without per-TB logging contaminating timing. Keep all
   CPU/file-generation/fork compatibility gates mandatory.
2. Diagnose input end-to-end on a private control: panel receipt, HID queue
   delivery and rendered page/app completion. API HTTP 204 is insufficient.
   Retest Settings and Files, preserving widget/watchdog evidence.
3. Only after functional input/app gates pass, run repeated AB/BA with matched
   caches/resource limits and a real writer control, then longer endurance.
   Whole-cgroup I/O and input-to-glass latency are still unknown. Do not enable
   async by default, call P1b/P2a complete, or advance a native-smoothness claim
   from the current short boot/stream smoke results.

## Async writer phase 20: cold/warm pilot complete; no rollout acceptance

All four protected boots reached visually verified Home and passed the
30-second same-stream gate. Both paired overlays retained their own Data/disk;
async retained store device/inode `66310/2512516`. Final core size was
130,813,952 bytes (124.75 MiB). Async warm writer received/stored 10,329,
rejected/errors zero. Stored-request counters are not unique-record counts,
and producer datagram loss is still possible. Both session stops and both
collectors returned zero. The async scope became inactive, with no listeners
on its panel/web ports. No original firmware Data/disk or runtime was changed.

| Mode | Boot | First published frame (s; logo) | CPU seconds in ~180 s window |
| --- | --- | ---: | ---: |
| Private | cold | 46.94 | 1,558.78 |
| Private | warm | 46.93 | 1,261.97 |
| Async feature | cold | 75.16 | 2,198.11 |
| Async feature | warm | 77.32 | 1,747.42 |

Window lengths were 180.08–180.15 s; all measurements include the dedicated
collector/launch overhead. This is one sequential private-pair/async-pair
pilot with evolving private Data/shader state, no BA repetition, and pressure
in private cold. It compares the entire cache feature, not async writer versus
synchronous writer. It establishes neither a speedup nor input-to-glass latency.
Both async boots had zero memory.max/OOM events. Manual Home times are delayed
by inspection and input checks and must not be used as exact boot latency.

Input/app acceptance remains OPEN: repeated normalized swipes did not prove
page navigation, Settings content was not verified, and widget watchdogs
persisted. Production async remains OFF. This is NOT full UI/endurance or
native responsiveness acceptance. The outer tool wrapper returned 143 during
async warm, but the bounded namespace runner and collector continued; final
inner result/cleanup files confirm completion independently.

Root rebuilt the unchanged-store miss optimization separately from the traced
`/tmp/idroid-cpu-key-work` source/build, whose baseline store source and QEMU
hash matched the pinned pilot. New candidate SHA256:
`e503d35777abe6d3b00e3aac20ab1ebd7954f2915dbd2f550436cb618840f408`.
It passed 13 translated tests covering async/fork/map, CPU identity,
file-generation and FD lifecycle, plus synthetic ikernel cold/warm/writer-down.
The attempted one-boot `fast16` transient-service diagnostic failed before
guest launch: that service context could not write `/proc/self/uid_map`.
`fast16b` confirmed the same restriction with controller logging. No global
namespace/security policy was changed. A fresh `fast16c` diagnostic now uses
the previously validated scope launch context, independent controller logs,
16 GiB/16-core caps and the runner's finite 480-second boot/30-second soak
deadlines. Source root/disk remain read only, and PID-namespace teardown is
retained. The original pinned pilot binary and production runtime remain
unchanged. Do not count either service setup attempt as a guest result.

## Async writer phase 19: host-tested unchanged-store miss fast path

Luna implemented and root reviewed a small store-reader optimization. After
an index miss, `shared_tb_try_find()` now fstats the existing FD and returns
ENOENT when its size still equals the indexed prefix. It avoids reopening
`/proc/self/fd/N`, flock/unlock and close in that common case. If size changes,
the existing nonblocking shared lock still precedes validation/index refresh,
so an in-progress partial append is not misclassified as committed data.
Process mutex, generation/CPU compatibility gates and payload checks remain.

A link-wrapped regression proves unchanged misses call neither open nor
flock. Root passed all six native suites (store, concurrency, try_find,
reader_open, recovery, async_writer), then all six with ASan/UBSan. These
socket/fork suites require host permissions; sandbox SO_SNDBUF denial is not
a code failure. A standalone empty-store 200,000-miss CPU-time microbenchmark
ran before/after/after/before: 0.386/0.038/0.035/0.764 seconds. This is a narrow
host microbenchmark under concurrent guest load, not a guest/UI speedup.
Evidence: `/tmp/idroid-miss-bench-w8lcil5p`.

No QEMU/writer binary was rebuilt during A/B; the ongoing async warm uses the
original pinned candidate. The optimization is host-tested source only until
a separate rebuilt candidate passes compatibility/fork gates and guest tests.

## Async writer phase 18: isolated async cold reaches Home; writer drains cleanly

Both `private16` boots completed their 30-second same-stream observation and
clean shutdown. Warm first connection/frame were 12.80/46.93 s. Warm visually
reached Home, but a blank-area swipe did not visibly prove page navigation.
A Settings-icon tap changed the screen to black with the status bar; content
was not verified before observation ended. This is short boot/stream soak,
not full app/input acceptance or a native-smoothness result.

The separate `async16` cold boot also reached visually verified Home and
passed the 30-second same-stream gate. First connection/frame: 24.87/75.16 s.
Manual Home verification: 282.85 s after launch (human observation time, not
precise readiness). Stop and collector exited zero. Writer final counters:
21,699 received and stored, zero rejected/errors. Datagram producer loss
remains possible; these counters alone cannot prove zero dropped TBs.
The core store grew beyond 77 MiB to about 85 MiB. Current async publication
is deliberately core-only; a 1 GiB limit does not preallocate 1 GiB of useful
translations. Async warm is now running on the same overlay/store.

In matched approximately 180-second boot windows, private cold consumed
1,558.78 CPU seconds and async cold 2,198.11 CPU seconds. This is a single
sequential whole-feature-vs-private pilot, not isolated writer causality or
a repeated performance benchmark. Async cold had zero memory.max/OOM events;
private cold had pressure. Do not claim a speedup: cold first frame and CPU
were worse here. Whole-run I/O accounting remains unknown on this cgroup.

Luna identified synchronous cold-miss work in `shared_tb_try_find()` and
repeated safe file-generation checks as profiling candidates. A host-only
unchanged-store miss optimization is under review/test, without changing the
immutable candidate used for the ongoing A/B. Production async remains OFF.

## Async writer phase 17: private cold reaches Home and passes short soak

The new `private16` control reached visually verified Home (wallpaper, app
icons, dock and partially rendered widgets), then passed the required
30-second same-stream soak. First panel connection: 11.80 s; first frame:
46.94 s (boot logo). Manual Home verification was at 190.52 s after launch;
that is an observation time, not a precise Home-ready latency. The collector
observed 79 fresh publications over the complete window. Stop and collector
both exited zero. Warm boot is now running on the SAME overlay/private disk.

Whole cold window: 1,738.16 CPU seconds including observer/start/stop overhead,
16 GiB peak, 889 memory.max events, zero OOM kills, 58.09 cumulative throttled
seconds. Resource pressure remains a comparison caveat. One normalized swipe
was delivered through the web API during soak, but screenshots did not prove
page navigation; do not claim input acceptance or input-to-glass latency.
No async arm has passed full UI yet, and production async remains OFF.

Luna's short review confirmed the existing runner uses a 64 MiB per-process
TCG cap. The old process-name background cap is opt-in and previously rebooted
before display, so it must not be silently enabled. If memory pressure blocks
further UI validation, compare 32 vs 64 MiB as a separate controlled private
experiment under identical resource limits; do not mix it into async A/B.

## Async writer phase 16: resource-bound control, not UI acceptance

The disk-staged private control completed its 180-second observation but
failed the Home gate. Visual inspection confirmed its sole frame was the
Apple boot logo, not Home. Panel connection was observed around 16 seconds;
the frame publication timestamp was 68.34 seconds after launch. Cleanup
returned zero, collector returned zero, and the dedicated scope became
inactive with no remaining listeners.

Whole-scope measurements: 1,291.79 CPU seconds, 10 GiB sampled memory peak,
24,584 memory.max events, zero OOM kills, and 940.22 cumulative throttled
seconds (this counter is not wall-clock delay). Widget watchdog terminations
also occurred. This constrained private control is not valid UI/soak acceptance
and cannot establish Async Writer performance or causality.

A fresh `private16` control now uses a bounded 16 GiB / 16-core scope and a
480-second boot deadline. Host MemAvailable before launch was about 24 GiB.
Both future comparison arms must use these same limits; do not pool results
with the earlier 10 GiB / 8-core cohort. The runner's maximum permitted caps
were raised accordingly; unlimited cgroups remain rejected. All source/disk
read-only bindings, private sparse disk, capped tmpfs/log/cache and manual
Home gate remain in force. Shared production runtime async is still OFF.

A rapid restart also exposed TIME_WAIT interference in the port preflight.
The probe now matches the HTTP server's SO_REUSEADDR policy; a real-loopback
regression confirms an active listener is still rejected. Runner/collector
unit checks pass (namespace isolation is separately enabled explicitly).
Evidence stays under `/tmp/iau-4p1xsvvg`, outside Git. Terra exhausted its
quota; root continues integration and live checks without repeated agent calls.

## Async writer phase 15: full-boot harness prerequisites corrected

The first protected private control stopped in about five seconds, before
panel connection/frame, when launchd requested reboot (exit 82). A short
launchd-only diagnostic reached `/sbin/fsck`. Source review identified that
`iokit::formatted_container()` and disk-node I/O require
`<root-parent>/disks/disk0s1`; a root-only overlay omits this sibling.

The UI runner now stages a private sparse copy into its capped tmpfs, binds
the original disk directory read only, and exposes only the private copy next
to the overlay root. Original logical disk length is 128 GiB but allocated
source data is only 4,325,376 bytes; no full-size copy or original-disk writes
are required. The namespace's logical file-size allowance accounts for that
sparse length; physical storage, writer cache and logs retain independent
caps. Synthetic namespace tests verify modified copied-disk bytes persist
across the pair while the original disk stays unchanged (10/10 runner tests).

The retried private control at `/tmp/iau-4p1xsvvg/private-disk` passed the
earlier failure point and connected the panel. At this checkpoint it is still
booting, with zero published frames; Home/soak/A/B acceptance remains open.
Its dedicated scope has 10 GiB/8-core bounds; memory and throttling are sampled.
The first control and diagnostic remain failed setup trials, not A/B results.

On this user cgroup, `io.stat` is unavailable even with IOAccounting requested.
Collector now preserves CPU/memory data and marks I/O unknown independently,
rather than losing the entire cgroup sample. Root passed all six collector
tests including that missing-controller regression. Do not substitute zero
for unknown I/O or sum repeated per-role cgroup counters.

## Async writer phase 14: protected GPU UI/soak instrumentation

Terra and Luna added `validate_async_ui.py` and
`collect_linux_x86_ui_soak.py`. Root independently passed all 10 runner tests
(including real user/mount/PID namespace isolation) and five collector tests.
Each mode uses a fresh read-only-source overlay; its cold/warm boots retain
the SAME overlay mount so file-generation device identity can remain stable.
State/scratch/shader caches are private, heavy role logs use capped FIFO pumps,
the writer/cache are bounded, and a finite external cgroup cap is required.
Home acceptance requires a manual saved-image marker bound to run, phase,
stream, connection generation, frame count and monotonic timestamp. A first
frame alone cannot start Home soak, and a changed/disconnected verified stream
fails the run. Collector CPU/I/O accounting covers its whole dedicated run
cgroup, including guest children and observer overhead; per-role PID samples
are explicitly partial. No input-to-glass or native-smoothness claim follows.

GPU preflight found a prerequisite hazard before any firmware launch: staged
`build/linux-gpu/host/bin/gpu-host` exits 1 with status 1 (InvalidArgument),
both outside and inside a namespace. The host and staged library have different
C ABI field offsets despite equal config sizes. A socket path exists before
this failure, so socket existence alone is not GPU readiness. Hardware itself
enumerates correctly: GTX 1660 Ti, NVIDIA 595.112.13, Vulkan device 1.4.329.

To keep this an Async Writer comparison without rebuilding/changing the GPU
stack, root selected the existing matched runtime GPU-host/library pair for
ALL upcoming arms, explicitly, without replacing any production files. It
remained alive and announced wire 3/256 MiB surface RAM inside the intended
namespace. Its library reports no Shared pool (buffers fall back to region);
that condition is identical across arms and limits representativeness.

Pinned preflight hashes:

- QEMU: `cd7902466b64b42841f089fd50ac56c7961d2f8259843198257caa47e1775221`.
- Runtime GPU host: `c1a117b0460c0f7166992889192328a0ccdf8aa4d68f4098365e6a9ae12d0372`.
- Its adjacent library: `62f091a7cb38fbe441044d4d1732cb6ba2a9941785489f39eda21049cf5179c4`.

Preflight evidence: `/tmp/idroid-gpu-pair-ns-hj5vnhnu`. No protected full-UI
trial has run yet at this checkpoint. Start with private control, require
visual Home/input evidence, then run the matching async pair only if the
control is valid. Use identical 10 GiB/8-core limits, 64 MiB TCG and 256 MiB
surface RAM initially; record throttling/OOM and observer limitations. Prior
phase-13 60-second CPU-mode observations are not full-UI/soak acceptance.

## Async writer phase 13: live iPadOS A/B boot validation (`/home/bit01/idroid-ipad/root`)

Ran sequential 60-second CPU-mode (`--no-host-network --no-host-audio`) A/B boots on `/home/bit01/idroid-ipad/root` with isolated state directories (`IDROID_X86_STATE=/tmp/idroid-ab-state-*`) and an isolated `0700` `--shared-tb-dir` (`/tmp/idroid-ab-async-tb`):

- **Build-flag hazard caught & fixed:** The earlier `/tmp/idroid-cpu-key-work/sourcebuild/qemu-aarch64` had been configured without `--disable-plugins`, causing `qemu_plugin_vcpu_init__async` (`plugins/core.c:292`) to abort with `SIGABRT` on `launchd` child fork (`pid 1` exited `0x5200` via `reboot(0xc00)`). Reconfigured with `--disable-plugins` (matching `scripts/build-qemu-shared-experimental.sh`) and restaged `build/host-kernel-tools/qemu-shared-build/qemu-aarch64` (SHA256 `cd7902466b64b42841f089fd50ac56c7961d2f8259843198257caa47e1775221`).
- **A/B Results (60s window per arm):**

| Arm | `first_connected_s` | `first_frame_s` | `max_frames` | `sig11` / `watchdog` | `shared_core.tb` bytes | Writer (`received/stored/rejected/errors`) |
| --- | --- | --- | --- | --- | --- | --- |
| `private` (Arm A) | `12.70 s` | `44.85 s` (`1488x2266`) | `1` | `0` / `0` | N/A | N/A |
| `async-cold` (Arm B) | `24.76 s` | `null` | `0` | `0` / `0` | `108,269,568` | `26447 / 26447 / 0 / 0` |
| `async-warm` (Arm B) | `24.78 s` | `null` | `0` | `0` / `0` | `150,118,400` | `11907 / 11907 / 0 / 0` |

- **Assessment:** `--shared-tb-async` booted iPadOS cleanly in both cold and warm runs with zero `SIGSEGV`/`SIGABRT` or watchdogs and zero writer errors. However, in this 60s CPU-mode boot, async was slower than private TB (`first_connected_s` 24.76–24.78 s vs 12.70 s; 0 frames vs 1 frame) and `async-warm` did not yet improve over `async-cold`. Normal runtime async MUST remain **OFF** pending profiling of warm hit/invalidation overhead and `--gpu` mode A/B validation.

## Async writer phase 12: binary staging & `--shared-tb-dir` session cache isolation

Staged the updated async runtime binaries into `build/host-kernel-tools/` and added explicit `--shared-tb-dir` cache isolation to `linux_session.py`:

- **Staged binaries:**
  - `build/host-kernel-tools/shared-tb-writer` (`scripts/build-shared-tb-writer.sh`), SHA256 `b47f110d04c728f66e7c90fdbdd67e652f4cbcff9aa920be0cd62c0021c2bc55`.
  - `build/host-kernel-tools/qemu-shared-build/qemu-aarch64` (rebuilt from `b37cb221`, QEMU `10.2.0`), SHA256 `bdbf40067a4589dc4d1ad50c8e96682af4fe06cc40ec52c168ff4d25ddd59428`.
- **Session cache isolation (`tools/linux_x86/linux_session.py`, `tools/linux_x86/shared_tb/session_async.py`):**
  - Added `--shared-tb-dir DIR` CLI option so `--shared-tb-async` (and `--shared-tb-multi`) can store `shared_core.tb` and `app_*.tb` in an explicit isolated directory instead of `root.parent/cache/tb_multi/async-v1`, while keeping inherited `IDROID_QEMU_ASYNC_*` environment clearing intact.
  - Added `test_async_start_with_shared_tb_dir_isolates_cache` in `tests/host/linux_x86/test_session_async_tb.py`.
- **Verification (after final edit):**
  - `python3 -m unittest tests.host.linux_x86.test_session_async_tb`: **10/10 PASS** (5.681 s).
  - `IDROID_ASYNC_QEMU=.../build/host-kernel-tools/qemu-shared-build/qemu-aarch64 python3 tests/host/linux_x86/test_qemu_shared_async.py`: **8/8 PASS**.
  - `IDROID_ASYNC_QEMU=.../build/host-kernel-tools/qemu-shared-build/qemu-aarch64 python3 -m unittest tests.host.linux_x86.integration.test_async_ikernel_smoke`: **1/1 PASS**.
  - `python3 -m unittest discover -s tests/host/linux_x86/unit -p "test_*.py"`: **63/63 PASS**.
  - `python3 -m unittest discover -s tests/host/linux_x86/integration -p "test_*.py"`: **92/92 PASS** (`skipped=1`).

Ready for opt-in iPadOS `--shared-tb-async --shared-tb-dir <isolated_dir>` boot/soak and sequential A/B benchmarking once pointed at a firmware rootfs; normal runtime async remains OFF.

## Async writer phase 11: pre-close `mmap_lock` release & blocking-close serialization fix

Measured the blocking-close serialization cost of `tools/linux_x86/patches/qemu-10.2-shared-tb-fd-lifecycle.patch` on `/tmp/idroid-cpu-key-work/sourcebuild/qemu-aarch64` with `IDROID_QEMU_ASYNC_TB=1` active:

- **Uncontended overhead (`n=10,000`):** `close(dup(/dev/null))` 421.3 ns vs 416.7 ns private (~5 ns); `dup2(/dev/null)` 426.6 ns vs 412.5 ns private (~14 ns); `close_range(1 fd)` 406.5 ns vs 397.9 ns private (~9 ns).
- **Contended blocking `close(SO_LINGER=1s)` with concurrent `mmap+exec+munmap`:** private mode completed 9,611 iterations (mean 9,986.7 ns, max 183,047 ns), whereas holding `mmap_lock()` across the host `close()` under `IDROID_QEMU_ASYNC_TB=1` stalled the worker for the full 1.020 s close (346 iterations, mean 2,962,012.8 ns, max 1,020,362,420 ns).

**Fix:** Updated `tools/linux_x86/patches/qemu-10.2-shared-tb-fd-lifecycle.patch` so `TARGET_NR_close`, `TARGET_NR_close_range`, `TARGET_NR_dup2`, and `TARGET_NR_dup3` acquire `mmap_lock()`, call `idroid_shared_fds_forget(...)`, and `mmap_unlock()` **before** invoking `close` / `sys_close_range` / `dup2` / `dup3` (`TARGET_NR_unshare` retains `mmap_lock()` around `unshare(CLONE_FILES)`). Internal cache FD handles are cleared before the kernel frees the guest FD number, preventing reuse races without holding `mmap_lock()` across blocking host closes.

**Verification (after final edit):**
- Rebuilt `/tmp/idroid-cpu-key-work/sourcebuild/qemu-aarch64` (`ninja -j2`) and re-ran the `SO_LINGER=1s` `IDROID_QEMU_ASYNC_TB=1` benchmark: `close_ms=41.20 max_mmap_exec_ms=0.20 mmap_iters=12147` (1.020 s stall eliminated).
- `tests/host/linux_x86/test_qemu_shared_async.py`: **8/8 PASS** (2.621 s).
- `tests.host.linux_x86.integration.test_async_ikernel_smoke`: **1/1 PASS** (1.240 s).
- `tests.host.linux_x86.test_session_async_tb`: **9/9 PASS** (4.822 s).
- `tests.host.linux_x86.{test_qemu_shared_fd_lifecycle,test_qemu_shared_child_reconnect,test_qemu_shared_tb_file_generation,test_qemu_shared_cpu_identity}`: **8/8 PASS** (4.571 s).
- `tests.host.linux_x86.integration.test_build_qemu_shared_experimental`: **2/2 PASS** (1.352 s, zero-fuzz patch application verified).

**Remaining open:** Full firmware UI boot/soak, GPU frames/input, app-launch watchdogs, and matched CPU/I/O/latency A/B (source firmware rootfs not present in this workspace/sandbox). Note that `tools/linux_x86/linux_session.py` currently hardcodes `IDROID_QEMU_ASYNC_CORE_STORE` and `IDROID_QEMU_SHARED_TB_DIR` under `root.parent/cache/tb_multi/async-v1`, so protected A/B runs should use an isolated overlay `root` or add an explicit cache-dir override; `benchmark_linux_x86_ipad.py` scans `/proc` globally and must run A/B arms sequentially. Normal runtime async remains OFF.

## Async writer phase 10: protected firmware command validation

Root ran actual firmware `/bin/ps` and `/bin/df` through the final candidate
in disposable read-only-source overlays, under a 4 GiB/two-core scope. Both
probes matched their private controls in cold, warm and writer-down phases:

| Firmware command | Control/cold/warm/writer-down exits | Cold sent / prehits | Warm sent / prehits | Writer-down sent / prehits | Store bytes |
| --- | --- | --- | --- | --- | --- |
| `/bin/ps` | 1 / 1 / 1 / 1 | 10,791 / 140 | 4,894 / 7,218 | 0 / 7,134 | 64,065,536 |
| `/bin/df` | 0 / 0 / 0 / 0 | 10,982 / 140 | 5,052 / 7,256 | 0 / 7,175 | 65,503,232 |

`ps` printed its header but selected no processes in this standalone setup;
matching exit 1 is not a claim that a booted system's process listing works.
`df` exited successfully. Cold can hit records written earlier in the same
process; these are diagnostic counts, not an A/B latency or native-smoothness
result. Store occupancies reflect these workloads, not a 77 MiB capacity cap.
Each writer-down run left the drained cache byte-identical, and no source
firmware/Data or normal runtime binary was modified.

Disposable evidence is `/tmp/idroid-firmware-final-55urq32b/{ps,df}/result.json`
with bounded logs/cache files alongside it. Root verified no candidate/writer
processes remained, overlay upper directories disappeared with their namespaces,
and the largest logs were 248,279/250,518 bytes. No extracted firmware content
or raw logs are committed.

Harness corrections made before acceptance:

- The first attempt hit SIGXFSZ because the old 256 MiB file-size limit also
  rejected ikernel's documented 8 GiB sparse memfd arena. The ikernel tree now
  permits that logical length with core dumps disabled; the writer retains its
  separate configured 256 MiB bound and the overlay remains capped at 1 GiB.
- A parent-side pipe pump caps each log at 16 MiB in these runs, independently
  of the sparse-arena limit. Root passed all nine runner tests, including real
  namespace isolation, sparse memfd creation, excessive logging, deadlines and
  orphan cleanup.
- The runner now records a private-control phase, rejects signal-terminated
  controls and compares each async exit against that baseline. Positive
  nonzero baselines are reported explicitly rather than called utility success.
- Warm startup observes 250 ms of unchanged cache size (261/262 ms observed),
  bounded by three seconds. This is a quiescence heuristic, not a durability
  acknowledgment; writer shutdown can still lose queued persistence.

CPU compatibility and ordinary file-generation gates are accepted for the
reviewed pinned-QEMU/EL0 subset and tested filesystem model. Full firmware UI
boot/soak, GPU frames/input, app-launch watchdogs, matched CPU/I/O/latency A/B,
and blocking-close serialization cost remain open. Cache coverage after guest
closefrom is conservative/private; do not infer full app reuse from these
command probes. Normal runtime async stays OFF pending that broader acceptance.

## Async writer phase 9: generation, child reconnect and FD ownership accepted

Root's final isolated candidate passes 17 focused tests: generation (3),
child reconnect (3), CPU identity (1), descriptor lifecycle (1 with three
operation variants), existing async QEMU (8) and synthetic ikernel (1).
Both builder preparation tests and the existing precache/corruption fixture
also pass. Fresh preparation of all eight patches matches the tested QEMU
integration/ARM sources byte-for-byte. Candidate SHA256:
`4891b2b76abe57ab8f4764e8cf61ccfe8c896d8202e88a6c06c29ec27e83c0c0`.
Disposable manifest/report are `/tmp/idroid-cpu-key-work/root-final-manifest.txt`
and `root-final-precache.json`; no production binary was replaced.

File generation uses pinned backing descriptors and before/after metadata
checks around the byte snapshot, not pathname lookup. Anonymous or unknown
maps stay private. Tests verify unchanged target-PC warm reuse, mutation
outside the 256-byte instruction window, descriptor reuse, capped leases and
2,100-VMA map-cache overflow. Generation assertions inspect target records,
not global store size. That fixture disables ASLR/uses a fixed guest base to
stabilize helper layout; the separate existing async tests remain ordinary
ASLR runs. Metadata identifies ordinary filesystem generations; it does not
claim protection against hostile same-metadata filesystem behavior.

Fork children now close the inherited endpoint and attempt one independent
connection from normal translation context. New mapped code can publish in
child/grandchild; absent/full listeners remain private without retries or
synchronous persistence. Failed pre-initialization identity still fails closed.

The reproduced FD-loss bug is fixed conservatively: async-mode guest close,
close_range and dup destination replacement invalidate destroyed cache handles
under QEMU's mmap lock, preventing later close/use of reused numbers. Successful
host descriptor-table separation disables caching for that process. Original
guest operations/return values are preserved. The old candidate fails the
FD-reuse regression; the final one preserves parent/child descriptors after
range, loop and dup replacement. Lost readers/leases may reduce cache coverage,
and blocking close serialization has unmeasured latency cost. This ownership
fix is async-only; legacy synchronous multi mode is outside its acceptance.

The next authorized step is protected firmware /bin/ps or /bin/df cold/warm
and writer-down validation. No full iPadOS boot or animation/launch speedup
is accepted by these tests. Normal runtime async remains OFF.

## Interim checkpoint: generation/child integration and descriptor blocker (superseded)

Completed and committed this continuation:

- `7a248316` (DCO): realized CPU-model compatibility key, instruction eligibility,
  focused CPU regression, builder integration and version-aware corruption test.
  Root independently passed CPU/async/synthetic-ikernel tests and source provenance
  checks. Details are in phase 7 below.
- `562c2f46` (DCO): protected disposable firmware runner and seven independently
  passing safety tests, plus a stronger CPU RED/GREEN control. Details are in
  phase 8 below. No original firmware/Data was modified.

Staged work, NOT yet committed or accepted:

- Luna's IDPRE005 file-generation patch duplicates the exact backing FD before
  mmap, retains bounded deduplicated leases (at most 128, also capped at one
  eighth of RLIMIT_NOFILE), and validates regular-file dev/inode, size and
  nanosecond mtime/ctime around the instruction-byte snapshot. Failed identity,
  anonymous mappings and bounded-map-cache misses fall back to private code.
  This uses ordinary filesystem metadata, not a hostile timestamp-integrity
  guarantee. It avoids the unavailable map_files descriptor path on this host.
- Terra's child reconnect patch gives each fork child/grandchild one independent
  nonblocking connection attempt from normal translation context. This is needed
  because ikernel executes Mach-O images in place, without a Linux exec. The
  prior child-close-until-host-exec policy prevented spawned apps from recording.
  Preliminary child tests passed on Terra's isolated build; root is testing the
  final combination. No synchronous persistence fallback was added.
- Root incrementally built the combined candidate in
  `/tmp/idroid-cpu-key-work/sourcebuild` under a 4 GiB/two-core scope, preserving
  the CPU-only binary as `/tmp/idroid-cpu-key-work/qemu-aarch64.cpu-only`.
  The first combined run was 14/16 passing: generation overflow test omitted
  writer startup, and its warm test incorrectly required global store size to
  remain fixed despite unrelated startup records. These test issues are being
  corrected; they are not accepted results.

**Firmware remains blocked by a reproduced descriptor-lifetime bug.** After
guest close_range or a close loop, reused guest FD numbers were still present
in cache ownership state; fork-child cleanup could then close a newly opened
guest descriptor. A local synthetic ARM64 reproduction lost FD 4 in the child.
No firmware was run with that candidate. Root staged a conservative follow-on
fix that forgets destroyed cache handles under the mmap lock for close/range
and dup replacement, and disables sharing after host FD-table separation.
It preserves guest descriptor operations and falls back privately; it does not
hide descriptors or promise cache usefulness after closefrom. The fix is only
compiled so far and still needs direct reproduction/regression verification.
Serialization may add latency for blocking closes and must be measured before
any performance claim.

Next acceptance steps: correct and rerun the three generation tests; validate
the FD-lifetime reproduction plus nested-fork/reconnect and existing async
suites; freshly prepare and compare all final patches with tested sources;
commit each accepted phase. Only then run protected firmware cold/warm and
writer-down probes. Async remains OFF in the normal runtime; no full iPadOS
boot, cold-launch/watchdog improvement or native-smoothness claim is made.

## Async writer phase 8: protected firmware validation runner

`scripts/validate_async_firmware.py` is an opt-in runner for `/bin/ps` or
`/bin/df`, using a fresh user/mount/PID namespace, namespace-correct procfs,
read-only source/lower binds and a size-capped disposable overlay. Runtime
checks reject missing read-only mounts and writable descendant mounts. Root,
scratch, cache and writer socket are separate from normal sessions; upper and
scratch data disappear with the namespace. Log/cache file sizes and operation
deadlines are bounded. Group cleanup retains the leader with WNOWAIT until
signals are sent, and PID namespace teardown handles remaining descendants.
This protects the selected source pathname; it is not a general security
sandbox for arbitrary host paths or writable aliases.

Root independently passed all seven runner tests, including actual namespace
source-write refusal/overlay discard, correct proc PID, timeout and orphan
cleanup. No firmware has yet executed through this runner: the file-generation
gate is still in progress. Source Data is roughly 9.9 GiB, so this avoids a
large copy. A separate tiny overlay probe confirmed stable backing-FD dev/inode
agrees with /proc maps for a lower-file mapping on this host.

The CPU regression was strengthened with Cortex-A53 after Cortex-A57: the
previous candidate incorrectly reuses five records (RED), whereas the CPU-key
candidate passes (GREEN). Earlier pauth/SVE/model variants alone did not reject
the previous candidate because their existing TB flags already differed;
they remain useful coverage but are not the negative-control evidence.

```sh
IDROID_TEST_USERNS=1 python3 -m unittest discover -s scripts -p test_validate_async_firmware.py
```

## Async writer phase 7: realized CPU compatibility key

Terra added a fifth isolated QEMU patch. IDPRE004 carries a separate CPU
digest computed once per realized ARMCPU after feature finalization/reset.
It serializes explicit scalar ISA registers/features, CPU object type,
SVE/SME limits and DCZ/GM sizes; it does not hash raw structure padding or
pointers, and translation performs only a digest copy. Dynamic translation
state remains in the existing TB flags. SYS/SYSL/MRS/MSR instructions are
excluded because their separate cp_regs dependencies are not serialized;
NOP/barriers remain eligible, and the existing YIELD exclusion is preserved.
Missing CPU identity falls back to private translation.

Root independently passed the CPU isolation regression, all eight async QEMU
tests, the synthetic ikernel smoke, both builder preparation tests and the
existing precache fixture. One shared store safely misses between pauth off/on,
Cortex-A57, SVE max-vq 1/2 and A64FX (different DCZ size), while repeat runs of
each configuration retain warm hits. Diagnostic synthetic ikernel coverage
remains useful (Terra observed 4,048 cold submissions/4,938 warm hits); this
does not measure firmware performance. The precache diagnostic now decodes
versioned key offsets so corruption testing reaches the intended payload.

Root freshly prepared all five patches and compared the relevant integration
and ARM CPU source files with the tested build. Candidate SHA256:
`6b9fd68949737eb552af8e8ac446579f2286c1312a77401d8e50d1f78b613b61`.
Disposable manifest/report: `/tmp/idroid-cpu-key-work/root-manifest.txt` and
`root-precache.json`. The reviewed dependency set is pinned to QEMU v10.2.0
and the admitted EL0 instruction subset; it is not a future-version or
all-instruction compatibility proof. File-generation gating is still in
progress. No firmware guest has been started with this candidate.

Safe firmware validation preparation: a tiny temporary-file probe confirmed
unprivileged user/mount-namespace overlayfs with userxattr works on this host.
The planned runner will protect the source root read only and use separate
overlay/scratch/cache paths, avoiding a roughly 10 GiB Data copy. It must not
execute firmware until the combined CPU/file-generation candidate passes.

## Async writer phase 6: actual ikernel with a synthetic Mach-O root

Luna added `integration/test_async_ikernel_smoke.py`; root independently ran
it successfully against the final isolated QEMU candidate from phase 5.
It runs the existing ARM64 ikernel with the native exec-validation helper,
syscall user dispatch and a generated clean-room Mach-O `/bin/hello` root.
Root, scratch, writer socket and cache are all temporary; no firmware, user
Data, existing guest session, Internet connection or production binary is used.

Cold, warm and writer-down runs each return the exact expected Darwin banner
and successful exit. The test requires cold enqueue, warm prehits and an
unchanged drained store during writer-down execution. An exploratory run
observed 4,098 cold submissions, 4,986 warm prehits and 233 warm submissions
with a 17,571,840-byte store; these are diagnostic counts, not fixed assertions
or iPadOS performance results. Writer drain completes before the comparison
snapshot. QEMU/helper process groups and writer shutdown have bounded cleanup.

```sh
IDROID_ASYNC_QEMU=/absolute/path/to/isolated/qemu-aarch64 \
  python3 -m unittest tests.host.linux_x86.integration.test_async_ikernel_smoke
```

Luna's cross-review found no additional concrete fork/store-lifetime blocker:
the init/store failure guards, lock order, child-only producer-FD close and
guest-base key separation match the tests. This is Linux-specific fork
handling, not a portable POSIX guarantee or exhaustive interleaving proof.

Current acceptance: native store/transport sanitizer suites, 12 daemon tests,
8 real QEMU async tests, 42 session lifecycle tests, 2 builder preparation tests,
the precache fixture suite and the synthetic ikernel smoke pass. The broader
raw translation suite retains its documented clone/private-file-table failures
(details below); do not describe every project test as green.

The async implementation is integrated and remains experimental/OFF by default.
It has not been deployed into a full firmware boot. Before default guest enable,
resolve complete CPU-model/file-generation compatibility and collect full-guest
stability plus paired cold-launch/write-volume/watchdog measurements with an
isolated cache and rollback path. Mapping invalidation cost and animation
smoothness still need measurement; no native-like speedup is claimed here.

## Async writer phase 5: remap identity and guest-base compatibility

A real-QEMU regression reproduced stale normalization identities after
MAP_FIXED replacement, file/anonymous transitions and mremap. This bug predates
the async writer. A fourth follow-on patch now invalidates positive and negative
mapping caches under QEMU's mmap lock at mmap/munmap/mremap/mprotect and SysV
shared-memory changes. Normalization uses the host mapping address through
g2h, while anonymous keys retain the guest PC. Invalidation is conservative and
can cause additional /proc map scans after mapping changes; its performance
cost has not been measured. No scan is added to every TB hit.

Testing the same warm store with different guest_base values then exposed an
actual cache-hit SIGSEGV. Generated address arithmetic embeds that base, so
the prekey now includes it separately and uses tag IDPRE003. Incompatible
base/tag records miss safely; same-base warm hits remain. Existing cache
files are not rewritten or migrated. The record-size/container format is
unchanged; the larger key reduces available payload space slightly.

Root independently passed all eight real-QEMU async tests, both builder
preparation tests and the existing precache fixture against the final binary.
The remap test checks actual identities and outputs for A→B→anonymous→A,
mremap, fork and nonzero guest base, sharing one async store between bases.
Root also freshly prepared all four patches and compared the relevant QEMU
integration sources byte-for-byte with the tested isolated build tree.

Final candidate SHA256:
`6b1df09633351e140d0871e6b5a4c610d1c512348ef04ed6910d5484155fa886`.
Fourth patch SHA256:
`7100eef59eb762489b375d6ead1ed7537157527112e512db57a77aa3a15b6d59`.
Disposable evidence is under `/tmp/idroid-map-final3` (root-final-manifest.txt
and root-precache-regression.json); the binary remains in the isolated
`/tmp/idroid-qemu-async-build3` tree. Rebuild from the committed builder rather
than relying on these temporary paths.

This fixes the two reproduced failures; exhaustive fork interleavings,
file-generation identity/inode reuse and complete CPU-model compatibility
remain experimental limitations. Full iPadOS boot, cold-launch/watchdog and
animation A/B acceptance remain open. No actual guest/session runtime was
changed, and async remains OFF by default.

The broader `test-linux-x86-translation.sh` run is NOT all green: it reproduces
the documented CLONE_VM|CLONE_VFORK, SIGCHLD shared-clone result and private-file
table failures. Syscall routing (initial thread/new thread/fork), process_vm,
DC ZVA, mremap alias, panel scan, table lookup, indirect dispatch and all four
JIT cache-line variants pass. These raw-contract failures are known on the
normal translator too; the explicit native exec-validation service is the
supported alternative for ikernel validation, not proof those raw contracts
work. See [the substrate investigation](linux-x86-host-kernel.md#exec-validation-investigation-raw-contracts-remain-unsupported).

## Async writer phase 4: session-owned daemon lifecycle

Luna implemented an isolated session helper and explicit `--shared-tb-async`
flag, requiring `--shared-tb-multi`. The exact selected QEMU is probed for
`idroid-async-tb-v1` and pinned for launch; old binaries are rejected before
writer startup. Ordinary sessions clear inherited async environment settings.
Async caches use `<root-parent>/cache/tb_multi/async-v1/shared_core.tb`; each
launch gets a separate private runtime socket directory. Existing legacy
caches and running sessions were not changed.

The writer is optional: missing, failed or dead writers leave async requested
so QEMU drops persistence and uses private translation, without synchronous
fallback. Readiness checks the fresh log, private socket and peer PID/UID.
Stop waits for identified scratch producers before stopping the writer through
a verified pidfd. If producer shutdown cannot be established, writer/state
metadata are preserved for retry. Startup rollback also preserves ownership
when cleanup is incomplete. Cleanup only unlinks the recorded socket identity
and removes an empty matching runtime directory; persistent data survives.
Pidfd support is checked before spawning this service.

Root independently passed all 42 new and existing firmware-free session
lifecycle tests after final peer verification was added. Nine focused tests
exercise real daemon/fake-QEMU launch, old probe refusal, unavailable/dead
writer, stale async environment, replaced sockets, wrong process generation,
producer stop ordering and incomplete rollback. Reproduce with:

```sh
python3 -m unittest tests.host.linux_x86.test_session_async_tb \
  tests.host.linux_x86.integration.test_session_lifecycle
```

This is host orchestration coverage, not an iPadOS boot/performance test. To
build the helper separately use `scripts/build-shared-tb-writer.sh`; experimental
QEMU remains separately built/selected. No runtime deployment or guest enable
was performed. The mapping-cache follow-up found and is fixing an additional
cross-guest-base cache-hit crash; that fix must pass before considering guest
activation. Async remains OFF by default.

## Async writer phase 3b: opt-in QEMU integration and translated fork tests

Terra implemented the third experimental QEMU patch; root reviewed it and
independently passed all seven real-QEMU async tests and the existing precache
fixture suite against the final candidate. Builder preparation tests pass 2/2.
The separate writer receives copied records with one nonblocking send; failed,
full or missing writer connections never fall back to synchronous intern,
including when precache is off. Read-only initialization contention can disable
reads for that process while still allowing enqueue to a healthy writer.

Linux user-mode fork hooks coordinate initialization, map caches and the reader
store after QEMU's exclusive/mmap barrier. The parent releases locks; the child
resets its process-private mutex copies using QEMU's Linux-specific pattern,
clears normalized lookup caches and closes its producer FD without shutdown.
The child retains read mappings and cannot publish again until exec reconnects.
No QEMU writer thread, live store replacement or PR_SET_NAME routing is added.

Tests exercise nested fork with concurrent guest threads/signals, SMC, parent
publication with zero child submissions, warm reader reopen, busy reader with
healthy enqueue, queue saturation, writer absence, writer death during fork and
invalid precache configuration. Failure-case strace checks found no QEMU
pwrite64/ftruncate calls. Test startup and subprocess cleanup have deadlines.
Run using a separately built binary:

```sh
IDROID_ASYNC_QEMU=/absolute/path/to/isolated/qemu-aarch64 \
  python3 tests/host/linux_x86/test_qemu_shared_async.py
python3 scripts/test-qemu-precache-experimental.py /absolute/path/to/isolated/qemu-aarch64
```

Candidate SHA256 is
`3f4c0b364460833379075cd7a4e5e6e722f1f25b302b36f545190de2c1bae7fd`;
async patch SHA256 is
`c6d303811736be5d73e0ace3623171c5640f9279207fc28479995cc8b8413297`.
The pinned clean build used verified local subprojects, two jobs and a 4 GiB
scope, followed by an isolated counter-only rebuild. Binary and diagnostics
are disposable under `/tmp/idroid-qemu-async-build3`, not deployed runtime.

These synthetic results do not prove every fork interleaving or resolve the
existing persistent image identity/inode reuse, mapping invalidation and full
CPU-feature key gaps. Session integration is still being tested. Shared-multi
remains experimental and async is OFF by default; no guest activation or
animation/cold-launch speedup is claimed.

## Async writer regression checkpoint: native sanitizer coverage

`test_shared_tb_store.py` now provides a reproducible unittest entry point for
the six native C suites: store, concurrent publication/lookup, try-find,
read-only open, crash-tail recovery and asynchronous transport. Each builds
with strict warnings, runs in temporary storage and has a timeout. Root ran
all six with AddressSanitizer/UndefinedBehaviorSanitizer successfully, plus
all 12 real-exec daemon tests. Leak detection was disabled because this
environment's tracer prevents LeakSanitizer operation; this is not a leak
check. Socket tests ran outside the restricted sandbox, which denies their
socket buffer configuration. Reproduce with:

```sh
ASAN_OPTIONS=detect_leaks=0 IDROID_TEST_SANITIZERS=1 \
  python3 -m unittest discover -s tests/host/linux_x86 -p test_shared_tb_store.py
python3 -m unittest discover -s tests/host/linux_x86 -p test_shared_tb_writer_daemon.py
```

Terra's isolated QEMU candidate builds successfully; real translated fork and
fallback checks and Luna's session lifecycle integration remain in progress.
These native component results do not establish QEMU fork safety or a guest
performance gain. Async remains disabled on the guest.

## Async writer phase 3a: nonblocking read-only initialization

`shared_tb_try_open_packed_reader` opens an existing tagged cache read only,
without creating, writing, repairing or truncating it. It uses nonblocking
shared-file locking and validates private-file ownership, format/size and
committed index contents; missing/busy stores permit private translation.
Failed opens leave fd=-1 and destroy their mutex. Root independently compiled
and ran its strict-warning test successfully; missing/symlink/ambiguous-format,
writer contention and later append visibility are covered. This removes the
need to use the writer's exclusive open on the async reader-init path, but
index reads/page faults can still take time. QEMU integration and fork tests
are being built separately; no async flag was enabled on the guest.

## Async writer phase 2b: named daemon and bounded ownership

The native writer daemon has a named 0600 SEQPACKET socket in an owned 0700
directory, a single writer-owned tagged core store, and at most 32 accepted
same-UID clients. Its persistent store path can be configured separately from
the runtime socket directory. It refuses foreign/pre-existing socket paths,
checks ownership before cleanup, and does not accept client-supplied paths.
Producer connection is nonblocking/CLOEXEC; a forked client's close does not
shutdown the parent's inherited connection. Shutdown drain is best effort and
reports possible loss. The standalone child-stop helper accepts a caller-owned
pidfd and refuses nonchildren/reaped identities; a later independent session
CLI must use its own verified pidfd/poll lifecycle, not this child-only API.

Root reran all 12 real-exec daemon tests successfully, including separate
socket directories with persistent recovery, corruption/path refusal,
multi-client/fork-close, malformed messages and bounded pidfd termination.
No QEMU/session integration, full QEMU build or guest activation was performed.
Legacy untagged stores are intentionally not repaired by this daemon; use a
separate tagged async cache until an explicit verified migration exists.

## Async writer phase 2a: crash-tail recovery and reproducible input

Writer-only `shared_tb_open_packed_recover` validates the committed prefix
under exclusive file lock before trimming only an uncommitted final tail.
New packed files carry a record-size marker; recovery refuses untagged legacy
files and size mismatches rather than guessing between 2048/4096-byte records.
Normal legacy opens remain compatible. Existing caches were not modified or
migrated. Tests cover a killed writer between body and commit, preserved
prefix/reopen/write, malformed middle, committed corruption and legacy/size
refusal. Root compiled and reran the recovery fault test successfully.

The experimental QEMU patch is an aggregate against pristine base
`698104725efad4b29079d857dfdebbd804e34c99`, not the normal already-patched
checkout. Builder preparation now archives that pinned Git object, applies
experimental then multi patches with zero fuzz, and records source/patch hashes
without copying dirty checkout files. `--prepare-only` and an isolated build
root support inexpensive validation; tests clean their own generated source.
Root reran both builder tests successfully, including unchanged canonical
checkout verification. Full QEMU async integration/build remains pending.

## Async writer phase 1: standalone transport and try-lookup

The standalone process-writer API sends bounded copied key/payload records in
one nonblocking Unix SOCK_SEQPACKET message. Routes are configured by the
writer, never supplied as client paths. Queue saturation, disconnect and
oversize reject persistence; no synchronous write fallback is introduced.
The writer owns separate store/index/mutex instances, validates peer/socket
and message boundaries, and disables a route on persistence error.

`shared_tb_try_find()` offers try-mutex and nonblocking shared-file-lock
refresh; contention returns EAGAIN for private translation. Existing blocking
lookup is preserved. This is not formal lock-free I/O: pread/page faults and
file operations may still take time. Root independently compiled and ran the
process/socket writer suite and try-find suite with strict warnings/timeouts;
both passed. Tests cover payload copying, saturation, duplicates, malformed
messages/ancillary FDs, disconnect/no SIGPIPE, injected write failure, inherited
transport across fork, lock contention and partial-tail rejection.

This milestone is NOT integrated into QEMU or session launch, remains disabled,
and was not enabled on guest. Named-listener/exec lifecycle, bounded shutdown,
crash-tail recovery and QEMU reader/map/once fork coordination still gate
integration. Transport fork tests do not prove those broader properties.

## Async persistence prerequisites: index synchronization

Review confirmed synchronous `shared_tb_intern()` calls from TB recording and
found that find/refresh touched the same index without the intern mutex.
`shared_tb_find()` now uses that per-store mutex around lookup/refresh, with
the existing mutex-then-file-lock order and errno preserved on return. A real
store stress test runs simultaneous publication and lookup, exact duplicates,
payload validation and error/unlock cases. Terra ran five stress repetitions;
root independently compiled/reran that test and the existing store test with
strict warnings and timeouts; both passed. Multi-file tests also passed 5/5.

This is a correctness prerequisite, not an async-writer implementation or
speedup: lookups can contend, inherited custom locks still need fork proof,
and store lifetime remains caller-owned. No guest/runtime was changed. A
background thread cannot safely be inserted without writer/index/fork lifetime
coordination. The claimed 800–900 MiB/15 s and watchdog causality have not been
established by these component tests. Current source defaults to 64 MiB on
larger hosts unless explicitly overridden; the old background-cap boot failure
still prohibits treating in-place cap resizing as a safe shortcut.

## Multi-TB runtime switching disabled pending lifetime proof

Review mitigation supersedes the earlier PR_SET_NAME routing checkpoint:
the multi-file patch's runtime switching hook is now an explicit no-op.
Initial store selection via IDROID_GUEST_EXE remains; dynamically renaming a
process no longer closes/reopens its app store underneath translators. No
unsafe opt-in override was added. A real extracted-hook regression performs
50,000 name changes with a concurrent FD reader and a fork; the FD remains
valid in parent/child. Root reran all five focused tests; isolated patch
application/reversal with zero fuzz was checked by Terra.

No complete QEMU rebuild or live shared-mode test was performed for this
mitigation. Existing shared-multi binaries predate it and must be rebuilt
before treating them as mitigated. The active private-TB session was untouched.
This removes the identified runtime-close path only; inherited custom locks,
map invalidation/SMC, image identity and ASLR replay still need behavioral
coverage. Successful prior boots do not close those experimental safety gates.

## Current-HEAD review: browser regressions and experimental TB risk

At review of `491ad187`, the browser and recovery Node harnesses failed on
the current focus-cancellation listeners. Luna corrected their window/document
event mocks and added actual blur cancellation/last-coordinate ordering
assertions. Root reran all six browser/recovery/input/peripheral/location/
network suites successfully. No product behavior was changed by this fix.

Terra's review identified an experimental multi-TB store lifetime risk:
PR_SET_NAME can close/reopen a global app store while translation threads use
it; introducing a new lock alone also needs fork-order proof. Mapping cache
invalidation and persistent image identity need additional tests. Host inspection
confirmed the active session uses private TB 128 MiB with shared TB disabled;
it was not restarted or changed. A conservative runtime-switching mitigation
is being implemented; prior successful boots do not prove these race cases.

## `CF_PCREL` user-mode & per-app `PR_SET_NAME` routing for `shared-tb-multi` (2026-12-30)

- **Implementation:**
  1. Enabled `CF_PCREL` in `target/arm/cpu.c` when `IDROID_QEMU_SHARED_TB_MULTI=1`
     so generated user-mode AArch64 TBs are PC-relative and safely shareable
     across ASLR slides (`state.cflags & CF_PCREL` -> `key->pc = norm.image_offset`).
  2. Added `idroid_switch_multi_store()` / `idroid_app_store` in
     `accel/tcg/idroid-shared-tb.c` (via `idroid_apply_process_tb_cap` on
     `prctl(PR_SET_NAME)`), routing UI apps (`Preferences`, `MobileSafari`,
     `Files`, `WidgetRenderer_Default`, etc.) to `app_<name>.tb` while keeping
     background daemons in `shared_core.tb` (preventing 13 GiB daemon TB
     duplication) and falling back to `shared_core.tb` for `dyld_shared_cache` hits.
- **Verification:**
  - `python3 -m unittest tests/host/linux_x86/integration/test_multi_file_tb_cache.py`: **4/4 PASS** (`0.311 s`)
  - `python3 scripts/test-qemu-precache-experimental.py build/host-kernel-tools/qemu-shared-multi-run/build/qemu-aarch64`: **PASS** (`precache_smc_fork_threads: "pass"`)
  - Live `--gpu --shared-tb-multi` Boot 1 (`124 MiB` `shared_core.tb`) -> Boot 2
    (`168 MiB` `shared_core.tb`, `backboardd` `connected: true`, `0` `signal 11`).

## `shared-tb-multi` `SIGSEGV` (`signal 11`) RCA & `CF_PCREL` guard (2026-12-30)

- **Root Cause:** In `tools/linux_x86/patches/qemu-10.2-shared-tb-multi.patch`,
  `idroid_pre_key()` unconditionally overwrote `key->pc = norm.image_offset`
  without checking `state.cflags & CF_PCREL`. In QEMU user-mode (`!CF_PCREL`),
  generated x86_64 code embeds absolute guest `state.pc` constants (with the
  recording boot's ASLR slide). Replaying a `shared_core.tb` hit on a second
  boot with a different ASLR slide caused `launchd` to jump/read at the stale
  slide (`signal 11`, status `0xb`).
- **Fix (RED -> GREEN):**
  1. Added `test_multi_tb_patch_guards_pc_normalization_with_cf_pcrel` in
     `tests/host/linux_x86/integration/test_multi_file_tb_cache.py` (**RED**).
  2. Guarded `key->pc = norm.image_offset` with `if (state.cflags & CF_PCREL)` in
     `tools/linux_x86/patches/qemu-10.2-shared-tb-multi.patch` ->
     `test_multi_file_tb_cache.py` **3/3 PASS** (`0.176 s`).
  3. Rebuilt `build/host-kernel-tools/qemu-shared-multi-run/build/qemu-aarch64`
     (`patch --fuzz=0`, `ninja` `[3/3]`), passed
     `scripts/test-qemu-precache-experimental.py` (`precache_smc_fork_threads: "pass"`),
     and verified two consecutive live `--gpu --shared-tb-multi` boots (Boot 1
     populated `124 MiB` `shared_core.tb`; Boot 2 stayed `RUNNING` with
     `backboardd` connected and `0` `signal 11`).

## Wallpaper ASTC format 204 RCA & `idroid-always` PNG fallback (2026-12-30)

- **Root Cause:** `+[PUIImageOnDiskFormat defaultFormat]` (`0x1B409055C`) in
  `tools/fwprep/cache.go` only had `padCPU: true` (`idroid-cpu`) without
  `always: true` (`idroid-always`). On Linux `x86_64` with `--gpu-bundle` on
  desktop Vulkan GPUs lacking ASTC (NVIDIA GTX 1660 Ti), `PosterBoard`
  generated/loaded ASTC snapshots (`Composite.atx`, Metal pixel format `204`),
  which `reims-vgpu` refused (`rt-refused-texture-format-204`), leaving the
  Home Screen wallpaper black.
- **Fix (RED -> GREEN):**
  1. Updated `TestPadCPUOverlayIncludesWallpaperAndAppFallbacks` in
     `tools/fwprep/cache_test.go` to require `0x1B409055C` in `alwaysFile`
     (`idroid-always`) -> confirmed **RED**.
  2. Added `always: true` to `0x1B409055C` in `tools/fwprep/cache.go` ->
     `(cd tools/fwprep && ./with-apfs.sh test ./...)` **GREEN** (`idroid/tools/fwprep`,
     `aea`, `lzraven`), rebuilt `build/host/fwprep` / `build/linux-x86_64/fwprep`,
     and ran `fwprep cache -patch-only` to add `1b409055c 14016280` to `idroid-always`.
- **Note for existing rootfs:** Pre-existing `Composite.atx` files under
  `/var/mobile/Library/Application Support/PRBPosterExtensionDataStore/*/Extensions/*/SnapshotBundles/*/Snapshot.pks/Resources/Composite.atx`
  from earlier boots remain ASTC until refreshed (e.g. re-saving wallpaper in
  Settings or clearing `SnapshotCache.cachedb`).

## Per-Device Peripheral Connection & Web UI Toggles (2026-12-30)

- **Objective:** Implement independent per-device Connect/Disconnect toggles in the
  Web UI and corresponding backend device bridges for Keyboard, Mouse/Pointer,
  Microphone, and Camera with isolated teardown and unexpected-disconnect recovery.
- **Revision:** Baseline `b4edc209`.
- **Agents:** Hydrogen Medium (Coordinator), Hydrogen Low (Backend & Device
  Bridges), Helium Low (Web UI & Client Input/Media Capture).
- **Architecture & Protocol:**
  - **Control & Transport:** `GET /api/peripherals`, `POST /api/peripherals`, and
    multiplexed WebSocket `/input` supporting `peripheral_control` ->
    `peripheral_status` (`disconnected` / `connecting` / `connected` / `error`),
    `hid_key`, `hid_pointer`, `hid_wheel`, and binary opcode `2` frames (`0x01`
    stereo 48 kHz PCM16 for Mic; `0x02` + `<II` + NV12 for Camera), while
    preserving legacy `{phase, x, y}` touch events.
  - **Backend Bridges (`docker/idroid_web_panel/`):**
    - `peripheral_device.py` (`DeviceType`, `DeviceState`, `PeripheralStatus`)
    - `hid_bridge.py` (`HidBridge`: `IDKB`/`IDKK`/`IDMD`/`IDPT`/`IDCR` over
      `PanelBridge.send_raw()`, held-key & held-button tracking + release)
    - `mic_bridge.py` (`MicBridge`: `mic-pcm.fifo` & `mic-demand.fifo` mode
      `0600` in `--peripheral-home`, non-blocking write & clean unlink)
    - `camera_bridge.py` (`CameraBridge`: `camera.sock` Unix socket server,
      1-byte stream ID + `FrameSize[2]` + NV12 frames, clean unlink)
    - `peripheral_manager.py` (`PeripheralManager`: per-device state machine +
      `disconnect_all()` on WebSocket close)
    - Wired in `docker/web-panel.py` (`--peripheral-home` loopback-gated) and
      `tools/linux_x86/linux_session.py` (`--peripheral-home str(root.parent)`).
  - **Web UI (`docker/idroid_web_panel/page.html`):**
    - Added `#peripherals-panel` with 4 independent Connect/Disconnect toggles,
      status badges, and error alerts (`role="alert"`).
    - Keyboard USB HID Usage Page `0x07` mapping (including `MetaLeft` -> `0xE3`
      Command), input-field guard, and held-key release on `blur`/`visibilitychange`/disconnect.
    - Mouse pointer & wheel forwarding when connected (leaving touch unchanged
      when disconnected) and held-button release on `blur`/disconnect.
    - Microphone (`getUserMedia({audio})`, 48 kHz stereo PCM16) and Camera
      (`getUserMedia({video})`, RGBA -> NV12) with `track.stop()` on disconnect.
- **Tests Executed (after final edit):**
  - `python3 -m unittest discover -s tests/host/linux_x86/unit -p "test_*.py"`: **63/63 PASS** (`1.263 s`)
  - `python3 -m unittest discover -s tests/host/linux_x86/integration -p "test_*.py"`: **86/86 PASS** (`40.393 s`)
  - `python3 -m unittest discover -s scripts -p "test_web_panel*.py"`: **25/25 PASS** (`12.763 s`)
  - `node --test scripts/test_web_panel_peripherals.js scripts/test_web_panel_location.js scripts/test_web_panel_network.js scripts/test_web_panel_input.js`: **8/8 PASS** (`156.89 ms`)
  - Note: pre-existing `test_web_panel_browser.js` and `test_web_panel_recovery.js` fail under `node --test` due to unmocked `window` at pre-existing `window.addEventListener('blur', cancelActivePointer)` in `page.html`.
- **Open / Next Steps:** Run live booted iDroid session verification on Linux x86_64 host with physical Keyboard/Mouse/Mic/Camera hardware to confirm end-to-end `backboardd` HID, `audiomxd` `DigitalMic`, and `cameracaptured` NV12 preview behavior.

## Multi-file TB cache foundation, `shared_tb.pool` >100 MiB RCA & GPU/widget diagnostics (2026-12-30)

- **Objective:** Diagnose why `shared_tb.pool` plateaus above ~100 MiB, implement
  the opt-in Multi-file TB Cache (`shared_core.tb` + `app_<name>.tb`) foundation,
  and correlate post-boot widget/animation/Settings bottlenecks across QEMU,
  `ikernel`, and `gpu-host`.
- **Revision:** Baseline `737d9443`.
- **Agents:** Hydrogen Medium (Coordinator), Hydrogen Low (`shared_tb` RCA &
  Multi-file TB Cache), Helium Low (`gpu-host` / `reims-vgpu` / widget metrics).
- **Root Causes Confirmed:**
  1. **`shared_tb.pool` >100 MiB plateau (`store.c` + `qemu-10.2-shared-tb-experimental.patch`):**
     `shared_tb_open_packed()` hardcodes `record_size = 2048` B (`HEADER_BYTES 16`
     + `IdroidPreKey 328` + `IdroidPreMeta 48` + payload `<= 1656` B), while
     `idroid_pre_record()` / `idroid_pre_key()` drop TBs with `tb->size > 256`,
     `yield` (`0xd503203f`), `svc #0` (`0xd4000001`), cross-page
     `(pc & 4095) > 3840`, or `PAGE_WRITE_ORG`, leaving ~55k–60k eligible TBs
     (~109 MiB) out of `262,144` max records. `IdroidPreKey` also keys on raw
     `state.pc` and `idroid_exe_base` (causing ASLR/PIE misses), and
     `shared_tb_intern()` serializes all processes/threads on `flock(LOCK_EX)`.
  2. **Widgets & post-boot contention (`/tmp/idroid-x86-session/ikernel.log`, `gpu-host.log`):**
     Even with `chronod`/`WidgetRenderer_Default` on P-cores and 120s jetsam
     grace, `runningboardd` still issues `ChronodWidgetExtensionWatchdog`
     (`0x3e9`) kills and `WidgetRenderer_Default` signal 9 kills.
     `gpu-host.log` shows `rt-pipeline-cache-misses: 1779` vs `hits: 1345`
     (`55.89 s` `rt-pipeline-creation-ns`, `max 2.05 s`; `1773`
     `pipeline-create-replies`, `51` `>16 ms`, `6.09 s` total), `56,334`
     `rt-in-pass-barriers` (required for `!raster_order` correctness on GTX
     1660 Ti), and `5.6 GiB` `rt-downloads-cache-view` (intentional discrete-GPU
     staging per `work/src/reims-vgpu/docs/video/bugs.md:328`). `gpu/host/gpu_perf.hpp:486-493`
     already suppresses repeated nice-13 render-priority refusal logs per thread.
- **Implementation:**
  1. `tools/linux_x86/shared_tb/store.h`, `tools/linux_x86/shared_tb/store.c`:
     Added `SHARED_TB_LARGE_PACKED_RECORD_SIZE` (`4096` B), `shared_tb_open_packed_sized()`,
     in-process `pthread_mutex_t` serialization before `flock(LOCK_EX)`, and an
     in-process index fast-path in `shared_tb_intern()` to skip `open("/proc/self/fd/...")`
     and `flock(LOCK_EX)` when an immutable published record is already indexed.
  2. `tools/linux_x86/domain/tb_cache_policy.py`,
     `tools/linux_x86/domain/boot_cache_warmer.py`,
     `tools/linux_x86/linux_session.py`:
     Added SOLID `TbCachePolicy` routing system/dyld binaries to `shared_core.tb`
     and app bundles to `app_<name>.tb`, extended `BootCacheWarmer` to accept
     multiple TB stores, and wired opt-in `--shared-tb-multi` /
     `IDROID_SESSION_SHARED_TB_MULTI=1` (`IDROID_QEMU_SHARED_TB_MULTI=1`,
     `IDROID_QEMU_SHARED_TB_DIR`).
  3. `tools/linux_x86/patches/qemu-10.2-shared-tb-multi.patch`, `scripts/build-qemu-shared-experimental.sh`:
     Generated clean `diff -u` patch targeting `accel/tcg/idroid-shared-tb.c`
     (verified `patch --dry-run --fuzz=0` cleanly on `build/host-kernel-tools/qemu-shared-run.ruuAhf/source`),
     wiring `idroid_select_multi_store_path()` (using `IDROID_GUEST_EXE` with
     `exec_path` fallback), `idroid_open_multi_store()` (`4096` B packed records),
     and `idroid_normalize_pc()` backed by a binary-searched in-process `/proc/self/maps`
     cache + anonymous-page ring cache (eliminating per-TB `/proc/self/maps` opens
     that caused high CPU and `frames: 1` boot stall in the initial multi-TB live test).
     Rebuilt isolated experimental `qemu-aarch64` in
     `build/host-kernel-tools/qemu-shared-multi-run/build/qemu-aarch64`
     (SHA-256 `81935d0c59693f288619fe46be61832554f48b09a52242df09d909b902c80d8f`)
     without replacing the live QEMU binary; `scripts/test-qemu-precache-experimental.py`
     passed (`precache_smc_fork_threads: "pass"`), and multi-file routing verified
     `app_Preferences.tb` (`24,576` B) with `prehit pc=` hits on second run.
  4. `VkPipelineCache` persistence verification (`reims-vgpu` / `gpu-host.cpp`):
     Verified `reims-vgpu` persists its pipeline cache under
     `/home/bit01/.cache/reims-vgpu-rt/pipelines-*` (`12.0 MiB -> 19.4 MiB`,
     `rt-translations-loaded: 903 -> 1529`, `rt-translations: 3 -> 68` in
     `/tmp/idroid-x86-session/gpu-host.log`); `56%` pipeline misses (`1125 -> 2599`)
     reflect first-time `VkPipeline` variant compilation rather than a missing or
     reset `cache_dir` in `gpu/host/gpu-host.cpp`.
  5. `tools/linux_x86/domain/widget_metrics.py`,
     `tools/linux_x86/infrastructure/widget_log_parser.py`,
     `tests/host/linux_x86/unit/test_widget_metrics.py`:
     Extended RED->GREEN to track `rt-refused-texture-format-204` and per-PID
     `ChronodWidgetExtensionWatchdog` lifetimes.
- **Tests Executed (after final edit):**
  - `python3 -m unittest discover -s tests/host/linux_x86/unit -p "test_*.py"` : **57/57 PASS** (`1.071 s`)
  - `python3 -m unittest discover -s tests/host/linux_x86/integration -p "test_*.py"` : **84/84 PASS** (`40.233 s`, including `test_multi_file_tb_cache.py` compiling `store.c` and verifying 4096 B / 3000 B payload intern & find)
  - `ctest --test-dir build/linux-x86_64/platform-tests --output-on-failure`: **15/15 PASS** (`0.03 s`)
- **Open / Next Steps:** Pass a clean QEMU 10.2 baseline to `scripts/build-qemu-shared-experimental.sh` to build `qemu-aarch64` with `qemu-10.2-shared-tb-multi.patch`, wire `idroid_helper_table` into TCG helper-call emission if helper-bearing TBs are persisted, and run matched live A/B boots.

## `WidgetSheddingPolicy`, `libreims_vgpu.so` build check & render-pass analysis (2026-12-29)

- **Objective:** Protect widget extensions and `WidgetRenderer_*` during heavy
  boot in `kernel/proc.cpp`, verify `libreims_vgpu.so` rebuild prerequisites,
  and audit `reims-vgpu` / `metal2vulkan-runtime` `in-pass barriers` &
  `rendering_interrupts`.
- **Revision:** `482af4f1` (plus `WidgetSheddingPolicy` & handoff commit).
- **Agents:** Hydrogen Medium (Coordinator), Hydrogen Low (`WidgetSheddingPolicy`,
  `kernel/proc.cpp`, `ikernel`), Helium Low (`libreims_vgpu.so` build prereqs,
  `render_encoder.rs` / `surface_cache.rs` analysis).
- **Findings & Implementation:**
  1. **`WidgetSheddingPolicy` (`kernel/widget_shedding_policy.h`, `kernel/proc.cpp`, `tests/host/platform/widget_shedding_policy_test.cpp`):**
     Extracted SOLID `WidgetSheddingPolicy` (CodingPlan audit: 0 errors/warnings)
     blocking non-severe (`pct >= 10%`) `early_appex` and `WidgetRenderer_*`
     shedding for the first `120s` of boot (`kWidgetBootGraceNs`). Rebuilt
     `build/linux-arm64/ikernel` (`[50/50]`) and ran `ctest` (`15/15 PASS`).
     Live A/B boot (`p4-widgetshed-20261229`) showed `0` jetsam at 75s,
     `43` jetsam post-Home, `T2=143.5s`, `14,471.2 MiB` PSS (`133` procs),
     while `ChronodWidgetExtensionWatchdog` (`6`) and `WidgetRenderer_Default`
     `signal 9` (`4`, from `runningboardd`) still occurred — proving those
     kills originate from `runningboardd`/`chronod` extension timeouts under
     cold QEMU translation rather than `ikernel` jetsam.
  2. **`libreims_vgpu.so` Rebuild Blocker:** `cargo rustc --release -p reims-vgpu-c --lib --crate-type cdylib --no-default-features`
     in `work/src/reims-vgpu` failed in `sdl3-sys v0.7.4+SDL-3.4.22` CMake
     configure because `XSCRNSAVER` (`libxss-dev`) is not installed on the
     host; existing `build/linux-gpu/host/lib/libreims_vgpu.so` (`62f091a7...`)
     was retained unmodified.
  3. **`reims-vgpu` / `metal2vulkan-runtime` Hitches (`render_encoder.rs:4304,6538,8004,8605`):**
     `in-pass barriers` (`pixel_ordered()` -> `VK_DEPENDENCY_BY_REGION_BIT`)
     and `rendering_interrupts` (`interrupt()`) are required for correctness on
     GTX 1660 Ti (`!raster_order`) for in-place attachment reads and feedback
     loops; skipping them risks rendering corruption.
- **Tests Executed:** `ctest --test-dir build/linux-x86_64/platform-tests`
  (15/15 PASS), `./scripts/idroid-x86 smoke` (PASS), CodingPlan
  `audit_solid_and_completeness.py --strict` on `kernel/widget_shedding_policy.h` (PASSED).

## Boot cache warmer, `shared_tb.pool` scaling & animation/shader findings (2026-12-29)

- **Objective:** Investigate `shared_tb.pool` ~78 MiB behavior, add safe
  boot-time caching, diagnose `WidgetRenderer_ primitive_color_fragment: status 1`,
  and measure animation frame pacing and Settings cold launch.
- **Revision:** `f99ab8d1` (plus handoff update).
- **Agents:** Hydrogen Medium (Coordinator), Hydrogen Low (`BootCacheWarmer`,
  `shared_tb.pool`), Helium Low (`metal2vulkan` `RGB84442P` / `gpu-host` profiling).
- **Root Causes Verified:**
  1. **`shared_tb.pool` (~75–78 MiB):** No hardcoded 78 MiB cap exists in
     `tools/linux_x86/shared_tb/store.h` (`SHARED_TB_MAX_RECORDS = 262144` ×
     `2048` B = `512` MiB max). Enabling `IDROID_SESSION_SHARED_TB=1` grew
     `/home/bit01/idroid-ipad/cache/shared_tb.pool` from `77,946,880` bytes
     to `113,876,992` bytes (`109 MiB`), while `idroid_pre_record()` filters out
     TBs with `tb->size > 256`, `total > 1696` bytes, or `yield`/`svc`.
     However, `IDROID_SESSION_SHARED_TB=1` slowed cold boot (`SpringBoard`
     start `15.74s` vs `6.97s`, first frame `66.8s` vs `45.2s`), so it remains
     opt-in (`disabled` by default).
  2. **`WidgetRenderer_ primitive_color_fragment: status 1`:** `gpu-host.log`
     records `Translation-Format ... attachment format 542` (`MTLPixelFormatRGB8_444_2P`)
     alongside `rt-refused-texture-format-204 6` (`ASTC4x4LDR`). Source
     inspection of `work/src/metal2vulkan` (`ycbcr_renders`, `write_conversion`,
     `renders_planes`) and `work/src/reims-vgpu` shows `RGB84442P` is already
     supported on current `idroid` HEAD; the staged `build/linux-gpu/host/lib/libreims_vgpu.so`
     (Dec 28) predates or diverges from that source.
  3. **Animation stutter & Settings launch:** `gpu-host.log` shows high
     render-pass churn (`98,074` in-pass barriers and `18,795` restarts in
     40.7s), `30.4%` pipeline cache misses (`1,271.2 ms` reply time), and
     `7.1 GiB` `rt-downloads-cache-view`. On settled Home swipes, `PanelBridge`
     recorded `p50=21.69 ms`, `p95=240.90 ms`, `p99=430.32 ms`, `49/61`
     intervals `>16.6 ms`, `0` dropped frames. `Settings` cold launch had zero
     `Preferences` shader refusals and improved from `3,824.9 ms` (post-boot
     contention in P0) to `775.9 ms` (settled with `BootCacheWarmer` + 64 MiB
     + unpinned `chronod`/widgets).
- **Implementation:**
  - `tools/linux_x86/domain/ports/page_cache_advisor.py`,
    `tools/linux_x86/domain/boot_cache_warmer.py`,
    `tools/linux_x86/infrastructure/adapters/posix_fadvise_page_cache_advisor.py`,
    `tools/linux_x86/linux_session.py`,
    `tests/host/linux_x86/unit/test_boot_cache_warmer.py` (`f99ab8d1`):
    SOLID `POSIX_FADV_WILLNEED` prewarmer for `dyld_shared_cache_arm64e*`
    (both `Cryptexes/OS` and `System/Library/Caches`) and `shared_tb.pool`
    (0 errors/warnings in CodingPlan `audit_solid_and_completeness.py`).
- **Tests Executed:** `test_boot_cache_warmer.py` (3/3), `test_widget_metrics.py`
  + `test_idroid_x86_widget_scheduling.py` + `test_translation_cache_cap.py`
  + `test_session_lifecycle.py` (42/42), `unit/application` (31/31),
  `unit/domain` (16/16), `test_measure_panel_swipes.py` (16/16),
  `test_benchmark_linux_x86_ipad.py` (7/7), `test_web_panel_bridge.py` (17/17),
  `test_web_panel.py` (8/8), `./scripts/idroid-x86 smoke` (PASS).

## Memory cap (64 MiB TB) & widget scheduling optimization (2026-12-29)

- **Objective:** Reduce per-process QEMU TCG RAM overhead and diagnose/improve
  slow Home widget loading on Linux `x86_64` (`i5-13500`, 32 GiB RAM, GTX 1660 Ti).
- **Revision:** Baseline `d330decb`; milestone commits `cdd5b924`, `76f70157`,
  `dbf6b207` (plus regression test alignment & handoff).
- **Agents:** Hydrogen Medium (Coordinator), Hydrogen Low (Memory & QEMU),
  Helium Low (Home & Widgets).
- **Root Causes:**
  1. `default_translation_cache_mib()` in `tools/linux_x86/linux_session.py`
     defaulted to `128` MiB on `>= 24 GiB` hosts; with `MADV_HUGEPAGE` in
     `tcg/region.c`, top processes (`SpringBoard`, `backboardd`, `chronod`,
     etc.) committed `131,068 KiB` `Private_Dirty` each (`102,400 KiB`
     `AnonHugePages`), driving total PSS to `16,196.7 MiB` across 138
     processes (`9,391.7 MiB` `anon_exec_pss`) and `478–517 MiB` estimated
     `CPUJumpCache` (`TB_JMP_CACHE_BITS=14`, 256 KiB/thread).
  2. Host memory pressure dropped `MemAvailable / MemTotal` below 35%,
     triggering `ikernel` `early_appex` jetsam sheds (`91` sheds post-Home,
     repeatedly killing widget extensions).
  3. `scripts/idroid-x86` pinned `chronod` (`IDROID_E_CORES`) and all widget
     `.appex` / `WidgetRenderer_*` processes (`--e-cores-widgets`) to E-cores,
     causing `6` `ChronodWidgetExtensionWatchdog` kills and delayed widget
     spawns; `gpu-host` also logged `WidgetRenderer_` `primitive_color_fragment: status 1` pipeline refusals.
- **Implementation:**
  1. `tools/linux_x86/domain/widget_metrics.py`,
     `tools/linux_x86/infrastructure/widget_log_parser.py`,
     `tests/host/linux_x86/unit/test_widget_metrics.py` (`cdd5b924`): SOLID
     T0–T7 widget lifecycle value object and log parser (0 errors/warnings in
     CodingPlan `audit_solid_and_completeness.py`).
  2. `tools/linux_x86/linux_session.py`,
     `tests/host/linux_x86/integration/test_translation_cache_cap.py`,
     `tests/host/linux_x86/integration/test_session_lifecycle.py` (`76f70157`):
     capped `default_translation_cache_mib()` at `64` MiB on `>= 24 GiB` hosts
     (verified via `probe_translation_cache.py` to avoid 16/32 MiB thrashing
     with identical 131k-block speed to 128 MiB).
  3. `scripts/idroid-x86`,
     `tests/host/linux_x86/unit/test_idroid_x86_widget_scheduling.py` (`dbf6b207`):
     removed `chronod` from default `IDROID_E_CORES` and removed
     `--e-cores-widgets`.
  4. Evaluated opt-in `IDROID_QEMU_NO_THP=1` (`QEMU_MADV_NOHUGEPAGE` in
     `tcg/region.c`); live multi-process PSS was unchanged (`14,266.1 MiB` vs
     `14,235.8 MiB`), so the QEMU patch was reverted cleanly.
- **Measured Live Results (Matched Cold Boots, `~/idroid-ipad/root`, `--gpu`):**
  - **75s checkpoint:** P0 (`128 MiB`) 138 procs, `16,196.7 MiB` PSS (`117.4 MiB/proc`), `9,391.7 MiB` `anon_exec_pss`, `24` jetsam sheds vs P2a (`64 MiB`) 147 procs, `14,746.5 MiB` PSS (`100.3 MiB/proc`, `-14.6%`/proc), `7,697.3 MiB` `anon_exec_pss` (`-18.0%`), `0` jetsam sheds; P3b (`64 MiB` + unpinned widgets) 151 procs, `15,125.4 MiB` PSS (`100.2 MiB/proc`), `0` jetsam sheds, widget `.appex` spawns 5–10 s earlier (`FindMyWidgetItems` `56.7s` vs `61.3s`, `WeatherWidget` `60.3s` vs `70.2s`, `StocksWidget` `63.6s` vs `75.0s`).
  - **Post-Home checkpoint:** P0 `15,634.7 MiB` PSS (`119` procs), `91` jetsam sheds, `6` watchdogs, `T2=148.1s` vs P2a `13,298.5 MiB` PSS (`-14.9%`, `122` procs), `42` jetsam sheds (`-53.8%`), `T2=142.2s` vs P3b `14,235.8 MiB` PSS (`131` procs), `46` jetsam sheds, `T2=147.8s` (Clock/Calendar/Maps/Weather rendered by `170s`).
- **Tests Executed (after final edit):** `test_widget_metrics.py` + `test_idroid_x86_widget_scheduling.py` + `test_translation_cache_cap.py` + `test_session_lifecycle.py` (42/42), `unit/application` (31/31), `unit/domain` (16/16), `test_measure_panel_swipes.py` (16/16), `test_benchmark_linux_x86_ipad.py` (7/7), `test_web_panel_bridge.py` (17/17), `test_web_panel.py` (8/8), and `./scripts/idroid-x86 smoke` (PASS).
- **Known Limitations & Remaining Work:** `ChronodWidgetExtensionWatchdog` (`6` kills) and `WidgetRenderer_Default` `signal 9` kills still occur during heavy cold boot; `gpu-host` `WidgetRenderer_` `primitive_color_fragment: status 1` pipeline refusal remains open in `metal2vulkan`/`reims-vgpu`; `TB_JMP_CACHE_BITS` (`14 -> 12/13`, ~400 MiB potential savings) and `execve`-time per-role `-tb-size` remain future P2 candidates if `>= 20%` total PSS reduction is required.

## P5 soak and rollback rehearsal tooling (2026-12-29)

Added `tools/linux_x86/application/use_cases/evaluate_p5_soak.py`
(`evaluate_soak` enforcing >= 30-minute duration, <= 5% PSS growth, bounded
thread/FD growth, zero audiovisual defects, and final panel connectivity;
`build_rollback_plan` emitting structured control restore commands and 10-trial
reproduction metadata) and `scripts/run_linux_x86_p5_soak.py` (CLI sampling
`/proc` resources and `/status`). All P5 checklist offline suites passed:
`tests/host/linux_x86/unit/application` (31/31), `unit/domain` (16/16),
`test_measure_panel_swipes.py` (16/16), `test_benchmark_linux_x86_ipad.py` (7/7),
`test_web_panel.py` (8/8), `test_web_panel_bridge.py` (17/17),
`test_native_panel_encoder.py` (6/6), `test_compare_linux_x86_p3.py` (2/2),
`test_process_identity.py` (6/6), `test_scene_recognition.py` (5/5), and
`test_capture_linux_x86_control.py` (5/5). Live 30-minute soak execution,
matched AB/BA boot runs, and physical input-to-glass camera validation remain
open (host guest session is currently stopped).

## P4 slow-client MJPEG non-blocking verification (2026-12-29)

Audited `docker/idroid_web_panel/panel_bridge.py` and `docker/web-panel.py`:
`PanelBridge._loop` already retains only the latest pending frame in
`self._pending_frame`, and `/stream.mjpg` copies `bridge.jpeg` under
`bridge.cond` before writing outside the lock with a 5 s socket timeout.
Added `test_mjpeg_slow_client_does_not_stall_fast_client` to
`scripts/test_web_panel_bridge.py` verifying that a stalled `/stream.mjpg`
consumer does not block a concurrent fast `/stream.mjpg` consumer and that
both handler threads exit cleanly on close. `test_web_panel_bridge.py`
passed 17/17 and `test_web_panel.py` passed 8/8. Combined with bounded
WebSocket pointer move cadence (`54993611`), offline P4 web-input and
slow-client panel protections are tested; live matched AB/BA boot runs
remain open while the guest session is stopped.

## P3 readiness gate, manifest validator, and CLI runner (2026-12-29)

Added `tools/linux_x86/application/use_cases/validate_p3_readiness.py`
(`validate_readiness` enforcing 30 s CPU stability and scene margin;
`validate_paired_manifests` verifying matched `cohort`, `guest`, `display`,
`control`, and `runtime` fields except the declared `independent_variable`)
and `scripts/compare_linux_x86_p3.py` (CLI adapter loading paired boot
directories `manifest.json`, `trials.jsonl`, `coverage.json`, and
`samples.jsonl`, running `ComparePairedBootRuns`, and writing JSON/Markdown
reports). Offline suites passed: `tests/host/linux_x86/unit/application`
(23/23), `tests/host/linux_x86/unit/domain` (16/16),
`test_compare_linux_x86_p3.py` (2/2), `test_measure_panel_swipes.py` (16/16),
`test_benchmark_linux_x86_ipad.py` (7/7), `test_process_identity.py` (6/6),
`test_scene_recognition.py` (5/5), `test_capture_linux_x86_control.py` (5/5),
`test_performance_window.py` (3/3), and `test_linux_process_sample_source.py`
(3/3). Live AB/BA boot execution and physical input-to-glass camera
validation remain open (host guest session is `STOPPED`).

## P3 nearest-rank p99 and paired AB/BA boot comparison (2026-12-29)

Extended `MetricSummary` (`tools/linux_x86/domain/value_objects/metric_summary.py`)
and `SummarizePerformanceRun` (`tools/linux_x86/application/use_cases/summarize_performance_run.py`)
to compute nearest-rank `p99` alongside `p50`, `p95`, `maximum`, and
`over_100ms_ratio`. Added `ComparePairedBootRuns`
(`tools/linux_x86/application/use_cases/compare_paired_boot_runs.py`) to
validate matched `(cohort, scenario)` AB/BA boot pairs, compute deterministic-seed
paired bootstrap 95% confidence intervals on `B - A`, flag insufficient P3
sample counts (`< 5` boot pairs, `< 100` trials, `< 1000` frame intervals), and
evaluate P5 acceptance gates (`>= 10%` primary improvement with `ci95_high < 0`,
`<= 5%` regression on other metrics, zero functional failures). Unit suites
passed: `tests/host/linux_x86/unit/application` (16/16),
`tests/host/linux_x86/unit/domain` (16/16), and integration suites
`test_performance_window.py` (3/3) and `test_linux_process_sample_source.py`
(3/3). No live AB/BA boot pair has been executed yet.

## P1c process identity and scenario-driven benchmark support (2026-12-29)

Added `scripts/process_identity.py` with injectable `proc_root` to snapshot
`{pid, start_time, exe, boot_id}` before and after scenarios and classify
transitions as `resumed`, `new`, or `unknown`. Extended
`scripts/scene_recognition.py` with configurable `crop_box` and `ScenarioSpec`,
and updated `scripts/benchmark_linux_x86_ipad.py` with `default_p1c_scenarios()`
(`home_ab`, `home_ba`, `settings_scroll`, `files_recents`, `switcher_toggle`)
and injectable `process_snapshotter` recording `process_identity_before`,
`process_identity_after`, and `process_transition` in schema 4 reports.
Unit suites passed: `test_process_identity.py` (6/6),
`test_scene_recognition.py` (5/5), `test_measure_panel_swipes.py` (16/16),
`test_benchmark_linux_x86_ipad.py` (7/7), and `test_capture_linux_x86_control.py`
(5/5). Live Settings/Files/Switcher reference fixtures and guest runs remain open.

## Non-Android DisplayOut stub alignment (2026-12-29)

Updated the `#ifndef __ANDROID__` `DisplayOut` stub in
`gpu/host/display_out.hpp` to match the current `gpu/host/gpu-host.cpp`
interface (`wait_until_showing` `still_hidden` out-parameter, `defers_color()`,
three-argument `ShowingFn`, and three-argument `note_presented()`). Added
`tests/host/linux_x86/display_out_stub_test.cpp`; both the stub test and
`gpu/host/gpu-host.cpp` syntax check (`-Wall -Wextra -Werror` against
`build/gpu-patches/reims-vgpu`) pass. `scripts/build-linux-gpu-host.sh`
requires `IDROID_REIMS_VGPU_DIR` to point at a patched `reims-vgpu` tree
containing `RgfxSharedEventNames.hpp`. No live GPU-host binary was replaced.

## Bounded WebSocket pointer move cadence (2026-12-29)

WS pointer moves now send the first position immediately, then retain one
latest pending move at a 60 Hz cadence, matching the Home command workload.
Release/cancel bypasses the timer and flushes that position before its edge;
ACK/backpressure/failure ordering is retained. Pointer cancellation uses the
last real coordinates rather than potentially synthetic zero coordinates.
Luna's fake-monotonic 1 kHz burst, endpoint/ordering tests and nine real-socket
backend tests passed; root reviewed the diff and reran the JS suite. This
prevents unnecessary high-rate move bursts but has no measured physical-touch
or total-animation speedup claim. Other UI/renderer bottlenecks remain.

## Read-only control manifest capture (2026-12-29)

`scripts/capture_linux_x86_control.py` captures verified process generations,
argv/executable/payload hashes, mapped GPU-library inode/hash, git diff hashes,
host metadata/ASLR and separately time-bounded panel/status observations. PID
reuse fails capture; unavailable evidence is explicit. Python source hashes
are labeled on-disk only and do not prove what the process loaded. It does not
inspect firmware or guest Data. Five focused tests passed and root reran them.
A host smoke before the final metadata-only corrections is saved at
`build/performance/p3-control-manifest-smoke/manifest.json`. This tool supports
freezing a control; a smoke manifest is not a matched A/B acceptance result.

## Compiler-tuning candidate rejected for deployment (2026-12-29)

An offline QEMU B added only `-mtune=native` to the clean replay's C/C++ flags,
retaining x86-64-v3 ISA and the same patched source/configuration. All eight
checksums in the predeclared NEON TBL/TBX microbenchmark matched. Six paired
repetitions gave inconsistent case signs; aggregate median case time was
1.70% slower, and sampled package temperature ranged 36–54 C, exceeding the
predeclared 5 C rejection threshold. This confounded narrow microbenchmark
supports no speedup claim. B was not deployed; existing guest/runtime stayed
unchanged. Method/results: `build/p0-provenance/mtune-ab-method.txt` and
`mtune-ab-results.json`.

Root verified GPU-host 330825 remains live and maps runtime
`libreims_vgpu.so` SHA-256 `62f091a7cb38fbe441044d4d1732cb6ba2a9941785489f39eda21049cf5179c4`,
matching the existing build output byte-for-byte. The artifact's source
revision is not established by the older setup/failed-build logs. Do not infer
that recent isolated metal2vulkan patch tests updated this live library.
An earlier sandbox-only missing-PID conclusion was corrected by host access;
no new GPU exit was established.

## Animation publication and thread diagnostics (2026-12-29)

The 40-trial screen's passive collector finished with 1490 connected polls,
4161 publication sequences, no internal sequence gaps/resets/request errors
and pending-encode-drop snapshots 0/0/0. In strict first-two-second motion
windows, 39/40 trials supplied 1736 publication intervals: p50 19.32 ms,
p95 111.76 ms, maximum 629.68 ms and 99 intervals above 100 ms. Same windows'
encode p95 was 7.53 ms, queue p95 0.086 ms and receive p95 5.49 ms. These
observations motivate investigating upstream of encoding, without proving a
causal stage or physical display cadence. Collector boundaries were not
persisted in that artifact; future reports now include them.

A new read-only thread sampler records generation-checked CPU/runnable wait,
missing threads, batch time brackets and its own cost. Queue and total encode
stage metrics are retained by the panel collector. Root reran six sampler,
12 sequence/collector and three window tests successfully. A coordinated 55 s
diagnostic completed three confirmed swipes; the fourth was rejected before
dispatch after the panel collector ended. Its third full confirmation window
is only partially covered by panel metrics, so this is not a four-trial run.
In the sampled ~1.55 s portions of each first-two-second window, SpringBoard
and backboardd each consumed roughly 1.4–1.8 s summed thread CPU, with much
smaller observed runnable wait. CPU includes guest and QEMU, parallel threads
overlap, and lifecycle gaps are excluded; this is not a latency decomposition.
Sampler cost was 906.8 ms CPU over 55.04 s, not compared against control.
Artifacts: `build/performance/p3-prep-thread-frame-diagnostic/` and sibling
`p3-prep-thread-frame-diagnostic-p2a/`; screen collector is in
`build/performance/p1b-home-functional-screen-20261229-p2a/`.

Prepared dyld/readahead caches already exist; ordinary QEMU JIT is private and
does not persist at restart. The dormant ~77 MB shared pool has a 512 MiB
packed ceiling but remains disabled for this guest. No boot snapshot or shared
JIT was enabled. Full P3 A/B and native-smoothness acceptance remain open.

## Clean QEMU replay and canonical host test comparison (2026-12-29)

An isolated QEMU v10.2.0 base plus eight tracked normal patches configured and
built successfully under `build/p0-provenance/`; source content for the 11
patched files, effective compiler flags and main configs match the canonical
source/build. Exact pinned dependencies were recorded, without modifying the
canonical source/runtime. The fresh executable SHA-256 is
`a0f0b37a81ffa3eea6e78f41086cab9c434544816493b3677d1e5cba85a469c2`.
QEMU loaded sections differ across source/build roots, so this proves clean
replay and comparable tested behavior, not byte-identical runtime reproduction.

Host-permission translation runs compared the actual canonical QEMU against
the isolated build. SIGSYS (three contexts), process_vm_rw, DCZ, mremap alias,
panel scan, table lookup, indirect dispatch and four cacheline cases passed
on both. Three known failures remain on both: two shared-clone variants and
private-thread file-table isolation. Suite exit remains nonzero. The panel
scan generated fixture was corrected to include `<array>` and the current
Picture `bgr10xr` field; no product code was changed. Logs are
`build/p0-provenance/qemu-translation-tests-canonical.log` and
`qemu-translation-tests-isolated-host.log`. The deployed binary was retained.

## Completed schema 4 Home functional screen (2026-12-29)

The background run completed after the earlier credit interruption. Its report
contains 40 confirmed terminal attempts (20 A→B and 20 B→A), 40 durable armed
records and 20 inspection records; process exit was zero. Terra reviewed all
20 saved inspection JPEGs: ten A and ten B destinations agree with the expected
labels. Guest principal 330831 remained alive. Artifacts are under
`build/performance/p1b-home-functional-screen-20261229/`.

This closes that Home functional screen, not physical input/display latency,
app interactivity, matched A/B or P3 acceptance. The earlier transient false
positive and guest-loss evidence remain separate failures; they are not erased
by this successful run. Passive coverage/animation analysis and isolated QEMU
build verification are being reviewed before selecting the next experiment.

## Automated screening interrupted by workspace credits (2026-12-29)

Terra and Luna stopped with workspace-out-of-credits errors during the
coordinated 40-attempt Home functional screen and passive collection. Root's
artifact check found 33 terminal records, all labeled confirmed by schema 4,
in `build/performance/p1b-home-functional-screen-20261229/trials.jsonl`.
This is an in-progress checkpoint, not 40/40 completion or independent visual
acceptance. Underlying tool processes may still finish; inspect their final
reports before any further input. Saved inspection JPEGs require review.
No P3 acceptance or animation improvement is claimed. A 15-line uncommitted
change to `scripts/measure_linux_x86.py` remains from Luna and needs review.
Clean QEMU configure succeeded but compilation remains paused to avoid
perturbing the screen. Restore workspace credits before resuming subagents.

## P1b schema 4 post-release/end-window verification (2026-12-29)

The probe/benchmark no longer accept a target matched only during the gesture.
Schema 4 counts target frames published strictly after successful action
completion and keeps observing until the cutoff, invalidating later wrong or
unknown scenes. A classified GET must complete within 250 ms of that cutoff;
a stalled final read cannot retain an earlier tentative success. The eight-
second budget reserves up to 100 ms for shutdown. Reports separate tentative
confirmation from terminal observation, preserve raw first-change timing and
expose the cutoff. These semantics must not be pooled with schema 3 latency.
Validated start_page selection permits known-page recovery without swapping
fixture identities. Root reran 16 swipe and five benchmark tests successfully,
including during-POST/transient-target/stalled-terminal-read counterexamples.

The user reserved the guest for automated testing. A separately journaled
Home gesture from Settings Battery returned 204 and Home A was visually
observed after eight seconds; widgets were still loading. No replay was sent.
Evidence is under `build/performance/p1b-v4-home-20261229/`. New acceptance
trials wait for readiness and independently checked references.

## Home confirmation false positive: P3 blocked (2026-12-29)

After reboot reached Home, a diagnostic A→B→A probe initially reported two
confirmations (2.636 s and 1.436 s). A later visual check showed the final
page was B, contradicting the reported reverse destination; the intended
fresh reference pair also both showed B. The reverse result is therefore a
functional false positive, not an accepted latency sample. The planned
20-trial screening was cancelled without further input or threshold changes.
Original evidence is retained under
`build/performance/p1b-home-functional-20261229/` and is superseded by this
correction for acceptance purposes. Early animation matches must not satisfy
final destination verification. P1b/P3 live gates remain blocked while the
probe is changed to require post-release evidence and end-window consistency.

## P2a identified independent frame collection (2026-12-29)

Metrics now expose process stream identity, connection generation and the
generation of each frame publication. Coverage/sample keys use those fields
with frame sequence, keeping reconnects and duplicate timestamps separate.
Panel history collection runs independently of procfs sampling with a bounded
join, explicit exceptions/shutdown failure and client-thread CPU/poll costs.
Coverage also retains cumulative per-connection pending-encode-drop snapshots;
window-relative drop totals remain unknown without an exact-start baseline.
Disconnected, unavailable, empty-window and observed states are distinct.

Luna's 11 sequence tests, three window tests and 16 bridge tests passed; root
reran the 14 collector/window tests. Passive startup smoke is under
`build/performance/p2a-live-smoke/`: all 11 polls connected, no failures,
no in-window publications, no reported pending drops, collector CPU 29.16 ms
and total poll wall time 40.01 ms. These are boot-time functional observations,
not an idle A/B or latency result. Global/window-boundary publication coverage
and camera/display acceptance are not established by this change. Main procfs
sampling can still delay CLI exit; it no longer stalls frame polling.

## Guest loss during acceptance preparation (2026-12-29)

Host-visible checks found original principal guest PID 272391 gone, GPU-host
272388 and viewer 325284 still alive, and only an orphan QEMU runningboardd
process among the inspected guest roles. No SpringBoard/backboardd producer
or panel peer was observed; HTTP status was healthy but `connected:false`.
Filtered logs contain jetsam and WidgetRenderer pipeline refusals without a
proven causal exit record. The pre-restart snapshot is
`build/p0-provenance/stale-frame-diagnostic.txt`. Sandbox STOPPED observations
alone were not used to reach this conclusion.

The failed session was stopped and restarted normally with the existing Data,
private TB 128 MiB, shared TB disabled and NVIDIA. New principal PID is 330831,
GPU-host 330825. No rootfs reset or runtime binary replacement was performed.
Guest functional acceptance is paused until Home and fresh identified frames
are verified again. This reliability failure prevents P3 acceptance; it is
not relabeled as a successful trial or hidden by the restart.

## Fresh-observation gate and isolated build evidence (2026-12-29)

After a viewer-only reload, one journaled diagnostic Home action completed in
about 0.607 s but no fresh changed frame was observed within its eight-second
window. The probe stopped without retry; evidence is under
`/tmp/idroid-p1b-refresh-20261229/`. Read-only HTTP frame/metrics/status requests
all returned 200 in under 1 ms, with only the pre-input frame available. This
does not establish a blocked HTTP worker or the guest's final destination.
The probe now labels this `observation_timeout` and describes a worker not
stopping before deadline without attributing a cause. Eleven swipe and five
benchmark tests passed after that reporting clarification.

An isolated ikernel build in `build/p0-provenance/linux-arm64` completed;
all 14 platform tests passed. Comparison in `build/p0-provenance/` found all
runtime code/data sections byte-identical to the existing ikernel. The file
hash difference was traced to embedded build-directory strings in debug
tables. Normal QEMU clean-source replay remains open. No runtime binaries or
guest Data were replaced. Fresh-frame/live scenario acceptance still blocks
P3 execution; the protocol can be reviewed independently.

## P3 protocol preparation, execution gated (2026-12-29)

The [P3 Home protocol](linux-x86-p3-protocol.md) predeclares manifests,
readiness, outcomes, cohort separation, AB/BA boot pairing, sample counts and
rollback rules for server-observed Home trials. This advances protocol design
only. P0 build/control provenance, Home fixture/live P1b acceptance and complete
P2a evidence still gate P3 execution. Settings/Files/switcher interactivity and
P2b presentation acceptance remain separate open gates. A protocol document
does not establish near-native behavior. The isolated kernel build and 14
platform checks passed; its hash differs from the current runtime artifact,
so provenance comparison is still open. The live guest was not replaced.

## P1b durable Home benchmark integration (2026-12-29)

Terra unified the Home gesture descriptor and reference loading between the
swipe probe and benchmark. Schema 3 adds explicit terminal outcomes and
fsync'd armed intents/terminal records before another dispatch; journal
creation also syncs its directory. Unknown input stops the sequence without
automatic replay or recovery. The benchmark requires references and reports
Settings as unavailable rather than tapping an unverified icon. Its internal
timestamp-deduplicated metrics are explicitly diagnostic, not P2a coverage.
Root reran all 11 swipe and five benchmark tests successfully.

Live diagnostic fixture preparation returned HTTP 204, but no new identified
frame was observed at the two-second check. The full eight-second observation
was not performed, so the final destination is unknown. No retry was sent and
active input was paused pending a panel reload. The running panel also predates
the focus-loss fix. Live acceptance is still open; no interactivity, full P1b
gate or P3 execution acceptance follows from these unit/integration tests.
Current host inventory is under `build/performance/p0-current-control/`;
it records the live private-TB128/NVIDIA state, executable hashes, HEAD and
working-tree summary. Clean-build provenance remains unverified.

## P2a publication sequence evidence with Luna (2026-12-29)

The collector now emits `coverage.json` alongside the existing summaries. It
tracks overlapping publication sequences, internal unobserved ranges, apparent
counter resets, failed polls and missing sequence/timestamp evidence. Global
coverage remains unknown because the metrics endpoint lacks stream identity
and window boundary coverage is not established. Gaps do not prove guest frame
drops. Missing HTTP metrics samples remain in samples.jsonl, including failures
without sequence keys. Eight focused coverage and three window tests passed,
including the root integration rerun. No live measurement was performed for
this change. Independent frame collection and stream identity remain P2a work.

## Web focus-loss touch cancellation (2026-12-29)

Terra added cancellation of an active pointer when the window loses focus or
the document becomes hidden. It uses the last contact coordinates and the
existing ordered HTTP/WebSocket transport; subsequent up/lost-capture events
do not duplicate the cancel. Deferred controls remain gated by release ACK.
The Node input regression and eight HTTP tests passed; root reviewed the
change and reran the Node test. No live focus-loss or physical-touch test was
performed. Background browser timer throttling remains a limitation.

## Persistent ordered web pointer transport (2026-12-29)

Terra implemented an optional WebSocket pointer path at `/input`; Luna
implemented the backend and protocol/socket tests. Moves no longer wait for
one HTTP response each. A gesture selects its transport at down, preserves
ordered edges, coalesces buffered moves and waits for a release ACK before
HTTP controls. Uncertain socket failure stops input without replay. HTTP is
retained when a socket is unavailable at gesture start. The backend validates
origin, handshake, bounded masked text, exact fields and contact transitions,
and cancels a held touch on disconnect. Nine socket tests, eight HTTP tests,
the Node input regression and all 33 lifecycle tests passed after integration.

Root tested a separate C++ panel on 8081 against the running NVIDIA guest:
36 paced moves over 600 ms switched Home pages, visually confirmed; release
ACK arrived in 0.610 s including the gesture. Reverse gesture ACK also passed.
This was an API client, not physical touch or a browser presentation test.
The reproducible synthetic localhost benchmark is
`python3 scripts/benchmark_web_input_transport.py --moves 120 --trials 3`.
Across three ABBA blocks with equal delivered events, median wall time was
19.20 ms HTTP and 1.88 ms WebSocket; combined client/server process CPU was
20.51 ms versus 2.29 ms. Connections were established before timing and moves
were unpaced, so these results measure transport throughput/overhead only.
They cannot establish native UI latency or guest rendering speedup.
The earlier lifecycle startup failure did not reproduce after backend edits
finished; all 33 tests now pass.
The main viewer on 8080 was reloaded with the new code, preserving ikernel
PID 272391 and GPU-host PID 272388. It reconnected with C++ encoding and fresh
frames; `/input` returned HTTP 101 and completed a normal WebSocket close.
Refresh existing browser tabs to load the new pointer code. The temporary
8081 test viewer has exited. Browser/physical-touch latency is still unmeasured.

## Shared JIT pool capacity clarification (2026-12-29)

Host inspection found `/home/bit01/idroid-ipad/cache/shared_tb.pool` at about
75 MiB with an older modification time. The active session has no shared-TB
flag and uses private QEMU TBs at 128 MiB per process. The pool is dormant.
The packed store permits 262144 records of 2048 bytes plus a 4096-byte header,
so its existing ceiling is already 512 MiB plus header. File occupancy is
neither this capacity nor resident memory. Do not pad the pool to a target
length: record validation and meaningful cache contents matter. Raising the
ceiling to 1 GiB would also require expanding the per-process index and
measuring startup and PSS costs. The prototype retains unresolved CPU-model
and unwind coverage; this inspection does not enable it for the current guest.
Session status now reports shared TB enabled/disabled explicitly and labels
the backing file size as disk occupancy, with unavailable instead of zero for
a missing file. The three new status regressions passed. The full lifecycle
suite had a panel-startup failure while web backend work was in progress;
rerun it after integration before relying on a full-suite result.

## P2a fixed measurement window with Luna (2026-12-29)

`gpt-6-luna` reviewed P2a and implemented a fixed end timestamp for all frame
polls, including the final history fetch. Resource scans completing after that
deadline become explicit `sample_completed_after_window` misses. Missing polls
use a bounded reporting timestamp sentinel with no value. Three window tests
passed, including a slow procfs scan. Root live smoke collected 26 frame samples
in a requested two-second window: encode p50/p95 4.03/5.06 ms, receive
3.18/3.65 ms. This is not an A/B or a full P2a acceptance. Sequence/connection
coverage, ring-loss reporting and separating resource scans from frame polling
remain open. An earlier ten-second inventory sample reported about 20.1 GiB
PSS and encode p50 4.07 ms; it predates the fixed-window change and cannot be
treated as a matched control. Full P0 build reproducibility remains unverified.

## P1b bounded action checkpoint with Terra (2026-12-29)

`gpt-6.1-terra` implemented observer arming before dispatch, observation during
the POST, dispatch/completion timestamps and one shared deadline for input and
observation. Reports use schema 2 and preserve previous fields. An uncertain
or unfinished worker ends the sequence; Python cannot revoke a dispatched HTTP
action. Eight tests passed, including a transition during POST, a stuck input
and a late frame. Root integration on the current NVIDIA/C++ guest confirmed
two Home swipes at 0.667 s and 1.220 s server observation, with successful
action completions and no input/metrics errors. The initial live attempt was
rejected because Home page two was active; it sent no swipe. Shared gestures,
durable outcomes, recovery, benchmark integration and interactivity coverage
remain before full P1b acceptance. No browser latency A/B or native-smoothness
acceptance was established.

## P1b pre-dispatch frame filter (2026-12-29)

The swipe probe now excludes identified frames published before its dispatch
timestamp from response and confirmation measurements. A regression covers
the timestamp boundary; all five swipe tests passed. On the running guest two
Home swipes passed with identified frames, observed confirmation at 1.007 s
and 1.318 s, and no reported metrics errors. This is server observation, not
input-to-glass or an A/B. P1b remains incomplete: the worker's timeout and
cancellation, durable outcomes, and observer arming still need the plan's
coverage. No native-smoothness claim follows from these two trials.

## Web input event coalescing (2026-12-29)

Live follow-up with the checkout panel and C++ encoder: the Home gesture
returned from Safari and two page swipes using references captured from this
session were confirmed with distinct frame identities and no reported input or
metrics errors. Server observation to confirmed scene was 0.775 s and 1.333 s;
the first changed server frames were at 0.556 s and 0.452 s respectively.
This is one two-swipe run, driven through the HTTP gesture endpoint, not a
physical touch test, browser pointer-path test, A/B or input-to-glass latency.
An earlier run with old references confirmed the first page then rejected the
second starting scene; visual inspection showed the second page. The fresh
references are local artifacts under `/tmp`, not committed fixtures. Browser
automation was unavailable in the session; CPU and browser latency A/B remain
open. The guest was left on Home.

Follow-up: when the viewer tab is hidden, status, location and network HTTP
polls are skipped and checked again at five-second intervals. On return to the
tab those indicators may take up to five seconds to refresh. The MJPEG stream
and guest frame encoder are unchanged. The Node input regression and diff check
passed; no browser CPU or latency A/B was obtained because the browser control
surface was unavailable. The running guest displayed Safari, so it was left
undisturbed. Frame identity headers were observed from the current live panel.

The web viewer now batches pointer moves to the next animation frame, keeping
the latest position and flushing it before up/cancel. Down and end remain
ordered by the existing HTTP queue; right mouse clicks no longer create guest
touches. A Node regression checks coalescing, ordering and right-click handling;
the web HTTP suite passed 8/8 and bridge suite 16/16. This reduces redundant
move requests when input arrives faster than browser painting, but no CPU,
latency or real-touch A/B measurement has been performed for this change.

## P0 host inventory checkpoint (2026-12-29)

Follow-up panel selection: on native Linux the launcher previously selected a
stale staged web panel even while using binaries from `build/`. That panel
lacked frame-identity headers. The native launcher now defaults to the checkout
panel; `/mnt/` still uses the staged copy. An explicit panel override remains
available. A regression test confirms native selection despite a stale staged
panel. Lifecycle tests passed 29/29 before the additional targeted test, which
also passed; panel HTTP and bridge suites passed 8/8 and 16/16. In the previous
guest session manual swipes visibly reached both Home pages, but the automated
two-frame confirmation failed because the old panel lacked identity headers.
The session was restarted to verify the updated panel; guest boot and the live
two-frame test must be checked after Home is ready.
The source panel defaults to Pillow unless configured; native startup now
supplies the built C++ encoder when present and honors an explicit override.
The first restarted session predates this encoder adjustment and reports
Pillow, so it must not be used as a C++-encoder performance control.

The same session subsequently reached the Vietnamese Home screen: visual
inspection confirmed Home and the panel reported 136 frames. The earlier
single boot-logo frame was an incomplete observation during a slow boot, not
evidence of a stuck boot. A two-swipe follow-up did not run because the saved
page1/page2 reference images failed the current distinct-scene validation;
refresh and calibrate the reference set before using it. This confirms Home
was displayed, not interactive stability or completion of P0.

Follow-up: the panel eventually published one 1488×2266 frame. Visual
inspection showed the Apple boot logo, not Home; repeated status reads still
reported one frame. The guest logged repeated `asd` aborts and jetsam events,
so stability and interactive acceptance remain unverified. On native Linux,
`scripts/idroid-x86` intentionally selects build binaries without automatic
staging; runtime staging is automatic only under `/mnt/` or when explicitly
requested. The differing hashes therefore identify distinct artifacts rather
than proving that the running executable was unexpectedly replaced. Reproduce
the build and investigate boot progress before freezing the P0 control.

At `e0d40556` the host initially had no running iDroid session and the
worktree was clean. The eight P0 Python suites passed 42 tests with host
localhost access. Started an iPad session using the existing Data and NVIDIA:
the process command line selects private QEMU TBs at 128 MiB and the NVIDIA
ICD. The session lives in `/tmp/idroid-x86-session`.

The running QEMU and ikernel were selected from `build/`, not the staged
runtime: their SHA-256 hashes were respectively `d1f5c87df37f9cf55062c7453cb665dcc836a9235ba2cc249c591d4a6ad196ba`
and `73b67bd6628c904ddb62a8549e2177e24fa2dd238b52772c5d856f68511ef360`;
the staged hashes were `c5f0ddfa3894f2f5b9ef5ec41a239541ed7246ab5f525902fbdd2e27d3064912`
and `d4933236b75f7ef27dbc22286e473b333213e9d8adb7ae449d683f96f3edeb65`.
Reconcile and reproduce those binaries before using this as a control. The
panel connected but had no frame at this checkpoint; the guest log included
repeated `asd` aborts and GPU host logged refused camera compute pipelines.
These observations do not establish the cause of the missing frame. P0 and
guest interaction acceptance remain open; no P1 latency result was obtained.

## Metal2vulkan patch port and NVIDIA regression (2026-12-29)

The restricted dual-source input-attachment patch was reapplied after all
112 upstream patches at `9d1c797c`. The earlier investigation mistakenly
examined the unpatched pin after `git am --abort` reset the full series.
The current series retains `render_pass_inputs()` and its fallback.
The port keeps both the upstream wide-lines capability and the restricted
dual-source capability, uses `device.properties.limits`, and bumps the
runtime cache version from 2747 to 2748. It updates the render-pass test
that had assumed feedback-loop support always meant dynamic rendering.
The patch was exported from the isolated idroid branch with the GPU source
workflow. The original working checkouts under `work/src` were untouched.

On GTX 1660 Ti with NVIDIA driver 595.112.07, LLVM 21 and the Vulkan
validation layer, the GPU-configured XR blend group passed 9/9, render-pass
group 26/26, and memoryless group 18/18. One render-pass test initially
failed the old test assumption, then passed with the selection check above.
The XR test for the native second-output path logged large colour differences
as diagnostics while returning success. The suite also reported validation
messages it classifies as known false positives. These results do not prove
that every XR blend matches Metal or establish guest performance.

The GPU input-attachment group also passed 6/6, and the fetch group passed
27/27 on the same NVIDIA device. The fetch group first exposed a test that
assumed a feedback-loop-capable device always used that path. Its options now
mask dual-source blending for that test, which forces the intended feedback
loop. A separate `--nocapture` run verified it executed on NVIDIA. The
independent GPU patch workflow applied both source series cleanly, compiled
the changed metal2vulkan patch and compiled all 70 reims-vgpu commits against
it. A final clean-series check is still needed after exporting the fetch test.

The limited dual-source capability regression passed on pinned nightly Rust.
The runtime unit suite passed 498 tests with two ignored and two doc tests
on stable Rust with RUSTC_BOOTSTRAP. The validation runtime fingerprint test
passed. LLVM 18 could not assemble the test fixtures, and the first run lacked
the validation layer. Both were rerun using the existing LLVM 21 and validation
layer under `build/`. No live iPad session or rebuilt guest bundle was tested.

## Upstream synchronization and GPU patch blocker (2026-12-29)

The 133 commits cherry-picked from upstream `origin/main` through
`f1d71c95` were rewritten with the repository maintainer's DCO sign-off.
The Linux x86 build passed, including 14 platform checks and 132 Python
checks. The original Android build attempt could not find the configured NDK.

An isolated GPU source preparation under `/tmp/idroid-gpu-upstream-check`
successfully applied the reims-vgpu series at `54088c08`. Metal2vulkan
at `9d1c797c` applied the upstream series but the Linux patch
`Prefer-input-attachments-for-restricted-dual-source-.patch` did not apply.
After fetching the previous base, a three-way application exposed conflicts
in `floor.rs`, its tests and the runtime version. More importantly, the
previous `render_pass_inputs()` selection and feedback-loop fallback no longer
match the upstream render-pass implementation. Merely combining conflict
markers would not preserve the tested behavior. The isolated checkout retains
the conflict for diagnosis, while the existing patch remains in the series.
Consequently GPU source preparation and GPU acceptance remain blocked.

Next inspect the current render-pass creation, shader variant selection and
fallback paths, port the restricted dual-source selection with tests for
feedback loops, tile reads and multi-output blends, export it through the GPU
patch workflow and verify both complete series on clean source trees. Repeat
Linux and GPU tests before treating this revision as ready for deployment.

## Runtime cache moved beside the guest root (2026-12-29)

The former `work/linux-x86/cache` directory was moved to
`/home/bit01/idroid-ipad/cache`, retaining the shared TB pool and the
microVM kernel and initramfs. The shared-TB session default now resolves to
`<guest-root parent>/cache/shared_tb.pool` and creates the directory when
needed. `IDROID_QEMU_SHARED_TB_STORE` remains an explicit override. The
selected path is recorded in `session.json`, and the benchmark reads that
path instead of assuming the session directory. A missing pool is reported
as unknown, rather than zero. Lifecycle tests passed 29/29, including the
default path, persistence after stop and explicit override. Benchmark tests
passed 4/4, including a custom pool and a missing pool. No live shared-TB
session was run for this relocation. Historical paths below describe older runs.

## P1a scene recognition and live Home check (2026-12-29)

Extracted image comparison and frame freshness into `scripts/scene_recognition.py`.
The swipe probe requires two different frame revisions from one stream, records
first match and confirmation separately, and marks missing frame identity.
A legacy server can still be read, but cannot produce a verified confirmation.
The report records reference hashes, crop, threshold, locale and layout. Frame
publication timestamp is now taken under the publication lock.

On an isolated NVIDIA session at 128 MiB, two Home swipes and then ten
automated swipes confirmed their expected pages with no metrics errors.
A separate 20-swipe check captured one frame per action. Visual review of the
contact sheet agreed with all classifications, ten per Home page. The boot
screen was rejected as unknown. Artifacts are ignored in
`build/performance/p1a-live/`. This validates Home only and does not establish
input-to-glass latency. Settings, Files and switcher reference sets and
negative/transition calibration on their scenes remain. A static scene with
only one published frame cannot be confirmed by repeated reads.

The live runtime used the previous committed panel implementation
`5966b9e4`, so its publication timestamp precedes acquisition of the
publication lock. The corrected timestamp was tested offline after staging.
The guest initially stayed on the boot image before reaching Home. Two early
swipes were attempted, one before Home had settled. The isolated session
was stopped. The fixture suites passed for recognition (5), identity (3),
swipe (4), benchmark (3), bridge (16) and web panel (8). Slow-reader testing
intentionally disconnects a client and causes a server connection-reset log.
Pre-existing local changes were present during testing.

## P1a frame identity checkpoint (2026-12-29)

The web panel now snapshots JPEG bytes, process-unique stream ID, monotonic
revision and publication timestamp together and returns them in HTTP headers.
Revision continues across panel reconnects, while a new bridge gets a new stream
ID. Existing JPEG clients remain compatible. The HTTP integration test covers
no frame, repeated reads, identical successive images and reconnect. One new
test, 16 bridge tests and 8 HTTP tests passed with localhost access. The process
was not run against a live guest. Scene classifier extraction, reference fixtures,
atomicity stress and slow-client testing remain before the full P1a gate.

## P0 inventory in restricted workspace (2026-12-29)

P0 remains blocked: the sandbox cannot identify the host session, its executable,
effective TB configuration, pool mappings or GPU. `scripts/idroid-x86 status`
reported STOPPED in the sandbox namespace; this is not evidence that the host
session is stopped. No session was restarted and no Data or defaults changed.
The observed ASLR setting was 2. Repeat inventory with host process visibility
before selecting a control. Do not enable the failed background cap.

At `1901d3d92c244bfc465e415f856b5a199342eab8`, the previously local changes
and untracked helper fixture remained present. Private evidence including the
diff, fixture, candidate binary hashes, status, commands' output and exit codes
is under `build/performance/p0-inventory.6jWv2r/` (ignored by Git).
The local timeline has fixed 4096 swap and 256 touch limits and filters move
events; it does not establish a fresh complete timeline. The helper fixture and
runner add seven sibling translation/prehit checks, private and unavailable-store
fallback, and SMC/fork/thread coverage; a clean build was not reproduced here.

The benchmark (3), panel (8), summary (2), sample (3), window (2), and
process-sample (3) tests passed. Swipes ran four tests with one socket error;
all 16 bridge tests errored at socket setup because sandbox socket creation was
denied. These are environment blockers, not passing integration results. Rerun
the two suites with localhost access and perform the runtime inventory and clean
build before relying on the control. No live latency measurement was performed.

## Linux x86 responsiveness and benchmark corrections (2026-12-29)

This is the single handoff. Update it after each implementation, measurement,
blocker or rollback in the same signed-off commit as the change. Keep firmware,
guest captures, logs and build artifacts out of Git. Earlier entries describe
their own checkpoints. Verify the running configuration before relying on them.

### Review at `87640b94` (2026-12-29)

Start with [P0 and the detailed execution order](linux-x86-smoothness.md#execution-order-after-the-handoff-review).
Inventory the running binary and local changes, then implement P1a atomic
JPEG identity in PanelBridge and the HTTP handler. The benchmark still
hardcodes an unverified destination and uses 450 ms swipes versus 600 ms
in the separate scene probe. The resource collector polls during the run
and at the end. Verify coverage across the 256-entry ring before timing.

The timeline implementation and helper test changes were local at review.
A checkout of this SHA alone cannot reproduce all previously reported checks.
The shared-TB patch already implements pretranslation lookup and external
PC recognition. Retain the single fault result as limited evidence. Expand
CPU-model and unwind coverage before controlled shared-cache experiments.

On the working tree, four swipe, three benchmark, sixteen bridge and eight
HTTP tests passed outside the sandbox with localhost available. Ten additional
performance tests passed via unittest discovery in their individual directories.
The [plan](linux-x86-smoothness.md) lists commands. No live guest, kernel
build, translator validation or latency acceptance was performed in this review.
Runtime defaults are unchanged.

### Earlier planning checkpoint

The original [responsiveness plan](linux-x86-smoothness.md) started with P1 destination
and process identity checks, then P2 fresh touch-to-display traces. The previous
4,096-swap window filled before input. Keep ASLR and runtime defaults unchanged.
The planning pass reran four swipe and three benchmark tests successfully
outside the sandbox because the local HTTP test needs a socket. No live retest.

At `76aab695`, the benchmark switched to nearest-rank p50/p95, counted unchanged
images and verified destinations, and renamed `settle_ms` to
`last_observed_change_ms`. It records blocking HTTP action time. Polling starts
after that action and can miss motion. Final difference uses the actual last
image. Failed Home input stops the run. The change left the encoder untouched.

**Runs v1–v7 below verified zero destinations.** Their server JPEG observations
cannot establish launch success, readiness, FPS, input-to-glass latency or a
speedup. Remeasure matched workloads. Classify PSS by mapping before attributing
memory to the guest heap. Pool size alone cannot establish RAM savings.

## Shared TB implementation and live history (2026-12-29)

This consolidates the experimental records previously kept separately.
See the [exported patch](../../tools/linux_x86/patches/qemu-10.2-shared-tb-experimental.patch)
and [cache design](qemu-shared-translation-cache.md). Earlier posttranslation
and unexported descriptions below are historical.

- In `translate-all.c`, `cpu_restore_state` and `cpu_unwind_state_data`
  recognize external host PCs via `idroid_external_contains`. A SIGSEGV
  fixture with a faulting LDR at 0x1000 recovered at `fault_pc=0x400890`
  with `recovered=1` both cold and on prehit. Precache and shared tests passed.
  This covers one fault path. CPU-model isolation and broader signal/unwind
  coverage remain open before another controlled comparison.
- The patch added `idroid_map_lock`, page hashing and bounds checks to reuse
  one mapping per 4 KiB store page. Immutable mappings survive ordinary flushes
  until the page limit. Metadata validation moved to `idroid_validate_pre_meta`
  with a reusable thread-local checksum. Indexed hits use pread. Misses check
  file size against `indexed_until` before opening and locking another fd.
  A 5,000-record packed-store test passed.
- Eligibility expanded from integer operations and 128-byte windows to address
  generation, selects, multiply, loads/stores with %gs guest base, conditional
  branches, division, SIMD, FP and atomic helpers. The negative conditional
  fixture uses yield. Indirect dispatch returned for RET/BLR, then private TBs
  regained normal chaining and epilogues. Portable helper calls use an absolute
  target via r10. Helper keys include the executable base for matching fork
  layouts. Pure integer keys use zero across exec. Guest opcode screening widened
  to exclude yield and svc while IR checks still apply.
- The trace at `preexit_cleanup` with `IDROID_QEMU_SHARED_TB_TRACE=1` recorded
  prehit/prepublish/translate counts of 0/217/1070 then 217/0/853. The static
  GCC -O2 ARM64 workload progressed from 116 to 217/217 prehits with correct
  output. The store, precache and shared RX tests passed at that checkpoint.
- Session support added `--shared-tb` and `IDROID_SESSION_SHARED_TB=1`, enabling
  portable TB and precache, selecting `qemu-shared-build/qemu-aarch64` when
  available unless overridden by `IDROID_QEMU_AARCH64`. Cache tiers recorded
  at the time were 128 MiB at ≥24 GiB RAM, 64 at ≥12 GiB and 16 below.
  Lifecycle tests passed 27/27. NVIDIA boot reached Home at 1488×2266 with
  the C++ encoder and 44 frames. A later boot had over 120 processes with
  4–7 pool mappings each and an 18 MiB pool in the first minute.
- Capacity grew from 32,768 to 65,536 then 262,144 records. The last version
  used 2,048-byte records, 524,288 index slots, 131,072 mapped pages, 262,144
  page hash slots and 256-byte guest windows. The 512 MiB maximum pool could
  persist at `work/linux-x86/cache/shared_tb.pool`. The store fixture used
  static allocation to avoid overflowing the 8 MiB stack.
- **Failed experiments.** The opt-in PR_SET_NAME region cap
  `IDROID_QEMU_BG_TB_MIB=24` preceded a launchd reboot 0xc00 and exit 0x5200
  before display. Investigate post-fork region size before reuse. Disabling
  ASLR changed the mapping layout and launchd received signal 11. That change
  was removed. A separate placement experiment moved 18 background daemons
  to E-cores to reduce contention on CPUs 0–11.

### Archived NVIDIA sessions

The original `ipad-real-benchmark-v*.json` observations used the shared build
and 128 MiB translation cache. Values below retain the original timing labels
and estimates for traceability. The benchmark correction above supersedes
their interpretation. Memory columns use MiB.

| Run | Context and first JPEG change (ms) | Total PSS | VRAM | Pool |
| --- | --- | ---: | ---: | ---: |
| v1 | Right 466.0, six server frames, idle → active | 18,688.2–19,457.3 | 615 | 30.5 |
| v2 | Indirect dispatch, Settings action 189.2, left 2,318.7, right 1,366.5 | 19,153.6–19,348.3 | 677 | 24.6 |
| v3 | Private chaining, left 482.7, right 1,768.6, Settings 989.2 during startup | 21,806.1–22,110.0 | 679 | 24.6 |
| v4 | E-core placement at 200 s, left 1,375.6, right 1,291.0 | 19,334.3–19,350.3 | 808 | 29.1 |
| v5 | Helper eligibility at 180 s, 153–161 processes | 18,646.9 idle | 615 | 20.0 |
| v6 | 200 s, 25 ms polling, 4/6 changed, reported p50/p95 1,829.7/2,410.2, best 462.7 | 22,143.2–22,145.2 | 615–807 | 52.0–52.1 |
| v7 | Persistent pool at 185 s, reported p50 1,344.0, old settle p50 1,738.5 | 19,197.0–19,500.6 | 677–807 | 62 |
| Warm reuse | Settings 615.8, Files 4,883.9, old settle 5,347.7 with clock widget activity | 18,919.8–19,421.7 | 679–743 | 62–74.3 |

v1 idle had 154 processes and 2,352 threads. PSS split into 18,132.4 MiB
QEMU/guest, 503.2 gpu-host and 52.6 panel. RSS was 45,067.8 MiB, shared
clean/dirty 20,572.8/6,833.7 MiB, swap zero. Pool mappings covered 150/154
idle and 153/160 active processes. The sessions were stopped after measurement.

An earlier separate 256 MiB NVIDIA run (ikernel 233980, gpu-host 233977)
combined hybrid affinity, a latest-frame encoder queue and TCP_NODELAY.
Settings spawned at 0.30 s and appeared at 3.82 s. Files animated at 0.68 s
and appeared at 0.79 s. Ten Home swipes gave JPEG p50/p95 290.9/671.1 →
286.5/643.9 ms and active interval p50/p95 20.6/84.1 → 20.5/81.1 ms.
Mean server frames in one second rose from 27.0 to 28.8. SpringBoard CPU
was a candidate bottleneck. The combined changes cannot isolate a cause.
Panel and lifecycle suites each passed 18/18.

## Precache eligibility regression and reproducible experimental patch

- Added original `translated_precache_helpers.S`: two sequential fork siblings
  independently execute checked FP division, NEON table lookup, scalar load,
  SIMD load/add/store and LSE atomic addition. The parent never executes those
  blocks. The precache runner requires an actual translation and sibling prehit
  for each of seven named entries, plus correct private and unavailable-store
  results. It also runs the existing SMC/fork/four-thread fixture with precache
  explicitly enabled.
- Fixed two eligibility mistakes: an absent x86 guest-base index is `-1`, not
  `0`; and the TCG opcode interval from `ld8u` to `st` includes ALU operations.
  Restrict the environment-pointer check to the separate load/store intervals.
  Before these fixes the memory/atomic entries translated in both siblings;
  afterward all seven entries recorded one translation and one prehit.
- Re-exported the experimental patch relative to the builder's already patched
  QEMU baseline, removing duplicate substrate/diagnostic changes. The builder
  checks a forward-only, zero-fuzz application before copying sources.
  A fresh `scripts/build-qemu-shared-experimental.sh` build succeeded; both
  precache and shared RX runners passed against its independent binary at
  `build/host-kernel-tools/qemu-shared-run.ruuAhf/build/qemu-aarch64`.
- Existing shared RX tests passed (12 common executable pages, seven capacity
  flushes with progressing siblings), as did the store test built with `-Werror`.
  The normal translation suite still fails its two known shared-clone variants
  and private-files test; other checks passed outside the sandbox, including
  process-vm I/O. The sandbox itself blocks process-vm I/O.
- Reports remain ignored under `build/performance/shared-tb/`:
  `precache-helpers-review.json` and `shared-helpers-review.json`. These are
  complemented by `precache-helpers-clean-build.json` and
  `shared-helpers-clean-build.json` from the independent build. These are
  synthetic correctness checks, not latency/RAM comparisons. No live iPad
  restart or performance acceptance was performed. Next: validate CPU-model
  isolation and signal/unwind before another controlled live comparison.

## Cross-process QEMU translated-page prototype

Historical checkpoints follow. See the shared TB implementation history above for later results.

Design and acceptance criteria: [qemu-shared-translation-cache.md](qemu-shared-translation-cache.md).

- **Before export of pretranslation lookup:** two independent QEMU execs ran the
  same ARM64 fixture: the first translated 13 blocks and published 11 records;
  the second translated 2 and recorded 11 prehits. Both printed READY. The
  counter is immediately before `setjmp_gen_code`. The subset accepts basic A64
  integer instructions and IR without helpers, host addresses, guest memory
  operations or constant pools; the key includes the code window, state, host
  features and binary SHA-256. Result, corruption, runtime and RAM tests remain.

- **Opt-in prototype:** the patch and separate builder are exported and an
  independent build and runner passed. Two QEMU processes ran a synthetic ARM64
  fixture after each translated locally, then mapped matching code and search
  bytes RX with `MAP_SHARED` at their original local addresses. Each had 13
  `r-xs` mappings; two sampled pages shared inode/offset and showed
  `Shared_Dirty=4 KiB`, `Pss=2 KiB` in each process. This does not avoid
  translation. Independent evidence is in ignored
  `build/performance/shared-tb/review.json`. SMC/fork, four threads, invalid
  store fallback, default/off modes and seven flushes with progressing siblings
  passed synthetic checks. Safety and iPad impact remain unverified; it is not
  enabled by default. A single 256-TB probe after indexing measured private PSS
  6,279 KiB and cold 3.962 ms versus prototype 8,439 KiB and 6.909 ms. This is
  a small synthetic sample. The translation suite still exits 1 for the two
  previously known shared-clone variants and private-files; indirect dispatch
  and the remaining checks pass. The earlier linear store lookup caused an
  indirect-dispatch timeout, resolved in this run by the index.

- Historical: an experimental store was started in `tools/linux_x86/shared_tb/`:
  page-sized immutable records take caller-supplied keys and bytes and use a
  separate open-file description for each flock operation. A synthetic host
  test passed with eight forks and one independent exec. At that point it was
  not connected to QEMU and did not map executable code.
- Historical: in an isolated QEMU checkout under `build/`, a no-chain prototype returning
  only an exit index with an inline epilogue compiled and ran a synthetic
  1,000-TB ARM64 probe before the shared RX integration. The iPad session binary
  is unchanged.

- At this earlier checkpoint shared executable TBs were unavailable. Upstream `tcg_gen_exit_tb`
  embeds a `TranslationBlock` address, which `cpu_tb_exec` treats as a metadata
  pointer. The x86 backend also embeds helper/epilogue targets and patches
  `goto_tb` branches; metadata contains process-local jump lists, locks and
  addresses. `tb_flush__exclusive_or_serial` resets each process's allocator;
  guest page protection and invalidation are also local. MAP_SHARED or a sealed
  memfd alone does not address these conditions.
- The next step at that time was lookup before translation, beyond sharing pages only
  after local compilation. It needs proven address and translation-state
  compatibility, metadata/unwind, invalidation and lifetime handling, alongside
  lower per-TB page overhead. The earlier fork-snapshot proposal is historical;
  it is not the current prototype's mechanism.

## Quick measurement on the running session

- On the NVIDIA GPU session with a 128 MiB cache, four swipes using
  `scripts/measure_panel_swipes.py` and two local Home reference images all
  reached the expected page. The run collected 222 frames with no metrics
  errors. First server JPEG change took 1308.0 / 557.3 / 232.6 / 333.7 ms;
  destination confirmation took 2721.4 / 1338.0 / 673.5 / 1101.5 ms. The
  session was not restarted.
- This small single-session sample is neither input-to-glass nor an A/B test;
  it does not identify the latency cause or cache effect. Results are in the
  ignored `build/performance/current-swipes.json`. The isolated sandbox could
  not see the host session or sockets, so the measurement ran outside it.
- The enabled timeline recorded source-to-HID-queue-result times for the four
  touch-downs of 1.343 / 0.132 / 0.245 / 0.119 ms, all `queued=1`. The swap
  timeline had already exhausted its 4096-sample cap, so these touches cannot
  be correlated with fresh present events or used to identify the remaining
  delay. A new window with touch and swap on the same clock is needed; do not
  change the cache setting on this sample alone.
- A second run reached all four expected pages, collecting 177 frames without
  metrics errors. First JPEG change took 549.8 / 442.3 / 229.5 / 334.5 ms and
  page confirmation 658.9 / 1211.9 / 667.7 / 1210.8 ms. Across the full
  6.685 s window (including pauses), the SpringBoard main thread consumed
  4.84 s CPU with 0.003 s schedstat runnable wait; two backboardd threads used
  2.60 and 1.53 s CPU. Only threads present at both ends were sampled; this
  does not attribute work to individual swipes. Profile the main thread and
  correlate touch → swap → panel in a fresh window before choosing an
  optimization; no performance change was made from this measurement.
- Host permissions rejected `perf record -e cpu-clock:u` on SpringBoard:
  `perf_event_paranoid=4` and the process lacks the relevant perf capability.
  No system permissions or sysctls were changed, and no profile separating
  QEMU code from translated code was obtained.

## Reusable swipe probe and application transitions

- `scripts/measure_panel_swipes.py` accepts two locally supplied reference
  images, an output JSON path and a panel URL. It validates the starting scene,
  checks each destination, and records failures and missing metrics. Its JPEG
  polling is a server-side proxy, not input-to-glass; its fixed crop and
  thresholds must be checked for the chosen scenes. Socket timeouts are per
  operation, so the eight-second scene window is not a hard total deadline.
  Run `python3 scripts/test_measure_panel_swipes.py` for synthetic and local
  HTTP checks. Two live swipes reached their expected pages with 111 frame
  samples and no metrics errors; reference images stay ignored.
- On a 128 MiB GPU session, images confirmed Home → Settings General → Home →
  Files Recents → Home → Settings General. The reopened Preferences process had
  a new PID, so it was not established to be a warm launch. No precise launch
  latency or app-switcher gesture was measured. The session was stopped.

## Lightweight trace comparison (follow-up)

- Separate 64 and 128 MiB GPU sessions used the same QEMU binary with only
  full-flush trace events enabled. Each produced one parallel-context flush
  and no capacity-flush event through its 20-swipe test. This does not prove
  that code translation or cache size has no other effect.
- Each run reached all 20 expected Home pages, checked against local frame
  references. For 64 MiB, first-changed JPEG proxy p50/p95 was 555.5/1314.0 ms;
  179 panel frame intervals in the first second had p50/p95 18.71/145.42 ms.
  The 128 MiB run measured 337.2/559.7 ms and 602 intervals at 17.73/89.28 ms.
  Polling ran concurrently with the 0.6 s swipe; the one-second frame window
  includes 0.4 s afterward. These are server observations, not input-to-glass.
- Widget readiness differed, so these single sessions cannot attribute the
  difference to cache size. Idle PSS medians were 18,510 MiB and 20,099 MiB
  respectively. No cache default was changed. Local measurements, scene
  references and the exploratory script remain under ignored
  `build/performance/tcg-reasons/`; they are not firmware-free test fixtures.

## TCG flush attribution and first untraced gesture run

- `qemu-10.2-tcg-diagnostics.patch` adds opt-in trace events for full flushes
  caused by allocation exhaustion or entering parallel context, and separate
  batches of individual TB invalidations. The existing buffer-overflow event
  now also records allocation failures in the queued-flush branch. A request
  to flush is not necessarily an actual flush: concurrent requests can merge.
  Other full-flush callers, including plugins, retain the generic `tb_flush`
  event; the tested user-mode build disables plugins.
- `idroid_translation_batch` measures elapsed time inside `setjmp_gen_code`
  for up to 128 batches of 1,024 attempts per thread, only when enabled; the
  invalidation batch event has the same cap. It excludes lookup,
  allocation and search metadata encoding, includes scheduling delays, omits
  incomplete batches, and fork can inherit a partial thread-local batch.
  Thread/process sums are neither complete totals nor wall-clock latency.
  Instrumented runs can perturb timing and must not be used as performance A/B.
- Firmware-free tests distinguish 16 MiB capacity flushes from a pthread
  parallel-context flush; a 64 MiB synthetic control did not flush. Before the
  exact capacity-flush event was added, a traced 64 MiB GPU boot produced 165
  generic full flushes, 293 allocation-failure requests and one parallel marker;
  requests and full flushes cannot be paired one-for-one. It remained on the
  boot logo beyond two minutes. Logs and images remain ignored.
- An untraced 128 MiB GPU session reached Home at about 2m08s. After settling,
  one 20-swipe run verified all destinations by server-frame image comparison;
  a repeat also verified 20/20. In the repeat, first changed JPEG proxy p50/p95
  was 336.9/441.7 ms; 602 panel frame intervals within the first second of each
  swipe had p50/p95 17.22/91.45 ms. Each swipe lasted 0.6 s, so this window
  also includes 0.4 s after the gesture. Polling began concurrently with the
  POST, at roughly 100 ms intervals plus JPEG/HTTP time. These are server
  observations, not displayed input-to-glass. Idle PSS median was 20,768 MiB, PSI some p95 0.29%, swap zero;
  widget watchdogs occurred. Settings displayed General, but exact launch time
  was not captured. A swipe-and-hold returned Home, so app-switcher validation
  remains open. In the first 64 MiB session, idle PSS median was 17,126 MiB,
  PSI and swap zero. Two swipes reached the target; the third timed out after
  eight seconds. The Home widgets were still loading, and the scene later
  became blank while SpringBoard remained alive and widget watchdogs continued.
  These unequal states and single sessions do not justify changing the default.

## Web panel HTTP keep-alive latency (2026-12-28)

- Enable `TCP_NODELAY` for every web-panel HTTP connection, including status,
  metrics, network and control requests. Previously only the MJPEG stream had
  it; separate header/body writes could wait for a delayed ACK. Input ordering,
  validation and the panel wire format are unchanged.
- Six alternating A/B runs against a mock panel used one persistent loopback
  connection, with 30 status, metrics and touch requests per run. Per-run
  medians for status were 40.65–40.76 ms before and 0.085–0.092 ms after;
  metrics 40.98–41.01 ms before and 0.083–0.090 ms after. Touch medians were
  0.278–0.397 ms before and 0.095–0.102 ms after. These are HTTP round trips,
  not browser input-to-glass or guest response times; browser connection reuse
  and real workloads determine whether this affects a gesture.
- Staged the updated panel and checked 50 status requests in a running GPU
  session: median/p95 41.038/43.342 ms before staging, 0.071/0.238 ms after.
  The sessions differed and guest readiness was not established. The session
  was stopped afterward; no swipe, app transition or browser display was
  verified because CUA reported local browser access unavailable.
- Panel socket integration (15 tests) and control tests (7 tests) passed.
  The new test checks `TCP_NODELAY` on accepted sockets, persistent requests,
  reconnect and ordered touch phases without a timing assertion.
- Rejected two jump-cache hash candidates and an eight-accumulator scanout
  prototype: they did not improve the synthetic workload consistently. No
  candidate translator or scanout change was retained. The P0 end-to-end
  timeline, P1 flush classification and repeated live animation/app A/B remain
  open; this transport result alone does not establish smoother swipes.

## QEMU translation-cache investigation (qemu-custom, 2026-12-28)

- Added tracked `scripts/build-qemu-x86.sh` with explicit `-O3 -march=x86-64-v3 -mssse3` C/C++ flags and `--disable-plugins`; ignored `build/host-kernel-tools/build-qemu.sh` delegates to it. QEMU 10.2 rebuilt successfully and `vec_helper.c` compiled with all three flags. The final no-plugin binary (`a40b6fc34d4054079aa7f162a39c1f68fe2b55fe7baf34f1e70e997793202ef5`) is the current ignored build output. The earlier plugin-enabled build (`cc7badd3…`) is retained only as ignored `qemu-aarch64-v3` for diagnosis.
- QEMU 10.2 has a memfd RX/RW code-buffer path in `tcg/region.c`, but user-mode defaults to `splitwx_enabled=0`, so this path is not active by default. `fork()` inherits translated TBs by copy-on-write in the default anonymous mapping. Independently launched sibling processes cannot reuse them. TB metadata and generated host code contain process-local references, so publishing only a memfd is unsafe. Cross-process Shared Translation Cache is not enabled.
- Firmware-free 131,000-block probe with the current binary: 16 MiB passes 0.420/0.409/0.443 s, PSS 43,334 KiB; 64 MiB 0.447/0.005/0.004 s, PSS 62,333 KiB; 128 MiB 0.391/0.005/0.004 s, PSS 62,406 KiB. This is not an app-launch A/B.
- Under the restricted sandbox, `scripts/idroid-x86 smoke` failed with `exec validation helper: Broken pipe`, and process_vm_rw returned EPERM. Outside the sandbox, smoke passed (`IDROID_HOST_KERNEL_MACHO_OK`) and process_vm_rw passed. The translation suite still exits 1 on three known clone/private-file-table cases; Darwin dispatch, DC ZVA, mremap zero alias, panel scan, table lookup, indirect dispatch, and four JIT cache-line cases passed.
- Session default is now 64 MiB when both physical RAM and cgroup limit allow at least 24 GiB; otherwise it stays 16 MiB. Explicit CLI or `QEMU_TB_SIZE` still wins. Post-rebuild 131,000-block probe: 16 MiB 0.415/0.388/0.355 s, PSS 45,290 KiB; 64 MiB 0.401/0.005/0.005 s, PSS 63,074 KiB; 128 MiB 0.318/0.005/0.005 s, PSS 62,958 KiB. Session lifecycle tests 26/26 and regenerated platform tests 14/14 passed. Guest open-app A/B and 30-minute endurance remain unverified.
- QEMU `trace:translate_block,trace:tb_flush` on the same three-pass synthetic workload confirms 16 MiB generated 393,772 TBs and flushed seven times, while 64 MiB generated 131,259 TBs and did not flush. Trace logs were temporary and deleted after counting. This isolates the synthetic slowdown to TCG cache churn; it does not measure ikernel IPC, GPU, or panel latency.
- Two real GPU guest boot attempts with `--translation-cache-mib 64` exited before Home: launchd (pid 1) requested `reboot(0xc00)` and exited `0x5200` both times; panel reported zero frames. The session and helpers were stopped. No open-app or frame-latency measurement was possible; guest data was not reset.
- Controlled follow-up on the same guest state: a third `x86-64-v3` build attempt again exited before frames; a fresh `-O3 -march=native -mssse3` build also exited in the same way. The prior staged binary `055e4322…` stayed alive and reached its first 1488×2266 frame. A rebuild with modules disabled produced the same SHA256 as the v3 build, so that setting did not explain the difference. The cause lies in a build/source/configuration difference still to isolate; the CPU architecture flag alone does not explain it.
- Rebuilding with `--disable-plugins` removed the new `libgmodule` dependency and avoided the immediate launchd restart. After a slow boot the final binary reached visible Home at 1488×2266. Files cold-launched, displayed Browse/On My iPad, and accepted a tap on Recents. Settings cold launch showed a black window and returned to Home; the log records Preferences killed by runningboardd with watchdog `0x8badf00d`. The panel reached 258 frames in this run, but no input-to-glass A/B or 30-minute endurance was measured. The session was stopped after testing. The plugin setting is an observed build compatibility requirement; the underlying reason for the plugin-enabled restart remains unproven.
- Final no-plugin binary: smoke passed outside the sandbox. Translation suite still exits 1 for the same three clone/private-file-table cases; process_vm_rw and all other checks listed above passed. `CONFIG_PLUGIN` is undefined and the `vec_helper.c` compile command contains `-O3 -march=x86-64-v3 -mssse3`.

## Fix 50% DNS failure from `dns_epoch` odd-nanosecond bitmask collision

- **Root cause**: In `resolve4_linux_dns()` (`kernel/bsd_net.cpp`), `dns_epoch`
  XORed `st_mtim.tv_nsec` with `1ull` / `2ull` and then checked
  `if (dns_epoch & 1ull)` / `else if (dns_epoch & 2ull)` to choose between
  `network-dns` and `/etc/resolv.conf`. Whenever `network-dns` had an odd
  `tv_nsec` (50% of runs), bit 0 was cleared and both branches were skipped,
  leaving `nservers == 0` and failing all guest DNS lookups (`exit 10` in
  `test-linux-network-guest.py`).
- **Fix (`kernel/bsd_net.cpp`)**: Replaced the bitmask check with an explicit
  `enum class DnsSource { kNone, kNetworkDns, kResolvConf }`, keeping `dns_epoch`
  strictly for cache invalidation.
- **Verification**:
  - `./scripts/build-linux-x86.sh`: PASS (14/14 C++20 platform tests, `fwprep`,
    static ARM64 `ikernel`, `p0probe`, **128/128** Python tests).
  - `python3 scripts/test-linux-network-guest.py`: **5/5** consecutive runs
    PASSED (`IDROID_GUEST_RESOLVE4_OK` + `IDROID_GUEST_TCP443_OK`).
  - Staged via `./scripts/idroid-x86 install-runtime` and restarted live
    session (`ikernel` PID `721936`, `gpu-host` `721929`, `host-audio`
    `721935`, running on port `8080`).

## Loaded-latency investigation & stack `iovec` fast path in `socket_message()` (`ede63343`)

- **Speedtest observation & host baseline**:
  - Guest Safari Speedtest reported **91.54 Mbps** down / **92.06 Mbps** up,
    **60 ms** idle ping, and **504 ms / 550 ms** loaded latency.
  - Direct Linux host `ping 1.1.1.1` baseline: `21.5 ms` avg / `0%` loss
    idle, rising to `36.9 ms` avg / **`13.3%` packet loss** (13/15 received)
    under 4 parallel Cloudflare downloads—confirming physical ISP/router
    congestion/loss under ~92 Mbps saturation, on top of QEMU/WebKit TLS
    multi-stream CPU load for the remaining loaded-latency gap.
- **Optimization (`kernel/bsd_net.cpp`)**: Replaced per-call heap allocation
  `std::vector<iovec>` in `socket_message()` (`sendmsg`/`recvmsg`) with a
  16-entry stack `iovec` buffer (`kStackIovs = 16`), keeping heap fallback only
  when `msg_iovlen > 16`.
- **Verification**: `./scripts/build-linux-x86.sh` PASS (14/14 C++20 platform
  tests, `fwprep`, static ARM64 `ikernel`, `p0probe`, **128/128** Python tests);
  staged via `./scripts/idroid-x86 install-runtime` and restarted live session
  (`ikernel` PID `713770`, `gpu-host` `713765`, `host-audio` `713769`, port `8080`).

## Linux DNS fast-path cache & `WebKit.Networking`/`idroid-dns` P-core placement (`86d881be`)

- **Bottleneck diagnosis**:
  - Guest TCP/UDP sockets already connect directly to the Linux kernel
    (not funneled through a single TCP proxy port), whereas **DNS** goes
    through `idroid-dns` (`127.0.0.1:53` / `com.apple.dnssd.service`) →
    `net.idroid.resolve4` → `resolve4_linux_dns()` → `127.0.0.53:53`.
  - Every lookup on Linux previously allocated and failed a `connect()` to
    Android's absent `/dev/socket/dnsproxyd` before falling back to
    `resolve4_linux_dns()`, which had no cache and re-opened `network-dns` +
    a UDP socket to `127.0.0.53:53` on every repeated hostname.
  - In addition, `com.apple.WebKit.Networking` (all Safari/WKWebView TLS,
    HTTP/2, and QUIC processing) and `idroid-dns` were running on `0-19`
    instead of P-cores `0-11`.
- **Implementation (`90e08ed7`)**:
  - Added `kernel/dns_cache.h` (`idroid::dns_cache::Cache`, 64-entry LRU,
    15 s TTL, positive answers only) and wired it into `kernel/bsd_net.cpp`.
    Entries are keyed by lowercase hostname + an epoch derived from
    `network-dns` (or `/etc/resolv.conf`) `mtime`/`size`, while keeping
    `dns_publisher_alive()` checked so handovers and offline transitions
    invalidate stale entries immediately.
  - Guarded `/dev/socket/dnsproxyd` with `access(..., F_OK) == 0` in
    `resolve4()` to skip the failed Unix socket `connect()` on Linux.
  - Added `com.apple.WebKit.Networking,idroid-dns` to `IDROID_P_CORES` in
    `scripts/idroid-x86` and updated
    `tests/host/linux_x86/integration/test_session_lifecycle.py`.
- **Verification & live test**:
  - `tests/host/dnscachetest.cpp` (`g++ -std=c++20 -O2 -Wall -Wextra -Werror`):
    5/5 PASS.
  - `./scripts/build-linux-x86.sh`: PASS (14/14 C++20 platform tests, `fwprep`,
    static ARM64 `ikernel`, `p0probe`, and **128/128** Python tests).
  - `python3 scripts/test-linux-network-guest.py`: PASS (`IDROID_GUEST_RESOLVE4_OK`
    and `IDROID_GUEST_TCP443_OK`).
  - Live session (`ikernel` PID `699548`, `gpu-host` `699540`, `host-audio`
    `699547`, running on port `8080`): confirmed `idroid-dns` (`699774`),
    `MobileSafari` (`704849`), and all four `com.apple.WebKit.*` processes
    (`704984`, `705172`, `705175`, `705473`) on **`0-11`**; Safari loaded
    `youtube.com` with active video playback + speaker indicator within 15 s
    (`frames 1788 -> 2320`).

## Linux host audio output via PipeWire/ALSA (`87f9214e`)

- **Root cause of missing Linux audio**: The prepared iPadOS rootfs lacked
  `Library/Audio/Plug-Ins/HAL/iDroidAudio.driver/` (only `VirtualAudio.plugin`
  existed), and `LinuxSession` / `scripts/idroid-x86` did not pass
  `--audio-socket` or consume `ikernel`'s `IDAU` audio stream.
- **Implementation (`87f9214e`)**:
  - Added `tools/linux_x86/host_audio.py`, which connects to `ikernel`'s
    `--audio-socket` (with automatic reconnect), validates the 16-byte `IDAU`
    format header (`magic=0x55414449`, rate, channels, bits), and streams raw
    PCM frames into `pw-play` (PipeWire, preferred) or `aplay` (ALSA fallback).
    Note: `pw-play` on PipeWire 1.0.5 rejects `--raw`, so it is invoked with
    `--rate`, `--channels`, `--format`, and `-`.
  - Updated `tools/linux_x86/linux_session.py` (`--no-host-audio` opt-out,
    `status` reporting, `stop` cleanup) and `scripts/idroid-x86` (`--audio-socket`).
  - Added `tests/host/linux_x86/unit/test_host_audio.py` and integration checks
    in `tests/host/linux_x86/integration/test_session_lifecycle.py` (32/32
    audio + session + blur tests PASS).
- **Live deployment & verification (`686708` / `686704` / `686706`)**:
  - Staged the authorized iDroid-owned `iDroidAudio.driver` from
    `build/downloads/iDroid-beta.apk` (SHA256
    `e7b3dd37f39c2045d9bd909fe11a2337c289ad2a8de03d158c15ecfa643051c1`) into
    `/home/bit01/idroid-ipad/root/Library/Audio/Plug-Ins/HAL/iDroidAudio.driver/`.
  - Confirmed `ikernel: audio link on /tmp/idroid-x86-session/audio.sock`,
    `ikernel: speaker: 48000 Hz, 2 channels, 16 bits`, empty `host-audio.log`,
    and live `pw-play --rate 48000 --channels 2 --format s16 -` (PID `687632`)
    streaming to PipeWire.

## Safari/YouTube reload control & WebKit P-core placement (`ac9b0429`)

- **Prior session state (`650036` / `650032`)**: When resuming from the
  Google-CAPTCHA checkpoint, `MobileSafari` (`pid 211`, host `655225`) had
  been terminated by `runningboardd` with `0x8badf00d` and the viewer was
  stuck at frame `6248` showing a black `◀ Safari` screen.
- **Non-CAPTCHA JS-heavy browser stability control (`663681` / `663679`)**:
  - Restarted cleanly and launched Safari, which loaded `youtube.com`
    completely (video player, thumbnails, Vietnamese UI) and survived **3
    consecutive reloads** (`frames 1332 -> 1481 -> 1582 -> 1708`, `dropped=0`)
    with **zero** `WebContent` faults, asserts, or `WebKit` terminations in
    `ikernel.log`.
  - Inspection showed `MobileSafari` (`667895`) ran on P-cores `0-11`, while
    `com.apple.WebKit.WebContent` and `com.apple.WebKit.GPU` (`.appex`
    extensions excluded by `--p-cores-apps`) remained on `0-19` where QEMU
    JIT/JS/render threads can drift onto >2× slower E-cores.
- **Fix (`ac9b0429`)**: Added `com.apple.WebKit.WebContent,com.apple.WebKit.GPU`
  to `IDROID_P_CORES` in `scripts/idroid-x86` and updated
  `tests/host/linux_x86/integration/test_session_lifecycle.py` (27/27 session &
  blur integration tests PASS).
- **Live verification (`673614` / `673609`, running on port `8080`)**:
  - Confirmed `MobileSafari` (`678171`), `com.apple.WebKit.WebContent`
    (`678324`), and `com.apple.WebKit.GPU` (`678535`) all pinned to **`0-11`**,
    while `com.apple.WebKit.Networking` (`678533`) stays on `0-19`.
  - Safari loaded `youtube.com` cleanly (`frames=671`) with **zero**
    `WebContent` faults/terminations in `ikernel.log`.
- **Remaining**: Google search/reload acceptance still requires the user to
  complete the Google CAPTCHA in the guest browser; `ChronodWidgetExtensionWatchdog`
  on `WorldClockWidget`/`StocksWidget`, the separate RW-only alias-flush
  limitation, physical Wi-Fi handover, and sustained smoothness remain open.

## Current work summary — cache-line fix deployed, Google CAPTCHA blocks final acceptance

- **Delivered:** right sidebar, automatic Linux network/DNS inheritance, and the
  original isolated guest DNS/TCP443 probe. Existing network/browser limitations
  remain documented in their historical entries below.
- **Fix implemented:** `acc706bb` aligns QEMU user-mode max I/D cache lines to
  64 bytes, matching ikernel's Cache64 commpage. The permanent original regression
  demonstrates stale translated code before the change and correct execution
  afterward for both file-backed and mremap RW/RX aliases. This proves the
  substrate mismatch/fix; full Safari acceptance is a separate gate.
- **Verified:** all four new JIT regression variants passed; the original Mach-O
  smoke and guest DNS/TCP443 probe passed; all 123 Linux Python tests passed.
  Full translation regression retains its three previously known clone/file-table
  failures; the other checks, including the new regression, pass. No blanket
  all-tests-pass claim.
- **Live runtime:** kernel 650036 / GPU-host 650032; actual process binary hash
  matches `055e43220ac49fe2f03652546d8384050faa4c24f94a19f850ea99658b357671`.
  NVIDIA, 256 MiB cache, cpp encoder, 1488×2266 and Linux networking retained.
- **Guest observation:** Safari restored a search challenge; opening the normal
  Google favorite also left a Google CAPTCHA visible. The fixed boot has zero
  logged WebContent fault/breakpoint records, zero WebContent lifecycle failure
  records and zero WebKit termination records during the observed window (over
  three minutes after opening Safari). This does not establish normal Google
  content/reload stability, because the challenge blocks that acceptance.
  Temporary keyboard input needed calibration; incomplete addresses were not
  submitted. No CAPTCHA was completed or bypassed. No user IP/search details are
  committed; screenshots/logs remain ignored under build/webkit-review/.
- **Remaining:** the user completes the challenge in the normal guest browser;
  then repeat Google loads/reloads, inspect new faults and verify a simple-page
  control. The separate RW-only alias-flush limitation, widget watchdogs,
  physical Wi-Fi handover and sustained smoothness are still open.
- **Commits:** investigation `e3093de9`, requested summary `8e5f0a44`, fix
  `acc706bb`, all Signed-off-by. Automated guest input has stopped. The newest
  entries supersede earlier pre-fix checkpoints below.

## Latest implementation — JIT cache geometry fixed; Google retest in progress

Added the permanent original translated_jit_cacheline_test.c regression. Before
production changes, fixed-64 maintenance failed on both shared-file and mremap
RW/RX aliases: round=2, offset=32, expected=66, stale=34, I=D=32. Both runtime-
stride controls passed. The new qemu-10.2-cacheline-64.patch changes user-mode
max CTR_EL0 to 0x80048004 (I=D=64), matching the existing Cache64 commpage.
No JavaScript optimization tier or assertion was disabled.

Rebuilt QEMU and all four regression variants passed (32 rounds, 16 function
offsets each). Full translation suite passes dispatch, process_vm, DC ZVA,
mremap alias, panel scan, table lookup, indirect invalidation and the new JIT
checks; it still reports the same three known clone/private-file-table failures.
Isolated guest DNS/TCP443 passed. C compilation used -Wall -Wextra -Werror;
patch application, shell syntax and diff checks passed. C/patch files are outside
the CodingPlan auditor's supported extensions, not claimed as zero-file success.

Selected QEMU SHA256:
`055e43220ac49fe2f03652546d8384050faa4c24f94a19f850ea99658b357671`.
Prior binary retained ignored in build/webkit-review/qemu-before-cacheline,
SHA256 `6f0b7f71e6da44a7db7ed34138678f69096f7d6f1e05620932f7920a0cbb1d80`.
Staged runtime and started kernel **650036** / GPU-host **650032**, retaining
NVIDIA, 256 MiB translation cache, cpp encoder, network provider and 1488×2266.
Google validation is currently in progress; this milestone establishes the
substrate fix, not complete Safari stability. See the [RCA/test plan](webkit-jit-cacheline.md).

## Current checkpoint — Safari/WebKit crash investigation

**Objective:** fix WebContent crashes while loading Google, retain 1488×2266,
then rerun the guest. Use CodingPlan's reproduce → regression → fix → verify
sequence; update the handoff and create Signed-off-by commits
at each completed milestone. Push only the separate fork/linux branch.

**Already delivered:** responsive right sidebar (`f54e04e7`), automatic Linux
Ethernet/Wi-Fi route and DNS inheritance (`eb991608`), and reproducible isolated
guest DNS/TCP443 validation (`f5f2997c`). All three were pushed. Safari rendered
example.com through Ethernet. Wi-Fi physical handover, separate libc DNS and
sustained browser stability remain unverified. Last feature validation: 123
Linux Python tests, 21 viewer tests and four browser scripts passed.

**Current runtime:** last recorded kernel 630501 / GPU-host 630497 / viewer
630502 / network provider 630496. NVIDIA, 256 MiB translation cache, cpp encoder,
1488×2266; Linux connections are managed in Linux. No restart, runtime patch or
new automated guest input has occurred during this crash investigation yet.
The user has authorized a quiet guest-test/restart window.

**What is known about the crash:** WebContent hit JSC::JITCode::dfg() at
0x19bf59fd4, then another process faulted at 0x19c16e28c with generated JIT frames.
An original isolated dual-mapping test returns stale code at RX+32 after the
second update when instruction-cache maintenance steps by 64 bytes. The RX
runtime-stride control passes. ikernel's commpage reports Cache64/64-byte lines,
but the selected QEMU max CPU reports CTR_EL0=0x80038003 (32-byte I/D lines).
This is a demonstrated substrate mismatch and a plausible crash cause, **not
yet a verified Safari fix**. A distinct RW-only alias-flush limitation is not
included in the proposed fix.

**Next implementation:** add the permanent original regression with shared-file
and mremap aliases; demonstrate RED; add a narrow user-mode-max 64-byte I/D
cache-line patch; rebuild and verify GREEN plus existing substrate/network
controls. Then deploy with the same resolution/cache profile and reload Google
repeatedly, counting new WebContent faults and keeping a simple-page control.
Do not disable JavaScript optimization or remove assertions as the fix.

**Repository state at this checkpoint:** investigation plan and both handoffs
committed in `e3093de9`; no tracked production fix or permanent regression has
been added yet. Exploratory tests and firmware metadata remain ignored under
build/webkit-review/ or /tmp. Preserve pre-existing unrelated changes in the
QEMU build checkout. Detailed boundaries and test gates:
[WebKit cache-line plan](webkit-jit-cacheline.md).

## WebKit investigation: reproduced cache-line mismatch, guest fix pending

Localized the first WebContent assertion to JSC::JITCode::dfg(); the later
exception fault also has JIT frames. An original firmware-free dual-mapping
probe reproduces stale RX+32 code on the selected QEMU: commpage advertises
64-byte cache lines, but CTR_EL0 describes 32-byte I/D lines. Fixed 64-byte
maintenance misses half a translated line pair; runtime-stride RX maintenance
passes. This is a concrete L0 mismatch, not yet a verified Safari fix. A separate
RW-only alias flush limitation is excluded from this fix.

The [implementation/test plan](webkit-jit-cacheline.md) records the narrow CPU
geometry patch, RED/GREEN controls and live comparison gates. No production
source or running session was changed for this milestone. The user authorized
a quiet window for guest reproduction and restart. Keep firmware metadata and
experimental binaries ignored in build/webkit-review/.

## Network deployed: real guest DNS/TCP443 and Safari page delivery verified

Deployed the provider and iDroid-owned signed DNS helper from the authorized
local APK: 59,232 bytes, SHA256
`04eb8a60fba68eb0ba5088e6475b07a81383cd5e16819e826efac730f00e8c62`.
Registered it through fwprep and observed idroid-dns PID **630705**. This is an
older prebuilt helper; no SDK/source-equivalent rebuild is claimed. Root metadata
backups, binaries, private logs and screenshots are ignored under build/ or in
the prepared root.

Current owned processes: network provider **630496**, ikernel **630501**,
GPU-host **630497**, viewer **630502**. Kept NVIDIA, 256 MiB translation cache,
blur policy, cpp encoder and **1488×2266**. Live local API/browser sidebar reports
**routed / ethernet / enp4s0 / resolver_configured=true**. Linux Ethernet and
Wi-Fi settings/routes were not changed. One provider sample at 565 s lifetime
reported 0.0% CPU and 16,136 KiB RSS; this is not an FPS or general overhead
benchmark. Final panel sample: 3020 frames, connected, panel on.

Validation is separated by layer:

- Native host DNS and TCP443 succeeded.
- New opt-in `python3 scripts/test-linux-network-guest.py` builds an original
  firmware-free Mach-O with GNU arm64 binutils, uses a private synthetic root/
  scratch and lease, and passed `IDROID_GUEST_RESOLVE4_OK` plus
  `IDROID_GUEST_TCP443_OK`. It contacts example.com. It tests the resolver bridge
  and TCP443, **not TLS, libc getaddrinfo or the firmware DNS daemon**. An early
  exploratory probe truncated the sysctl name and produced a false TCP failure;
  it is excluded. The committed version derives name lengths from assembly labels
  and validates a nonzero IPv4 result.
- The real firmware Safari loaded and rendered the example.com documentation
  page after the address was visually checked and submitted. The URL scheme was
  not independently captured; do not label the raw TCP probe a TLS test. Initial
  restored Google content also rendered, followed by WebContent brk/segfaults
  (PC 0x19bf59fd4 and 0x19c16e28c). Browser stability is still open despite the
  successful simple page. No security/certificate warning was bypassed.
- Maps' former offline/empty-tile scene was not freshly accepted after this boot.
  Separate libc DNS, sustained browser stability, IPv6-only Internet and physical
  Ethernet→Wi-Fi handover remain unverified. Wi-Fi/VPN/direct/offline snapshots
  and handover publication policy are covered by automated fixtures. The host's
  Wi-Fi is still disconnected, as the user chose to manage it in Linux.

The feature commit passed 123 Linux Python tests, 21 viewer Python tests and all
four browser scripts. The final isolated guest probe passed; its Python compile
and CodingPlan audit passed (one script), in addition to the package audit (21
files). Assembly was actually assembled/executed; it is not counted as an
unsupported zero-file audit success. No new smoothness claim is made. Automated
input has ended; guest remains in Safari on example.com and the user may resume.
See [network operations and limits](linux-network-inheritance.md).

## Feature: automatic Linux Ethernet/Wi-Fi route and DNS inheritance

Implemented a dedicated owned host-network provider, independent of the viewer.
It observes Linux's effective IPv4 source/route, identifies physical Ethernet or
Wi-Fi truthfully, preserves VPN/unknown classification, and publishes the
existing network-v4/network-dns contracts atomically. A POSIX lock (verified
with kernel-style F_GETLK in a separate process) prevents stale or competing
DNS publishers. Handover clears old resolver policy before publishing a new
route; no public DNS fallback is introduced. The actual host resolves through
127.0.0.53, which is retained. A route is not an Internet reachability claim.

LinuxSession now owns/stops the provider even with web-port=0; rollback and
crash/lease release have tests. `--no-host-network` is an explicit debugging
opt-out. The viewer gets loopback-only read-only network status in the sidebar.
Package exports are lazy, so the staged provider CLI works without Pillow.

Validation: all **123 Linux x86 Python tests passed**, **21 viewer Python tests
passed**, and four browser scripts (pointer ownership/recovery/location/network)
passed. Compileall and CodingPlan audit (21 files, zero errors/warnings) passed.
Real observations corrected Ethernet classification: ip -j -4 address omits
link_type, so the adapter uses physical sysfs device/type evidence. Added failing
regressions before that correction and before removing the headless Pillow
import dependency; domain tests also caught boolean addresses accepted as ints.
The user approved a quiet restart to stage the missing iDroid DNS helper and
verify guest Maps/Safari. Live Internet acceptance remains pending this commit.
See the [design and test matrix](linux-network-inheritance.md).

## Feature: viewer controls moved to the right sidebar

Moved all function buttons, connection metadata and Location controls beside
the guest. The viewport now contains the guest and an independently scrollable
sidebar. Kept existing handlers and the guest's 1488×2266 render resolution.
Deployed by replacing only the owned viewer (PID 624285); kernel 612294 and its
running Maps scene were not restarted or given input.

Real browser verification: at 1280×720 the screen fits 688 px of height, the
sidebar is 320 px wide, and the document has no vertical overflow. Expanded
manual Location controls remain visible. At 420×720 the sidebar stays within
x=236..412 and y=8..712, scrolls independently, and page width stays 420 px.
Restored the browser viewport after testing. All three existing input/recovery/
location browser scripts passed. The observed Maps offline message remains an
open network integration issue; see the [network plan](linux-network-inheritance.md).
The user confirmed automatic use of Linux's active Ethernet/Wi-Fi connection;
network association and management remain in Linux.

## Location deployed: guest healthy; Linux authorized, awaiting a fix

Restarted with user approval and retained NVIDIA GPU, 256 MiB translation cache,
blur policy and **1488×2266**. Current owned kernel/GPU-host PIDs: **612294 /
612292**. The local viewer runs the new location controls at port 8080 with
`--host-location`. Guest Home was visually verified; the final status sample
reported 856 frames and cpp encoding. This is readiness evidence, not a new
animation or launch-speed benchmark. Automated guest input has stopped; the
user may resume interaction.

Installed the iDroid-owned signed `assets/daemons/idroid-location` helper from
the already available authorized APK (75,632 bytes, SHA256
`524cf2527ba511b60e5354d2e40eec15cb44cbb0ffa087b69ae30e1189e7ae9b`).
Registered its job with `fwprep job -root ...`, and verified guest process
**612494** plus locationd **613587**. The helper is an older prebuilt artifact;
its sysctl/entitlement interfaces match the present source, but end-to-end
CoreLocation delivery still requires a valid fix and app verification. No SDK
build or complete binary/source equivalence is claimed. All binaries, root
metadata backups and screenshots remain outside tracked source.

Installed a dedicated `idroid-linux.desktop` identity. Initial real GeoClue
failure was **Geolocation disabled for UID 1000**. After the user explicitly
approved enabling Linux Location Services, set
`org.gnome.system.location enabled=true`. The real adapter now opens successfully
and the endpoint reports **source=linux, state=no_fix, link_connected=true,
delivered=0**. The remaining blocker is a valid Linux measurement, not package
installation or the earlier account permission. No coordinates were invented,
no geolocation allowlist was changed, and no external fallback was added.

Manual coordinates, validation and stop passed HTTP integration tests and a
real same-user Unix stream test with original synthetic coordinates isolated
from the guest. The live guest was not given a made-up position. Together with
the preceding 95-test run, the added transport test brings Linux coverage to
**96 passing tests** (95-suite run plus one new integration test). Viewer Python
regression: 21 passed; browser input/recovery/location scripts passed. Broader
HID, wireless, camera and microphone work remains in the
[phased plan](linux-host-peripherals.md); it is not marked implemented here.

## Location implementation: Linux default with external manual controls

Implemented the planned domain/ports/service and persistent GeoClue adapter,
plus existing IDBT/IDLC Unix transport. Viewer controls select Linux (default)
or manual WGS84 coordinates, connect, and stop. Sharing starts off; no location
subscription is opened until Linux is selected and connected. Coordinates are
not returned by the status API or persisted. Source generations discard late
results after stop/override. Cached Linux measurements retain their timestamp.

The feature is opt-in via `session start --host-location` (nonzero web port),
which wires both `--battery-socket` and the local viewer `--location-socket`.
Remote/default Docker viewers cannot manage host location. Initial IDBT retains
the existing synthetic desktop AC policy; it is not host battery telemetry.

Verification: all **95 Linux x86 Python tests passed**, existing viewer Python
regression **21 passed**, all three browser scripts passed; compileall, shell
syntax, diff check and CodingPlan audit (14 files, zero errors/warnings) passed.
Two new implementation issues had failing regressions before fixes: huge integer
validation and jitter creating new timestamps for cached GeoClue measurements.
The user installed geoclue-2.0/geoclue-2-demo; both packages are installed, but
AvailableAccuracyLevel remains zero. No position has been invented or fetched
from an external fallback. The root currently lacks idroid-location. The user
has authorized a quiet deployment/restart window; guest acceptance follows this
commit and is not yet claimed. See the [plan](linux-host-peripherals.md).

## Host peripherals: accepted location source and implementation blueprint

The user clarified that location should default to the Linux system service,
with a separate manual coordinate option outside the guest. This supersedes
manual-only location. Host-connected keyboard/mouse/camera/microphone remain
separate from Bluetooth. The [implementation blueprint](linux-host-peripherals.md)
records contracts, file/class mapping, dependency direction, test gates and ARM
translation research before production changes. Host discovery found no camera
and no GeoClue fix; no guest peripheral support is claimed by discovery alone.
The running guest has not been restarted or given automated input for this work.

## Current deployed result: jump-cache experiment (`e5de5bd5`)

- Deployed the selected QEMU and verified `/proc/590925/exe` against SHA256
  `6f0b7f71e6da44a7db7ed34138678f69096f7d6f1e05620932f7920a0cbb1d80`.
  Kernel 590925 / GPU-host 590923; NVIDIA, P-core policy, 256 MiB translation
  code cache/surface RAM, cache version 2719, blur policy, 1488×2266, cpp
  encoder. The only selected translator change is the user-mode jump lookup
  table; the experimental multi-register TBL fast path is deferred.
- Built/staged runtime, Mach-O smoke, and live Home/Settings/Files checks passed.
  Final inspected image is Home. The guest remains available on port 8080;
  automated input has stopped and the user can resume interaction.

### Scripted Settings comparison: one fresh process per binary

The endpoint requires the General template, then a real tap on About followed
by a stable About template. This reduces the risk of accepting a launch
snapshot as app responsiveness. JPEG matching uses the right pane, excludes
the status bar, and requires stability for 0.2 s. It remains a server-side
visual/interaction proxy, not browser input-to-glass.

| Measurement | Original QEMU | Selected jump-cache QEMU |
| --- | ---: | ---: |
| General visual match | 14.309 s | 14.746 s |
| Launch plus interactive About match | 20.721 s | 20.373 s |
| Sampled main-thread CPU through About | 19.086 s | 17.485 s |
| Main-thread runqueue waiting | 0.0168 s | 0.0254 s |

- CPU use decreased in this pair, but visible opening did **not** improve
  materially. Cold Settings remains slow. Different boot age/daemon activity
  and a single trial prevent a general speedup claim. The user changed guest
  network state between earlier exploratory cohorts; those cohorts are not
  interchangeable with this final scripted pair. No guest settings were changed
  by the measurement script.
- An initial calibration encountered an unexpected App Store/offline scene and
  stopped; another caught an unfinished Settings launch. Neither is timing
  evidence. After the user paused again, General/About references were visually
  verified before the scripted comparison. Earlier wrong-scene images remain
  separate from its results.
- Files process 596876 rendered Browse/On My iPad is Empty. Complete content
  first appears in the 12 s sample versus 14 s in the earlier old-QEMU trial
  (two-second image sampling, not exact readiness times). Sampled main-thread
  CPU over the observation: 9.199 s versus 11.348 s. These are separate single
  runs with different boot conditions, not a matched multi-run benchmark.
- No Preferences/Files termination or guest/host fault was found in the selected
  boot's observed log window. The earlier progressd fault remains unresolved;
  its absence here does not prove the deferred TBL change caused it. Stocks/
  WorldClock ChronodWidgetExtensionWatchdog terminations and background jetsam
  still occur. No claim that all watchdogs or graphics failures are fixed.
- Panel snapshot before the final Home gesture: 1653 frames, dropped_frames=0,
  cpp. No animation-FPS or end-to-end smoothness conclusion follows from this.

### Memory and remaining work

- Five complete late-control samples: median PSS **13,535.51 MiB**, 84 processes/
  1579 threads in the final sample. Five complete selected-boot samples:
  **19,090.33 MiB**, 133 processes/2199 threads. These process sets and boot
  ages differ substantially; the PSS difference cannot be attributed to the
  jump cache. The matched RAM-budget acceptance remains **unverified**.
- Preferences alone had 31 threads in both snapshots: PSS 481.72 → 531.22 MiB.
  The jump table adds 192 KiB per emulated thread, but that arithmetic does not
  account for the whole observed PSS difference. Keep the compile override
  `-DTB_JMP_CACHE_BITS=12` available for the smaller profile.
- Next priorities: profile the selected binary to verify remaining lookup/
  code-generation costs; repeat launches at matched boot age/process mix and
  run a soak before changing broader dispatch algorithms. Settings still takes
  about 20 s to reach the measured interactive endpoint; do not mark the
  smoothness target complete or increase watchdog timeouts to pass it.
- Final evidence, scripts, screenshots, memory samples, and private perf data
  remain ignored in `build/performance/jump-cache/` and
  `build/performance/app-launch-review/`. New source/test patches and both
  language versions are committed with Signed-off-by on `linux` only.

## Selected translator candidate: larger jump lookup, original TBL behavior

- Deferred the multi-register SSSE3 implementation: it improved synthetic
  throughput but did not establish faster app opening, and the new-runtime
  progressd fault remains unexplained after one fault-free old-QEMU control.
  Restored the original one-table patch; retained expanded correctness tests
  and benchmark for future investigation. Do not describe the 33–48% operator
  result as a currently deployed app improvement.
- Added `qemu-10.2-user-jump-cache.patch`: user-mode jump lookup 4096 → 16384
  entries, with the original tags/hash/invalidation, system-mode default 4096,
  and compile override `-DTB_JMP_CACHE_BITS=12` for the smaller memory profile.
  Apply it to QEMU 10.2.0 alongside the existing patches before building.
- Added original `translated_indirect_dispatch_test.c` and registered it in
  the translation runner, including cleanup. Indirect checksums, write-after-
  execution invalidation, MAP_FIXED replacement, and fork-private code checks
  pass on both baseline and candidate. `--benchmark` emits cold/warm timings;
  no timing assertion in regression tests.
- Final isolated comparison against original QEMU, 12 alternating runs per
  binary, same ARM64 fixture and host CPU 0: warm medians at 64/1024/4096/
  16384 targets changed **-1.0%/+1.1%/+4.0%/-22.7%**. The large set improved
  from 115.924 to 89.660 ms; small-set tradeoffs are retained in the report.
  Cold medians at 16384 targets: 50.303 → 50.760 ms, no cold-codegen win.
  Every checksum matches. This motivates a live test, not an app-speed claim.
- Full translation regression retains the three known clone/private-files
  failures; process_vm/DC ZVA/mremap/scanout/TBL/new dispatch checks pass.
  Shell syntax/whitespace and both patch reverse-apply checks pass. The final
  override guard produced a byte-identical binary:
  `6f0b7f71e6da44a7db7ed34138678f69096f7d6f1e05620932f7920a0cbb1d80`.
- Old control memory: five complete samples, median PSS 13,535.51 MiB;
  last sample 84 processes/1579 threads. Incremental live-thread allocation
  would be about 296 MiB at that count. Process mix/boot age must accompany
  any later PSS comparison; a matched RAM-budget pass is not yet established.
- Candidate is built, not yet deployed at this milestone. Evidence:
  `build/performance/jump-cache/`; earlier combined-TBL experiment retained
  separately in `with-multi-table/`.

## CPU profile: translation-block lookup is a measured launch bottleneck

- The user ran the read-only sudo profiler because this agent cannot elevate
  through host perf restrictions/no_new_privs. Captured Settings main thread
  580421 on the old-QEMU control (kernel 575005), 20 s, cycles:u at 99 Hz,
  zero lost samples. Profile/decoded report are ignored in
  `build/performance/app-launch-review/`; no security setting was changed.
- Flat samples: QEMU native 70.33%, generated JIT code 23.95%, GLib 3.10%,
  libc 2.50%. `helper_lookup_tb_ptr` 14.57%, `qht_lookup_custom` 9.72%,
  `tb_lookup_cmp` 2.93%: **27.22%** in block dispatch/lookup. Code generation
  also costs time (liveness_pass_1 6.56%, tcg_reg_alloc_op 3.22%,
  tcg_gen_code 2.40%). This is main-thread sampling, not total-system accounting.
- The control launch showed no progressd fault in its observation window;
  that alone neither proves nor excludes a TBL-related regression. Retain the
  earlier fault as unresolved. Do not use this profiled run as a latency A/B.
- Next bounded L0 experiment: QEMU's direct per-CPU jump cache has only
  4096 entries. Test 16384 entries for user-mode translation, preserving tags,
  atomic publication, hash/invalidation functions, and system-emulation defaults.
  Translation code cache remains 256 MiB; resolution/watchdogs unchanged.
  Extra allocation is 192 KiB per emulated thread, about 388 MiB for the
  observed 2070 guest threads; verify actual memory before keeping it.
- Files/contracts: new QEMU patch under `tools/linux_x86/patches/`, original
  synthetic `translated_indirect_dispatch_test.c` under `tests/host/linux_x86/`,
  registration in `scripts/test-linux-x86-translation.sh`. No guest/Linux link
  or syscall contract changes. Test matrix: indirect-call checksums, warm/cold
  timings across target-set sizes, self-modifying code, MAP_FIXED replacement,
  fork isolation, and the existing translation regression. Benchmark first;
  retain only with measured benefit and bounded memory cost, then retest apps.

## First live verification of QEMU TBL/TBX change (`ae2740b1`)

- Installed the new QEMU atomically through `idroid-x86 install-runtime`, passed
  Mach-O smoke, and restarted guest kernel 567538 / GPU-host 567536 using
  runtime binaries. `/proc/567538/exe` matches SHA256 `8d30d607...a8ba2`.
  NVIDIA, P-core placement, cache/surface RAM 256 MiB, blur flags, and
  1488×2266 remain unchanged. Home rendered after boot.
- Fresh Settings process 572099 displayed General at the 16 s screenshot;
  14 s was still black. The old-binary trial also had full General at 16 s.
  New main-thread CPU/runqueue over the ~22 s observation: 18.037/0.048 s,
  old 15.848/0.015 s. This does not demonstrate an app-opening speedup.
- Fresh Files process 573663 displayed Browse and “On My iPad is Empty” by
  20 s. Main-thread CPU/runqueue: 10.191/0.024 s versus old 11.348/0.261 s.
  Different boot/daemon conditions prevent attributing the difference to the
  helper change. Neither app was terminated during its observation window;
  the panel reported cpp, dropped_frames=0. No file contents/settings changed.
- The new boot still had Stocks/WorldClock ChronodWidgetExtensionWatchdog
  terminations and background jetsam. A ClassKit `progressd` SIGSEGV occurred
  during Settings launch. Its relation to this change is **unresolved**; do
  not label the runtime fault-free. An old-QEMU control boot is the next check.
- Additional exact-helper ASan+UBSan run passed all 147,456 cases. Live images,
  samples, logs, and checksums remain ignored under
  `build/performance/app-launch-review/`. All timing is server/observation
  data, not browser input-to-glass or animation FPS.

## Multi-register TBL/TBX optimization verified; deployment pending

- Extended the existing QEMU 10.2 SSSE3 helper patch to 2–4 registers using
  disjoint high-nibble masks and PSHUFB. The specialized one-register path and
  scalar fallback are preserved. V31→V0 wrap, aliased inputs, and D-form upper
  clearing retain the architectural behavior. No guest framework was patched.
- Added exhaustive translated checks in `translated_table_lookup_test.c` and
  a firmware-free `translated_table_lookup_benchmark.c` under
  `tests/host/linux_x86/`. Compile with
  `aarch64-linux-gnu-gcc -O2 -static -Wall -Wextra -Werror`, then run the same
  binary under old/new QEMU. The benchmark emits eight checksum/timing JSON
  rows for 10 million operations per case; timing is not a CI assertion.
- Alternated old/new binaries 12 times each on host CPU 0. Median reductions:
  two-table TBL/TBX **40.4%/33.6%**, three-table **35.0%/32.9%**, four-table
  **35.0%/48.1%**. Checksums match in every pair. One-table controls changed
  -0.6%/+1.2%. These are synthetic operator timings, not app-launch speedups.
- The exact production helper extracted into a native harness passed 147,456
  cases both with `-mno-ssse3` and `-mssse3`; the translated ARM64 suite passed
  under both old and new QEMU. Patch reverse-apply check and QEMU rebuild passed.
- Full Linux x86 Python suite: 69/69 passed. Translation suite compared outside
  the sandbox: both binaries retain the same two shared-clone failures and
  private-files failure. process_vm, DC ZVA, mremap, scanout, and table lookup
  pass. An initial sandbox run additionally denied process_vm; it is not used
  as the host regression result. An initial unittest discover command found
  zero tests; the corrected explicit 23-module invocation ran all 69.
- Built QEMU SHA256:
  `8d30d607d0799697f11b5d974fd9614ef68940b1072773ec7eddb3ad390a8ba2`;
  previous/runtime binary:
  `130111d19bd8862a65031ae452c904909d38488a234523f62d7b43da2750babc`.
  At this milestone the old session is still running; guest deploy/retest follows.
- Evidence remains ignored in `build/performance/table-lookup/`, including
  `summary.json`, alternating samples, helper harness, and regression logs.

## Follow-up app-launch review: measured CPU cost and bounded translator plan

- Reproduced Settings cold launch with a fresh Preferences process (559451).
  Across the first ~22 s, its main thread used 15.848 s CPU and waited only
  0.015 s on the runqueue. At 10 s the captured app was black; at 20 s General
  was visible. This is an observation bracket, not an exact app-ready time.
- Targeted main-thread SIG30 samples in a separate diagnostic launch show
  execution progressing through multiple guest frameworks. Those samples are
  excluded from latency comparisons. Host perf/strace attach is denied;
  permissions were not changed. An earlier trial did not actually terminate
  Preferences because the collector only listed one launchd thread's children;
  it is a warm trial, excluded from cold-launch conclusions. The collector was
  corrected to query all processes with launchd as parent.
- Code review found the existing SSSE3 TBL/TBX optimization covers only one
  16-byte table. Two-to-four-table operations still perform scalar per-byte
  register selection. This is a measurable translator cost to optimize; it
  has **not** been established as the dominant Settings cost.
- Implementation plan: keep this at L0, extending the existing QEMU helper
  patch in `tools/linux_x86/patches/qemu-10.2-tbl-ssse3.patch`. Select each
  16-byte table with PSHUFB plus disjoint index masks, load all inputs before
  any destination store, and retain the non-SSSE3 fallback. No link, syscall,
  firmware, resolution, cache-size, or watchdog contract changes.
- Test matrix: exhaustive byte indices, 1–4 registers, TBL/TBX, D/Q forms,
  destination/index/table aliasing, V31→V0 table wrap, D-form upper clearing,
  and checksum-verified old/new translator benchmarks. Extend the existing
  synthetic substrate test, then run translation regression and measure guest
  launches again. Do not claim app speedup from a helper microbenchmark alone.
- Raw measurements remain ignored in `build/performance/app-launch-review/`.

## Deployed post-merge GPU runtime (`libreims_vgpu.so` cache `2719` + `gpu-host` shm RPC) and full reboot

- Built the merged upstream+Linux GPU stack incrementally offline from
  `build/sync-main/src/{reims-vgpu,metal2vulkan}` (`reims-vgpu` at `9ddba41`
  with `pool_add_fd`, `metal2vulkan` at `2c6ba9e` with cache version **2719**,
  hot render-record manifest/preload, and bounded in-memory translation cache)
  using the private `nightly-2026-11-03` toolchain and `build/gpu-sysroot`.
- Rebuilt `gpu-host` with `./scripts/build-linux-gpu-host.sh` under default GCC
  `-Wall -Wextra -Werror` (clean after `56e7f868`'s `kernel/gpu_shm_rpc.h` fix),
  staged `gpu-host`, `reims-vgpu-compile`, and `libreims_vgpu.so` into
  `~/.local/share/idroid-x86/runtime/{bin,lib}`, ran `./scripts/idroid-x86 install-runtime`,
  and rebooted the entire live GPU session (`ikernel` PID `549389`, `gpu-host`
  PID `549387`, NVIDIA ICD, `GPU-host P-cores: 0-11`, 256 MiB cache/surface RAM,
  1488×2266, `cpp` encoder, live on `http://127.0.0.1:8080`).
- **Live verification**:
  - Confirmed **10 active Shared-Memory SPSC GPU RPC mappings**
    (`/memfd:idroid-gpu-rpc`) in `/proc/549387/maps`, eliminating `AF_UNIX`
    socket round-trips for ordered GPU commands.
  - Confirmed clean Home & app rendering (`dropped_frames=0`, no corruption) on
    this first boot after cache bump to `2719`:
    - **Files** (`553775`, `0-11`): first-change `203.1 ms`, settled `12.45 s`
      (`119` frames, `med_encode=4.21 ms`, `med_queue=0.057 ms`).
    - **Notes / MobileNotes** (`554253`, `0-11`): first-change `203.7 ms`,
      settled `13.20 s` (`97` frames; first-time shader translation on cache
      `2719`); `StocksWidget`/`WorldClockWidget` stayed on `12-19`.
    - **Files (warm)**: first-change `203.1 ms`, settled `3.38 s` (`75` frames).
- **Note**: First boot on cache `2719` rebuilds shader/render-record caches;
  subsequent launches/reboots benefit from persisted cache `2719` and preload.
  Cold launch time remains dominated by per-process `qemu-aarch64` cold JIT
  translation.

## General widget E-core placement (`--e-cores-widgets`) and launch readahead window (`--launch-readahead-ms`) (`21ed18c1`)

- **General background widget/poster/intents E-core placement (`--e-cores-widgets`)**:
  - Live inspection showed ~10+ `.appex` widget/poster/intents extensions running
    on `0-19` (competing for P-cores during boot and app launches) because they
    were not in `scripts/idroid-x86`'s hardcoded 8-item `--e-cores` list.
  - Added `launch_boost::is_background_widget_extension()` in `kernel/launch_boost.h`
    and `--e-cores-widgets` in `kernel/main.cpp`, `kernel/proc.h`, `kernel/proc.cpp`.
    Matches `WidgetRenderer_*` and `.appex/` binaries whose basename contains
    `Widget`, `Poster`, or `Intents`, while excluding interactive extensions
    (keyboards, share sheets, FileProvider). Explicit `--p-cores` and `--e-cores`
    still take precedence.
  - Simplified `scripts/idroid-x86`'s default `IDROID_E_CORES` to `chronod` and
    enabled `--e-cores-widgets`.
- **Configurable cold-launch file readahead window (`--launch-readahead-ms`)**:
  - `kernel/readahead.h`'s `LaunchFileWindow` previously hardcoded `1500 ms`
    (`kLaunchWindowNs`), which expired before QEMU-translated cold launches
    (10–17 s) `mmap`'d `Assets.car`, fonts, and resource bundles.
  - Added `readahead::set_launch_window_ms()` (clamped `[0, 60000]` ms, keeping
    the 1500 ms default and unchanged 24 MiB budget) and `--launch-readahead-ms`
    in `kernel/main.cpp`; `scripts/idroid-x86` defaults `IDROID_LAUNCH_READAHEAD_MS`
    to `15000`.
- **Verification**:
  - `tests/host/cputopotest.cpp` (`g++ -std=c++20 -O2 -Wall -Wextra -Werror`):
    PASS (4 new `is_background_widget_extension` / `select_exec_cluster` checks).
  - `tests/host/readaheadtest.cpp` (`g++ -std=c++20 -O2 -Wall -Wextra -Werror -Wno-unused-function`):
    PASS (5 new configurable/clamped/zero window checks).
  - `./scripts/build-linux-x86.sh`: PASS — 14/14 C++20 platform tests, native
    `fwprep`, static ARM64 `ikernel`, `p0probe`, and 69/69 Linux x86 Python tests.
  - Live GPU guest (`ikernel` PID `408527`, `gpu-host` PID `408524`, NVIDIA ICD,
    `GPU-host P-cores: 0-11`, 256 MiB cache/surface RAM, 1488×2266, `cpp` encoder):
    - Verified automatic E-core (`12-19`) placement on `CollectionsPoster`,
      `MercuryPosterExtension`, `PhotosPosterProvider`, `FindMyWidgetItems`,
      `HealthBalanceWidget`, `StocksWidget`, `WorldClockWidget`, and `chronod`.
    - Verified P-core (`0-11`) placement and clean rendering (`dropped_frames=0`):
      **Files** (`413594`, first-change `202.9 ms`, settled `12.45 s`, `105` frames),
      **Notes / MobileNotes** (`414041`, first-change `203.0 ms`, settled `10.49 s`,
      `97` frames), and **Files warm** (first-change `203.0 ms`, settled `3.08 s`,
      `73` frames; session live at `605` frames on port `8080`).
- **Limitations**: Single-run post-deploy observations without a matched A/B
  baseline; no percentage speedup is claimed.

## Live guest verification of `--p-cores-apps` and `gpu-host` P-core placement

- Staged the newly built `ikernel` and `fwprep` via `./scripts/idroid-x86 install-runtime`
  and verified live Mach-O smoke (`./scripts/idroid-x86 smoke` →
  `IDROID_HOST_KERNEL_MACHO_OK pid=100`, `cpu_topo: 20 CPUs (12 P, 8 E)`).
- Inspected the previous pre-deploy session before stopping: `gpu-host` PID `312569`
  had `Cpus_allowed_list: 0-19` and `ikernel` PID `312573` had hardcoded
  `--p-cores SpringBoard,backboardd,Preferences,Files`.
- Started the new live GPU session (`--gpu --translation-cache-mib 256 --surface-ram 256`,
  NVIDIA ICD, 1488×2266, `cpp` encoder):
  - Confirmed `gpu-host` pinned to **`0-11`** (`taskset -cp` and `idroid-x86 status`:
    `GPU-host P-cores: 0-11`), `SpringBoard` and `backboardd` on **`0-11`**, and
    `chronod`/`WorldClockWidget`/`StocksWidget`/`WidgetRenderer_` on **`12-19`**.
  - Verified automatic `--p-cores-apps` placement (with no app names in `--p-cores`)
    and rendered UI across four distinct apps, with `dropped_frames=0` and panel
    median encode ~`4.15–4.78 ms` / queue ~`0.053–0.059 ms`:
    - **Calculator** (session 1, PID `393810`): `cpus_allowed=0-11`, first-change
      `205.0 ms`, rendered full UI (`20×30 = 600`).
    - **Settings / Preferences** (session 1, PID `394824`): `cpus_allowed=0-11`,
      first-change `203.8 ms`, full `Cài đặt chung` UI settled at `17.14 s`
      (`121` frames).
    - **Files** (session 2, PID `404187`): `cpus_allowed=0-11`, first-change
      `203.1 ms`, full UI settled at `12.90 s` (`138` frames); warm reopen:
      first-change `202.8 ms`, settled at `2.93 s` (`68` frames).
    - **Notes / MobileNotes** (session 2, PID `404618`): `cpus_allowed=0-11`,
      first-change `204.1 ms`, full UI settled at `9.88 s` (`89` frames).
  - Background daemons spawned during launches (`splashboardd`, `diskarbitrationd`,
    `localspeechrecognition`, `DesktopServicesHelper`, `contentlinkingd`,
    `findmylocated`, `accountsd`) remained on `0-19` as intended.
- **Observed issues & open follow-ups**:
  - In session 1 (`388521`/`388519`), sending `/api/key {"name":"home"}` while
    leaving Settings stalled frame delivery at frame `997` (guest stack dump
    showed `SpringBoard` main thread and a `backboardd` thread both in
    `mach_msg2_trap`). Restarted cleanly into session 2 (`399740`/`399738`);
    using bottom-edge swipe-to-Home worked cleanly through Files, Notes, and
    warm Files (`1079` frames, live on port `8080`).
  - Several `.appex` widget extensions not in `--e-cores` (`PhotosPosterProvider`,
    `FindMyWidgetItems`, `TipsWidget`, `RemindersWidget`, `CalendarWidgetExtension`,
    `PhotosReliveWidget`, `WeatherWidget`, `GeneralMapsWidget`) still ran on
    `0-19`; a general widget/extension E-core policy is a natural next step.
  - These are post-deploy observations without a matched pre-change A/B run; no
    percentage speedup is claimed. Screenshots/artifacts remain ignored under
    `build/performance/pcore-apps-test/`.

## App-launch smoothness: general P-core placement for foreground apps & `gpu-host` (`56e7f868`)

- **General foreground-app P-core placement (`--p-cores-apps`)**: Previously,
  `scripts/idroid-x86` hardcoded `--p-cores SpringBoard,backboardd,Preferences,Files`,
  leaving every other foreground iOS app (Safari, Photos, Notes, Calendar, Clock,
  Maps, Games, user IPAs, etc.) outside `--p-cores`. Those apps only received
  `launch_boost` on their main thread for 1.5 s (while child threads were dropped
  back to all CPUs by `CloneGuard`), allowing cold-launch and animation work under
  `qemu-aarch64` to drift onto >2× slower E-cores.
  - Added `--p-cores-apps` in `kernel/main.cpp`, `kernel/proc.h`, `kernel/proc.cpp`,
    and pure cluster selector `launch_boost::select_exec_cluster()` in
    `kernel/launch_boost.h`. Explicit `--p-cores` wins first, explicit `--e-cores`
    wins second, and `--p-cores-apps` places any user-facing foreground `.app`
    bundle (`launch_boost::should_boost(path, spawned_as_app())`) on P-cores while
    keeping `.appex` extensions, widget renderers, and background UI services off
    P-cores.
  - Updated `scripts/idroid-x86` to drop the hardcoded `Preferences,Files` list
    (`IDROID_P_CORES` defaults to `SpringBoard,backboardd`) and pass `--p-cores-apps`.
- **Host P-core placement for `gpu-host`**: M24 observed `gpu-host` scheduled on
  E-core CPU 14 on the 13th Gen Intel Core i5-13500 during shader translation and
  command submission.
  - Added `tools/linux_x86/host_cpu_topology.py` mirroring `kernel/cpu_topo.h`'s
    uniform frequency-source selection, ≥10% cluster separation, ≥2 P-core floor,
    and allowed-CPU intersection. Live detection on this host returns `0-11`.
  - Updated `tools/linux_x86/linux_session.py` to apply P-core affinity to
    `gpu-host` on heterogeneous Linux hosts (opt-out via
    `IDROID_GPU_HOST_P_CORES=0`) and surface `GPU-host P-cores` in `status`.
- **Unblocked GCC `-Werror` on upstream shared-memory GPU RPC**: Fixed
  `-Werror=class-memaccess` in `kernel/gpu_shm_rpc.h` (`shm_rpc_init`) via
  `memset(static_cast<void*>(rpc), 0, offsetof(ShmRpc, req_ring))`. Verified clean
  syntax with `g++ -std=c++17/-std=c++20 -Wall -Wextra -Werror`.
- **Verification**:
  - `tests/host/cputopotest.cpp` (`g++ -std=c++20 -O2 -Wall -Wextra -Werror`):
    PASS (including 7 new `select_exec_cluster` cases and live hybrid check
    `total=20 heterogeneous=1 p=12 e=8`).
  - `./scripts/build-linux-x86.sh`: PASS — C++20 platform tests, native `fwprep`,
    static ARM64 `ikernel`, `p0probe`, and 69/69 Linux x86 Python unit/integration
    tests (including `test_host_cpu_topology.py`, `test_gpu_blur_startup.py`, and
    new `gpu-host` affinity + `--p-cores-apps` checks in `test_session_lifecycle.py`).
  - `scripts/test_web_panel_bridge.py`: 14/14 PASS.
- **Limitations & next steps**:
  - Live guest binaries were not redeployed or re-benchmarked in this milestone;
    end-to-end app-launch timing A/B remains to be measured after staging the new
    `ikernel` and restarting the session.
  - `work/src/reims-vgpu` still has pre-merge patches applied (missing `pool_add_fd`),
    so rebuilding `gpu-host` against the merged upstream GPU shared-memory RPC
    requires updating `work/src/reims-vgpu` and rebuilding `libreims_vgpu.so` first.

## Upstream synchronization into `linux`

- Created `linux` from the `port/linux-x86` checkpoint (`5f41acb8`). Upstream
  uses `main`, with no `master`; local `main` was fast-forwarded to `e3aeb396`.
  The merge preserves Linux history and resolves all seven conflicts. The target
  remote is `fork` → `bit01vn/iDroid`; publish only `linux`.
- Retained Linux syscall dispatch/register adapters alongside upstream pthread
  cancellation, Android guards, and GPU RPC/shared pools. Removed CRLF/LF noise,
  kept the dual-source patch last, and advanced the runtime cache to **2719**
  after upstream's 2718.
- Passed: ARM64 kernel build and Mach-O smoke, 14 platform tests, pthread
  cancellation test with Clang, 121 Python tests, two Node scripts, fwprep
  test/vet/build, 58 GPU floor tests, and both GPU patch-series checks. Fixed
  and revalidated two stale merge-time fixtures; both CodingPlan audits passed.
- GPU-host syntax passed with Clang. GCC `-Werror` still reports
  `class-memaccess` in the new shared-memory header; neither the default GPU-host
  build nor the entire GPU suite is verified green. The new Rust GPU library
  has not been built/deployed, and the guest has not been restarted. Runtime
  measurements below describe pre-merge binaries, not a post-merge retest.
- Created Signed-off-by merge commit **`a2d7e95c`** (parents `5f41acb8` and
  `e3aeb396`) and successfully pushed it to
  [bit01vn/iDroid:linux](https://github.com/bit01vn/iDroid/tree/linux). Local
  `linux` tracks `fork/linux`. No changes were pushed to `main`, and no branch
  was overwritten.
- Conflict details, validation, limitations, and future sync procedure:
  [LINUX_X86_BRANCH.md](LINUX_X86_BRANCH.md).

## Normal runtime results after commit `50382a65`

- Restarted through the main launcher without QEMU/GPU-host wrappers, draw tracing,
  or Vulkan validation layers. Kernel 312573 / GPU-host 312569; command lines
  confirmed all four system-env flags; NVIDIA, 256 MiB cache/surface RAM,
  1488×2266, cpp encoder. The guest was running on web port 8080 at this milestone.
- Closed freshly opened Files and Settings, then Games from the app switcher:
  the blurred background remained correct, with no green/striped background
  reproduced in those actions. Files and Settings had real thumbnails after
  rendering; older Camera/Games cards were sometimes black. Black cards and
  all graphics problems are not considered resolved.
- Settings was black at 10 s and displayed General at 30/60 s; Preferences PID
  318364 stayed unchanged across all three samples. About opened afterward.
  No Preferences watchdog/0x8badf00d appeared in the observation window;
  ChronodWidgetExtension still had a watchdog. Settings watchdog resolution
  remains unproven.
- Two initial raw captures contained 214/92 frames with no dominant green, but
  ended before their corresponding close actions; they do not prove clean
  app closing. The final run started recording and closed Games in the same
  script: 278 frames/20 s, none above the green heuristic. Timestamps confirmed
  that capture covered the close action. The heuristic does not detect all
  corruption; the post-close image was also inspected directly.
- The first Home measurement exited 143 after four trials; partial data was
  saved separately. A detached rerun started on Home page 2 and completed
  6/6 image changes followed by settling. First-changed-JPEG proxy: p50
  291.45 ms, p95 318.72 ms. Across 223 frames in the first two-second windows:
  encode p50/p95 4.37/7.72 ms, queue 0.056/0.092 ms,
  receive-to-encode-done 4.43/7.77 ms; pending-frame drop delta 0. Frame
  intervals p50/p95 20.21/114.71 ms include post-gesture idle and do not
  establish animation FPS or input-to-photon latency.
- These are post-fix observations without a matched baseline; no percentage
  speedup is established. Cold launch remains slow and the response proxy
  remains around 0.3 s. The system is not considered fully smooth. Resolution
  and effects were not reduced.
- Evidence remains in `build/performance/current-error/deployed-render-blurs/`;
  completed measurements are in
  `measured-pages/{page-trials.json,page-summary.json,measurement.log}`.
  Do not commit logs/images/raw frames/firmware. The launcher change passed
  61 Linux x86 Python tests and the CodingPlan Issue Fix Gate.

### Evidence-led next steps

1. Time the same gesture from panel-touch in `kernel/hostlink.cpp`, through
   IDTM/mach_time_of and HID enqueue in `kernel/iokit.cpp`, to present/scanout
   and encoding. Separate gesture recognition/JPEG observation latency from
   actual guest waiting before optimizing further.
2. Investigate 10–30 s cold launches and ChronodWidgetExtension watchdogs using
   IPC/stacks and memory pressure. RLIMIT_NICE remains 0; host security settings
   and cache/pool sizes were not changed to conceal the problem.
3. Unsupported ASTC and black cards/widgets require their own RCA/tests. The
   three surface-suite failures recorded below remain open; the entire GPU
   suite is not green.

## Deploying the blur policy in the Linux GPU launcher

- Isolated four CA flags selecting render-pass blur, leaving RenderBox,
  precompiled pipelines, compressed CG images, and vibrancy unchanged. Files
  showed its navigation bar and thumbnail content; the background remained
  correct when closing it. Session 302678/302676; images/logs in
  `render-blurs-guest`. Traces contained blur fragment passes and no backdrop
  compute. Blur still runs on the GPU.
- Updated `scripts/idroid-x86::_session-run` to forward four flags through
  `--system-env` for GPU sessions. The software branch retains its prior policy.
  Resolution stays 1488×2266; green frames are not discarded or hidden behind
  old images. Shader/Vulkan capabilities were not changed.
- The new test executes the shell launcher through an argv-recording translator:
  all four missing-flag subtests were RED before the fix; three tests were GREEN
  afterward, covering guest-wide scope, software isolation, and preservation of
  other RenderBox/pipeline choices.
- The full Linux x86 Python suite, shell syntax, Python compilation, and
  CodingPlan Issue Fix Gate passed. Audit of the new test: one file, zero errors
  or warnings. The SOLID parser does not support shell, so `sh -n` is recorded
  separately; files=0 is not presented as a source audit. RCA/plan:
  `linux-x86-gpu-blur-startup-rca.json`.
- Limitations: the instruction-level compute-blur defect is unidentified. This
  fix restores a compatibility policy omitted at the composition root. Black
  widgets/thumbnails and unsupported ASTC remain. There is no causal evidence
  of resolved watchdogs or improved latency.
- The next step at this milestone was to restart through the fixed launcher
  without wrappers/tracing/validation, then check normal behavior and cadence;
  deployment was not yet complete at that point.

## CA/RB compatibility comparison: a positive signal

- With eight CA/RB flags, closing Files and restored Settings cards preserved
  the blurred background. Reopened Settings, waited for General to render fully,
  returned Home, entered the switcher, and closed that freshly opened instance:
  `close-reopened-settings.jpg` remained correct. One session/three actions do
  not prove all corruption is resolved.
- Backboardd traces switched to `narrow_blur_*_frag_lph`,
  `downsample_4_frag_lph`, and `variable_blur_downsample_frag_lph`, with no
  `backdrop_capture_compute` or `variable_blur_downsample_compute`. These are GPU
  render passes; blur, resolution, and animation remain enabled.
- Widgets and switcher thumbnails still contained black blocks, and full-screen
  ASTC was still rejected. Settings took over 10 s to launch; no valid latency
  measurement was available. Watchdog and app-opening improvements were unproven.
- Next, isolate four render-pass selection flags for blur/backdrop/copy-mip/
  downsample, removing the other four from the diagnostic wrapper to avoid
  unnecessarily moving RenderBox to CPU. Integrate only after verification.
- Additional NVIDIA tests: heap_alias 9/9 and attachment_views passed. Surface
  suite: 14 passed/3 failed; two fault-injection cases repeated a
  vkSignalSemaphore value (VUID-03258), and one counted three external images
  instead of two. Expectations were unchanged; these failures were not linked
  to corruption without evidence. Logs: `gpu-test/surface-validated.log`; the
  runner stopped before later suites.

## Linux GPU compatibility-environment experiment

- Added only `CA_DISABLE_COMPRESSED_CG_IMAGES=1` through a diagnostic QEMU
  wrapper, kernel 287713 / GPU-host 287711; verified the flag in launchd's
  command line. ASTC4x4LDR 1488×2266 rejection, InvalidResource, and a black
  Files screen remained. This flag alone was insufficient and was not integrated.
- Logs/state/images: `build/performance/current-error/no-compressed-guest`.
  The user also interacted during this session, so it is neither a latency
  benchmark nor proof of exact reproduction of the original Files-close scenario.
- Booted kernel 295758 / GPU-host 295755 with eight CA/RB compatibility variables
  from `scripts/boot-gpu.sh` using a separate ignored wrapper, keeping the other
  variables unchanged. Did not add `gpu-not cameracaptured`, to avoid mixing
  camera changes into the experiment. This was still a configuration experiment,
  not a confirmed fix.

## Reproducing Files closing under Vulkan validation

- Diagnostic guest: kernel 281844 / GPU-host 281840, 256 MiB surface RAM/cache,
  NVIDIA, 1488×2266. Confirmed `libVkLayer_khronos_validation` in
  `/proc/281840/maps` and active layer logging.
- With user input paused, opened Files, entered the switcher with a short
  swipe/hold/release, then closed Files. `switcher-released.jpg` was normal;
  `close-files-5.jpg` had a green/corrupt background. Artifacts and UTC action
  timestamps: `build/performance/current-error/validated-guest/`.
- The recorder caught corrupt raw sequences 1188/1193/1194, about 30% dominant
  green. Validation reported only the known renderPass-09652 false positive;
  no new synchronization VUID appeared in this reproduction. This does not
  establish complete GPU correctness.
- The compositor sampled a 372×567 BGR10_XR (554) IOSurface. Surface 71 had no
  recorded GPU writes at the snapshot. Read-only RAM capture decoded as BGR10XR
  with pitch 1504 showed the same corruption. Investigation therefore needs to
  trace snapshot/CPU pixel production, beyond final compositing shaders.
- Review found that the Linux GPU launcher omitted compatibility variables
  present in `scripts/boot-gpu.sh`, particularly
  `CA_DISABLE_COMPRESSED_CG_IMAGES`. This fits rejected ASTC thumbnails but
  does not prove the background's root cause. The next experiment was to test
  that flag alone with the same capture/gesture before changing production.

## Validation layer verified on NVIDIA

- Built Khronos VVL `vulkan-sdk-1.4.363.0` successfully with Werror, installed
  privately in `build/vulkan-validation/install`; no system installation.
- Without UNVALIDATED, all five validation-helper tests passed, including
  tool version 363, deliberate invalid maxLod, and a two-fill hazard without
  a barrier (recorded only, never submitted). This confirms logging and sync
  validation work, rather than inferring success from an absence of messages.
- Reran fetch 23/23, real_size_renders 4/4, and extended_range 18 passed/1
  ignored with the layer and sync validation: all passed. renderPass-09652 is
  a VVL <=363 false positive already documented/filtered upstream in M2V;
  no new ignore or expectation changes were added.
- Logs: `build/performance/current-error/gpu-test/*-validated.log` and
  `validation-proof.log`. Synthetic suites had not reproduced guest corruption.
- Next: reboot the diagnostic session with the verified layer and draw tracing;
  return surface RAM to 256 MiB because 1024 did not fix corruption. Keep
  1488×2266 and the 256 MiB cache. Do not compare product FPS using traced runs.

## IOSurface pool and validation-tool experiment

- Tested a 1024 MiB IOSurface pool (GPU-host default) instead of 256 MiB, changing
  only pool capacity with the same cache/NVIDIA/renderer/resolution. Kernel
  273071 / GPU-host 273069. `surface1024/current.jpg` still showed striped/
  colored-block switcher corruption while closing an app. Increasing the pool
  was not a fix; 256 MiB exhaustion was unproven. Product defaults were unchanged.
- Tried Ubuntu layer 1.3.275 privately under `build`. It did not understand new
  Vulkan pNext/formats and wrote messages to stderr instead of the helper's
  expected log. Exit=0 with that old layer does not certify clean validation.
  Expectations/checks were not weakened to obtain a pass.
- LunarG SDK/repository endpoints returned HTTP 403. Switched to Khronos source
  tag `vulkan-sdk-1.4.363.0`, commit `15c64e73db67`, matching M2V documentation,
  with known-good dependencies and Werror. Built under `build/vulkan-validation`
  with three jobs, without system installation. At this milestone the build was
  ongoing; incompatible old-layer warnings were not used to blame the guest.

## Standalone Vulkan test results

- LLVM 18 could not read the `captures(none)` fixture: an environment issue,
  not a RED reproduction of corruption. Obtained LLVM 21.1.8 from
  apt.llvm.org/noble, checked SHA256 against package metadata, and extracted it
  privately to `build/llvm-21`. System compilers/fixtures were unchanged.
- With LLVM 21, the basic test passed. On NVIDIA GTX 1660 Ti: fetch 23/23,
  real_size_renders 4/4 (including 2560×1600 and attachment sampling through a
  view), extended_range 18 passed/1 previously ignored, including XR blend MRT
  and 4x MSAA through input attachments. Ignored/hazard cases outside scope
  were not run.
- These tests used supported `UNVALIDATED=1` because the Khronos layer was not
  yet installed; they do not establish absence of VUID/synchronization errors.
  Logs: `build/performance/current-error/gpu-test/`. No standalone test yet
  reproduced guest corruption; expected results/capabilities were unchanged.
- Corrupt raw frames alongside passing standalone tests pointed further toward
  IOSurface/resource/transition integration without identifying a component.
  GPU code was not changed without suitable RCA and a reproduction test.

## New evidence in the diagnostic GPU session

- The user confirmed any app could trigger corruption when swiped closed.
  Automated input stopped while the user used Settings; only read-only panel
  recording continued.
- A 120-second recording caught three more corrupt sequences, 2336/2341/2342,
  with about 73% unusually dominant-green pixels. Raw PNG/RGBA and metadata:
  `build/performance/current-error/repro/`. A freshly rebooted GPU session
  reproduced it, excluding a stale JPEG cache from a prior session.
- Warn logs showed runtime Conversion rejection of ASTC4x4LDR format 204,
  520×520 ShaderRead texture, then RefusedObjectNamed and command-buffer
  InvalidResource. The translator has a pure ASTC decoder, but the runtime
  does not create a decoded twin when native ASTC is unavailable. This had
  not been proven to directly cause switcher-background corruption.
- Warnings about unpinned guest GPU addresses/no Shared pool also appeared.
  This limitation is documented in host code and is insufficient to assign
  blame. Capabilities, Vulkan limits, and named shaders were not falsified.
- Started building/running the existing synthetic test
  `every_device_orders_each_fetching_draw_after_the_draws_before_it` on NVIDIA,
  with m2v_gpu cfg, LLVM 18, and private SPIRV tools under `build`. Without the
  Khronos layer, it used supported `UNVALIDATED=1` with that limitation recorded.
  A test still building was not called PASS or a RED reproduction of this bug.

## Diagnosing corrupt frames when swiping apps closed

- Prior viewer/handoff commit `f9e26b6f` had DCO sign-off from bit01
  <bit01.vn@gmail.com>.
- The user clarified the trigger: swiping apps closed in the switcher, after
  initially describing Home-page swipes. Captured the switcher with a green,
  repeating-pattern background.
- The next capture caught a corrupt RGBA frame directly from panel TCP,
  sequence 14675, 1488×2266. Old and new encoders produced byte-identical JPEGs
  from that corrupt buffer; the old encoder's image was green too. Evidence:
  `build/performance/current-error/corrupt/`. Corruption precedes JPEG; isolate
  GPU/IOSurface/scanout rather than attributing it to the SIMD resampler.
- Saved the faulty session's logs/state in `pre-diagnostic-boot`, then booted
  the same GPU/NVIDIA/256 MiB cache/256 MiB surface RAM configuration with
  `REIMS_VGPU_LOG=warn`. Resolution, shaders, and Vulkan limits were unchanged.
  Diagnostic kernel 259071 / GPU-host 259069 was booting to capture GPU-command
  failure reasons. No shader/render-path change preceded a reproduction test.

## Newly reported graphics corruption

- Read the viewer directly without sending input after the user reported a
  problem. `build/performance/current-error/screen.jpg` confirmed switcher
  background corruption into green blocks/repeating patterns. Unresolved.
- Viewer connected, cpp encoder, dropped_frames=0; snapshot encode ~4 ms and
  queue ~0.04–0.06 ms. GPU still refused the WidgetRenderer_
  primitive_color_fragment pipeline and accumulated invalid-resource command
  buffer failures. Evidence did not identify that widget pipeline as the cause
  of this particular background corruption.
- Encoded the same TCP-panel RGBA buffer with old/new libraries: byte-identical
  JPEGs. However, the guest had returned Home and was no longer corrupt by the
  time raw capture ran. This validates the codec on Home, not the corruption
  source in the switcher. Capture must occur during the fault.
- Per the user's new convention, create a DCO commit after every milestone
  documentation update. The first packages verified viewer fixes and explicitly
  states these limitations; logs/images/firmware/build artifacts stay out of Git.

## Animation and app-switching review

- Started at HEAD `193eaf44` (M24), clean worktree, guest kernel 233980 /
  GPU-host 233977, 256 MiB cache, NVIDIA, 1488×2266.
- PanelBridge review found a TOCTOU race between connection-generation checking
  and JPEG publication. Reconnect could intervene and publish an old frame in
  the new session. A barrier test reproduced RED frames=1 instead of 0.
  Holding the generation guard through publication made it GREEN, alongside
  all 20 panel tests.
- Metrics used nonexistent `FrameEncoder.name`, mislabeling C++ as pillow.
  Status/metrics comparison was RED (cpp versus pillow); fixed to use backend.
- Host blocked perf (`perf_event_paranoid=4`); host limits were unchanged.
  No additional profile justified assigning a guest hot loop to a function.
- SIMD prototype retained byte-identical JPEGs. Deployed SSE4.1 resampling
  selected by CPU capability, retaining scalar fallback on ARM/other CPUs.
  `bilinear_row.h` separates the algorithm from libjpeg. Final alternating
  benchmark, 32 runs/version: gradient median 4.24 → 3.26 ms, noise
  5.92 → 5.02 ms at 1488×2266. Size, quality, rounding unchanged. This measures
  encoding, not guest main-thread acceleration or input-to-glass improvement.
- The resampler passed 240 guarded cases, edges/odd dimensions/weights 0–256,
  natively, with ASan+UBSan outside the sandbox, and scalar ARM64/QEMU. Native
  ABI/JPEG 6/6 and panel/receive/encoder 30/30 passed. CodingPlan audits of
  resampling source, bridge, and bridge test had no errors/warnings; diff check
  passed.
- Added queue_ms and receive_to_encode_done_ms alongside encode_ms on the same
  CLOCK_MONOTONIC. A fake-clock test verifies 2 ms queue, 5 ms encoding, 7 ms
  receive-to-done. Socket cleanup logs debug information and catches only
  OSError, rather than swallowing every exception. CodingPlan Issue Fix Gate
  passed RED/GREEN race/backend checks, full panel regression, and static checks.
- Linux x86 suite 58/58 and both browser ownership/recovery tests passed.
- The user paused input. The guest was finishing the user's switch to Vietnamese.
  Wrong-scene/language-transition trials were excluded and saved separately in
  `before-wrong-scene` and `before-language-switch`. A new baseline began after
  Vietnamese Home appeared, plus 30 s settling. Black widgets and
  WidgetRenderer_ primitive_color_fragment status 1 predated this viewer; their
  full cause was unknown and was not considered fixed. Staged viewer PID 252601
  through LinuxSession identity/lock without restarting kernel/GPU-host. Only
  the panel package/native encoder were staged. Backup:
  `build/performance/animation-review/viewer-backup`; metadata:
  `staged-viewer.json`.
- Live encode median/p95 7.40/10.88 → 5.61/7.89 ms. Queue median/p95
  0.070/0.164 ms, receive-to-encode-done 5.69/8.10 ms. Raw receive
  4.78/8.77 → 4.34/7.95 ms. Encoding was not established as the main stutter
  cause.
- Before: 10/10 swipes, proxy p50/p95 368/793 ms. After: 9/10, 311/1006 ms,
  one timeout, substantially fewer frames. No end-to-end improvement claimed.
  Three-second transitions did not ensure each app rendered before the next
  action; many images still showed Home/placeholders. Diagnostic only, not an
  app-opening benchmark.
- Language switching restarted SpringBoard as PID 244828 and reinitialized apps.
  Settings PID 250924 hit watchdog namespace 0xa/code 0x8badf00d: unresolved.
  Host MemAvailable ~7.8 GiB, memory PSI avg10=0 and avg60~0.02; host swapping
  was not established as the main bottleneck.
- A two-second CPU sample showed BackgroundShortcutRunner ~194%, SpringBoard
  ~128%, Preferences ~111%, Files ~103%, JournalWidgets/WeatherWidget ~100%
  each. BackgroundShortcutRunner allowed CPUs 0–19, primary UI processes 0–11.
  Kernel log reported QoS niceness off because RLIMIT_NICE=0, preventing
  unprivileged nice-level demotion/restoration. RLIMIT_NICE/perf_event_paranoid
  were unchanged. Background stack-helper output: `background-stacks.log`.
  No particular guest function was identified as CPU-bound; sample running
  guest threads before changing kernel algorithms.

### Outcome and state at the end of that review

- New native encoder and PanelBridge lifecycle fix deployed to viewer PID
  252601. Kernel/GPU-host stayed 233980/233977. Guest remained 1488×2266;
  status and metrics both correctly reported C++, dropped_frames=0 at the
  final snapshot.
- Alternating identical-pixel microbenchmarks showed ~15–23% less encoding
  time, depending on input, with byte-identical JPEG output. This is a viewer
  stage improvement, not proof of better guest FPS/stutter. Raw measurements
  remain in `live-summary.json`; language changes, app restarts, and unsettled
  transitions invalidate animation A/B conclusions. Some screenshots showed
  the wrong scene, so app-ready latency was not published. HTTP 204 was not
  substituted for visual acceptance.
- The final screen unexpectedly showed Photo Booth's location-service dialog
  instead of Home. Input stopped; the screen/dialog decision was left untouched.
  Input outside the script and queued events were not fully explained.
- Passed 58 Linux x86 tests, 30 panel/encoder tests, two browser tests, C++
  -Werror, scalar ARM64/QEMU, ASan+UBSan, and strict audits of changed files.
  CodingPlan Issue Fix Gate passed; manifest `reconnect-rca.json`, log
  `fix-gate.log`.
- Next priority: measure QoS/runnable waiting and running guest stacks under CPU
  contention, then adjust general QoS/capability policy if evidence supports it.
  Do not add app-name pinning lists or blanket cache increases to hide watchdogs.
  Investigate widget primitive_color_fragment and post-locale-change Settings
  watchdog independently. This change resolved neither issue.

## GPU and CPU topology milestone

- **M24: P-core/E-core placement, asynchronous one-slot PanelBridge encoder,
  and `TCP_NODELAY` on `/stream.mjpg`:**
  - `probe_translation_cache.py --cache-mib 64` on Intel Core i5-13500
    (12 P logical CPUs 0–11, eight E CPUs 12–19) confirmed warm qemu-aarch64
    loops on an E-core took 7.33 ms versus 3.40 ms on a P-core (>2×).
    Live backboardd (CPU 15), a SpringBoard worker (CPU 18), and GPU-host
    (CPU 14) were on E-cores while background widgets (RemindersWidget,
    HomeWidgetLockS, chronod, etc.) occupied 4+ cores.
  - Enabled `--home-cores`, `--p-cores SpringBoard,backboardd,Preferences,Files`,
    and `--e-cores chronod,WidgetRenderer_Default,RemindersWidget,HomeWidgetLockScreen,HomeEnergyWidget,JournalWidgets,StocksWidget,WorldClockWidget`
    in [scripts/idroid-x86](../../scripts/idroid-x86), respecting
    `IDROID_P_CORES`/`IDROID_E_CORES` without firmware modification.
  - Separated TCP receiving from asynchronous **one-slot latest-frame** JPEG
    encoding in [panel_bridge.py](../../docker/idroid_web_panel/panel_bridge.py).
    Intermediate frames are dropped when encoding falls behind; input/POWER
    is not blocked and pending frames are discarded on reconnect. Enabled
    `TCP_NODELAY` on `/stream.mjpg` in [web-panel.py](../../docker/web-panel.py).
  - **Live GPU results:** kernel PID 233980, GPU-host 233977, NVIDIA ICD,
    256 MiB cache. SpringBoard, backboardd, Preferences, and Files allowed CPUs
    0–11 (P); chronod allowed 12–19 (E). Settings/Preferences spawned in 0.30 s
    and displayed UI in **3.82 s**, no watchdog; Files started animating in
    0.68 s and displayed UI in **0.79 s**.
  - **Ten Home swipes:** first_changed_p50_ms 290.9 → **286.5 ms**, p95
    671.1 → **643.9 ms**. Average frames/1 s 27.0 → **28.8**, reported peak
    **36 FPS**, dropped_frames=0. Active intervals p50/p95 20.5/81.1 ms
    versus 20.6/84.1 ms.
  - **Original interpretation:** comparing gesture duration 0.10 s/0.35 s
    placed the initial ~250 ms swipe delay on SpringBoard's main thread
    (~94% of one P-core under QEMU TCG processing UIKit gesture/layout/
    CoreAnimation commit), rather than GPU (1.32 ms), hostlink::scan()
    (4.33 ms), or JPEG encoding (5.4 ms).
  - **Tests:** 18/18 test_web_panel*.py, including new one-slot-drop and
    reconnect-discard tests, and 18/18 test_session_lifecycle.py, including
    `test_session_forwards_hybrid_core_placement_flags_to_ikernel`, passed.

- GPU fix committed in metal2vulkan `57560cb497f6`, Signed-off-by bit01
  <bit01.vn@gmail.com>, Upstream-Status Pending. Exported with
  `scripts/gpu-sources.sh save metal2vulkan`; the series had 93 patches at
  this milestone.
- Native library/worker/GPU-host built and staged. Guest kernel 205385 /
  GPU-host 205383 reached Home with wallpaper and a transparent dock at
  1488×2266. Image: `build/performance/response-code/gpu/fixed/home-ready.jpg`.
  The earlier backboardd MaxFragmentDualSrcAttachments failure did not recur
  in the measurement window.
- Ten Home swipes with three-second pauses: first-changed-JPEG proxy p50
  308.3 ms, p95 656.0 ms. Earlier CPU timestamped result: 435.6/880.2 ms,
  but renderer/wallpaper differed, so this is only a single-run reference,
  not browser input-to-glass. Each one-second post-gesture window contained
  21–32 changed frames; within-window intervals p50/p95 19.3/96.6 ms.
  RGBA receive 3.55/5.64 ms, encode 5.44/10.05 ms. These are server-stage
  times, excluding browser display. Stutter remained and the ≤100 ms
  response target was not met.
- CPU-topology RCA: `init()` truncated cpufreq discovery at 16 policies;
  this machine has 20. Incomplete coverage caused homogeneous classification
  and lost the launch_boost P-core mask. A fake 20-CPU sysfs discovery test
  (12 P + eight E) using production init was RED at 20 P/0 E. Replaced the
  fixed array with ncpu-sized heap storage; GREEN at 12 P/eight E natively
  and on ARM64/QEMU. Existing cputopotest passed; new test registered in
  test-host.sh. Kernel built. CodingPlan audit: no errors, a 366-line file
  budget warning in cpu_topo.h. -Wall -Wextra -Werror, shell syntax, and
  whitespace checks passed.
- With the previous GPU kernel, Settings General rendered and Preferences
  PID 213455 stayed unchanged for 16 samples/32 s, without watchdog/abort
  in the log delta. About had not changed after five seconds, so that
  navigation was not accepted yet. Files PID 214432 stayed unchanged for
  32 s, showed Recents/No Recents, and accepted Browse/On My iPad is Empty
  touches. The 135-process guest/GPU-host tree used 18.79 GiB PSS; host
  swap ~1.93 GiB, memory PSI avg10/60/300 all 0. The initial RAM budget
  was not met.
- Staged/restarted the topology kernel, PID 215115 / GPU-host 215113.
  Runtime log confirmed `cpu_topo: 20 CPUs (12 P, 8 E)`. Linux x86 57/57
  and panel 24/24 passed; panel tests require outside-sandbox localhost
  sockets to avoid EPERM. CodingPlan Issue Fix Gate passed reproduction,
  cputopotest regression, and static checks. RCA manifest:
  `build/performance/response-code/cpu-topology-rca.json`. Confirmed complete
  Home; GPU-host VRAM 557 MiB.
- After 60 s settled on Home, ten new swipes under `gpu/topology` gave proxy
  p50/p95 290.9/671.1 ms, 23–33 frames per one-second window, within-window
  intervals 20.6/84.1 ms. Versus 308.3/656.0 ms before, this does not prove
  a repeatable Home speedup from topology. launch_boost needs its own app
  launch measurement. Built/staged kernel and GPU library SHA256 matched;
  manifest `runtime-binaries.json`. Boot still had daemon jetsam and
  ChronodWidgetExtensionWatchdog for WorldClock/Stocks; not all watchdogs
  were resolved. Prior kernel/GPU-host logs are saved in `gpu/fixed`.
- On the new kernel, Preferences PID 219953 stayed unchanged for 16 samples/
  32 s without a watchdog in the log delta. General → About displayed after
  a 10 s observation wait. That wait is not a precise navigation-latency
  measurement. Images/samples: `gpu/topology`.
- Files PID 220660 stayed unchanged for 16 samples/32 s and showed Browse/
  On My iPad is Empty. No Settings/Files watchdog or signal kill in that
  window. Five cold launches per app and a 30-minute soak were not completed.
- Of 15 swipe images, inspected ~351/595/838 ms samples: no obvious stripes/
  corruption in those three, insufficient to accept every transition.
  `moving-*.jpg` and `moving.json` remain in `gpu/topology`.
- Final full guest/GPU tree PSS: 16.87 GiB, no missing smaps PIDs; host
  swap ~1.94 GiB, memory PSI avg10/60/300 all 0. Different times/process
  counts prevent attributing lower memory to topology or claiming the median
  RAM budget was met. CLI cache defaults unchanged.
- Final GPU-host log lacked the old MaxFragmentDualSrcAttachments/Metal
  pipeline-build failure. At that milestone, kernel 215115 / GPU-host 215113
  remained on Home, explicit NVIDIA ICD, 256 MiB cache, C++ encoder,
  1488×2266, viewer `http://127.0.0.1:8080`.
- GPU validation remained limited: floor 58/58 and clippy passed; full
  runtime 424 passed/2 ignored/1 one_path failure in unchanged source.
  Translation suite still failed both shared-clone variants and private-files,
  matching the baseline before the QEMU fix. The entire project was not green.

## Next optimization steps after the GPU milestone

1. Use one clock to time touch receipt, HID enqueue/dequeue, guest event
   processing, submit/present, and JPEG receipt, locating the remaining ~300 ms.
   Add bounded instrumentation with tests, without changing watchdogs.
2. Repeat three matched scene/renderer runs and a 30-minute soak. Smoke and ten
   gestures per kernel do not meet the plan's acceptance thresholds.
3. Measure per-process cache/working set and jetsam timing before changing cache
   defaults. 256 MiB is experimental; a median RAM increase within 10% is not
   established across matched workloads.
4. Inspect in-motion images and remaining failures by pipeline. Input attachments
   without coherent tile ordering retain the limitations in upstream README.
   Absence of pipeline refusal does not establish all rendering is correct.

The following entries preserve experiment history, including reverted configurations.

## GPU fallback implementation history

- The automatic approval credit block during Rust installation cleared after
  the user requested continuation. Installed nightly-2026-11-03 privately under
  `build/toolchains`, leaving system Rust unchanged.
- New RED test in `metal2vulkan-runtime/src/tests/floor.rs` models a device with
  feedback loop and dualSrcBlend=true but dual-source limit 1 < eight outputs.
  Goal: choose existing input attachments for XR blend fallback while retaining
  feedback-loop support when planes cannot be inputs.
- Planned scope: floor.rs capability selection, runtime documentation, and
  RUNTIME_VERSION only; no Vulkan-limit guard changes or named-shader edits.
  Confirmed RED, then 58/58 floor tests passed after the fix. Full runtime:
  424 passed, two ignored, one one_path failure in existing device.rs/render.rs
  vendor branches/environment diagnostics, outside the fix. Advanced
  RUNTIME_VERSION 2717 → 2718 and updated README.
- Rust release build reached SDL; added private Wayland/EGL headers under build
  to retain the desktop backend rather than disabling it. Added X11/Xcursor/
  XInput2/XRandR as required by reims-vgpu-window checks. Reproduction script:
  `build/performance/response-code/gpu/build-native-reims.sh`, using private
  toolchain and `build/gpu-sysroot/root`. Detached build recorded PID/log/status
  after an earlier compile received SIGTERM. Only cleaned Cargo's SDL package
  in the new target, leaving the active runtime untouched. Release build exited
  0 after 3m49s, producing a 188 MiB library and 15 MiB compiler. Pass
  `CARGO_TARGET_DIR=work/src/reims-vgpu/target` to build-linux-gpu-host.sh to
  avoid selecting the old library.
- Old-library NVIDIA probe: feedback_loop=true, render_pass_inputs=false,
  tile_image_color_read=false, raster_order=false. New-library probe:
  render_pass_inputs=true, feedback_loop=true, tile_image_color_read=false,
  raster_order=false. Both exited cleanly; `floor-before.log`/`floor-after.log`
  remain under build. Rebuilt C++ GPU-host, staged library/worker/runtime,
  restarted GPU: kernel 205385 / GPU-host 205383. First 77 s: no recurrence
  of the old backboardd refusal/abort, VRAM 264 MiB versus 99. Subsequently
  reached Home and completed ten swipes as recorded above. Runtime clippy
  --lib --no-deps -D warnings passed. Added coherent tile-image preservation
  test; floor remained 58/58.
- User supplied DCO email bit01.vn@gmail.com; account name bit01 was used as
  announced. Commit/export completion is recorded in the newer entry above.

## GPU failure before the fix

- An official bundle was available; the guest created a context/compiled
  pipelines through NVIDIA (GPU-host 164168, VRAM 77 → 99 MiB, guest socket
  connected).
- GPU boot failed: repeated backboardd aborts, “Metal failed to build render
  pipeline”, shader `buffer_image_blit_frag_lph`. Translator rejected
  MaxFragmentDualSrcAttachments required=2, available=1.
- Source review confirmed the guard also checks attachment count written when
  dual source is used. This does not establish an erroneous source count.
  The guard/device limits were not bypassed or inflated.
- NVIDIA exposes attachmentFeedbackLoopLayout, dynamic rendering local read,
  and fragmentShaderPixelInterlock. The runtime chose feedback-loop dynamic
  rendering, not render-pass input attachments when raster_order=false.
  Investigated the existing input-attachment XR blend fallback.
- Rolled back to optimized CPU rendering, guest PID 168842, still 1488×2266/
  256 MiB cache. GPU logs retained under build; no runtime crash loop left active.

## GPU path reopened using a release artifact

- User had no Mac/bundle and required unchanged resolution. Checked release
  APK packaging rather than treating the missing local SDK as a final blocker.
- `scripts/build-apk.sh` packages the iOS bundle under assets/gpu. Stable
  v0.12.0 had different source locks and was not used indiscriminately.
- The API identified the official [beta release](https://github.com/tiann/iDroid/releases/tag/beta)
  as 0.12.0-407-g97075175. Beta GPU locks matched the repository: reims-vgpu
  `3b899cbdf39314775630789ea9969b660c89e82a`, metal2vulkan
  `2d78d33a4aeacb7a25ba39c3d42dea265a008d6a`.
- Downloaded APK under build/downloads and matched API SHA256
  `8078272ab3f66068a1e06c0e84e621e13f332866d3c3e5680f82d1ba7e44340c`.
  Extracted only assets/gpu/reims-graphics.bundle to
  `build/gpu/bundle/reims-graphics.bundle`: Mach-O arm64e, iPhoneOS, minimum
  26.0, wire-version-3; host RGFX_VERSION=3. No local Mac was needed for this
  experiment. Restarted with --gpu and an overlay without committing binaries
  or modifying rootfs, selecting NVIDIA ICD explicitly.
- Before GPU switching, measured the timestamped viewer on the same CPU guest
  in batches 3+3+4: 10/10 changed JPEGs, p50/p95 435.6/880.2 ms versus
  516.4/792.6 ms before timestamps. Median improved, tail worsened at a
  different time; no repeatable improvement established. Kept timestamps for
  protocol event-time correctness, without claiming render latency resolved.

## Further optimization at the user's required full resolution

- Retained 1488×2266 and 256 MiB runtime cache while optimizing scanout code.
- Benchmarked the actual production scan function: 30 samples after three
  warmups, full frame, ARM64 through current QEMU. Baseline median/p95
  12.511/13.321 ms. Commands/data: `build/performance/response-code/`.
- QEMU translated TBL/TBX through simd_tblx; scanout used table lookup on every
  16-byte vector to convert BGRA to RGBA.
- Scope: swizzle in `kernel/hostlink.cpp` using REV32 and one-byte EXT for RGB,
  preserving forced alpha=255, hashes, protocol, stride, resolution, and RGBA16F.
  Compiler fused REV32/EXT back into TBL, reaching only 12.32 ms. Replaced with
  bidirectional 16-bit shifts and mask 0x00ff00ff. Median/p95 became
  **4.317/4.371 ms**, unchanged checksum, ~65.5% lower median than baseline.
  Disassembly confirmed SHL/USHR/BIT instead of TBL. This measures scanout,
  not whole-system interaction latency.
- Added QEMU one-table (16-byte) TBL/TBX acceleration using PSHUFB on SSSE3
  builds, retaining old helpers otherwise. Preserved out-of-range indices,
  TBX, D/Q, and register alias semantics. Existing QEMU passed the new
  `tests/host/linux_x86/translated_table_lookup_test.c` synthetic test. Exported
  patch under `tools/linux_x86/patches/`; QEMU source remains under build.
  Passed all 256 indices, TBL/TBX, D/Q, destination/table/index aliasing,
  D-form upper-lane clearing, and two-register fallback cases.
- Rebuilt QEMU. Identical guest TBL workload on old/new QEMU: median
  12.600 → 5.761 ms, unchanged checksum. Repeated arithmetic scan median
  4.299 ms. Patch reverse-check passed. Staged QEMU/kernel, guest 156260,
  256 MiB cache, panel 27042/viewer 8080, 1488×2266; Home verified visually.
  Translation still had prior shared-clone/private-files failures; process-vm,
  DC ZVA, mremap, scanout, and table lookup passed.
- Settings opened after these changes. Preferences host PID 159319 lived
  through 32.5 s; image showed AutoFill & Passwords, with no Preferences
  termination in that run. Widget jetsam/watchdogs remained, so the whole
  session was not fault-free. Returned Home for swipes with three-second pauses.
- Input review found viewer omitted IDTM before IDTC, causing guest processing
  time to be assigned to touches. Added host-monotonic timestamps to every
  down/move/up/cancel through existing L10/L16 IDTM records, combining timestamp
  and touch in one send_raw to preserve order. HTTP API unchanged. Changed
  panel_bridge.py with TCP/HTTP integration tests in test_web_panel_bridge.py.
  Goal: preserve spacing under queued input; no evidence that this explained
  all latency. Missing-IDTM HTTP test RED → GREEN; panel 24/24 and both Node
  pointer/recovery tests passed. Staged/restarted viewer only, PID 161380;
  guest remained 156260, C++ encoder.
- Home after kernel/QEMU optimization, before timestamps: 10/10 changed JPEGs,
  p50/p95 516.4/792.6 ms, three-second pauses, 256 frames in the filtered ring.
  No percentage comparison with old one-second-pause trials. First timestamp
  run received SIGTERM after six images, no complete result JSON, so excluded
  from conclusions. Viewer/guest survived; reran short batches with progress.
- Initial `response-code/live-before/swipe.json` probe was mistakenly on
  Settings Date & Time, excluded from Home comparisons. Verify Home visually
  before every rerun.
- Expanded `scripts/test_panel_scan.py` to exact-byte checks at widths
  1/15/16/17/31/32/33/1488, padded rows, and varying alpha. Target: at least
  15% benchmark improvement on the same host before deployment.

## Results on the scanout-fixed runtime

- Built/deployed hash fix. At 256 MiB cache, Settings opened as **5/5 new
  processes** within one boot without extending watchdogs; General rendered
  and About navigation worked. At 64 MiB on the same kernel it still watchdoged.
- At 256 MiB, **10/10 swipes** changed JPEG, p50/p95 405.7/693.6 ms, versus
  7/10 and median 602.3 ms at 64 MiB after the fix. One run/configuration,
  different widget/cache states: not a statistical A/B result. JPEG-server
  latency may include prior animation and excludes browser display.
- The isolated 256 MiB ring contained 67 frames: encode p50/p95 7.81/12.34 ms,
  receive 4.99/8.84 ms. Intervals 234/398 ms include swipe pauses and are not
  FPS evidence. The plan's 100 ms/30 FPS targets remained unmet.
- 256 MiB cache raised PSS to ~18.8 GiB and host SwapUsed to ~1.8 GiB on a
  32 GiB machine. CLI defaults unchanged because the RAM budget was unmet.
  Runtime retained 256 MiB for user testing; the arm64e Metal bundle was still
  missing at this historical milestone.
- Final image confirmed Home; guest left running at 127.0.0.1:8080.
  Configuration/checksums: `build/performance/settings-render-256/final-runtime.json`.
- Scanout RED/GREEN regression passed. Full translation suite still failed
  shared-clone/private-files on existing QEMU; not all PASS. Those failures
  were not proven to cause Settings or remaining rendering problems.

## Investigating Settings and suppressed swipe frames

- Three main-thread samples of new Preferences PID 137092 progressed from
  Mach receive through SettingsHost/SiriSetup/Foundation to UIKit/SwiftUICore
  layout. Different stacks did not establish deadlock or a lost IPC.
  Artifacts: `build/performance/settings-render-rca/`.
- Host blocked perf at perf_event_paranoid=4; host configuration unchanged.
- Scanout RCA identified an independent bug: NEON `hostlink::scan` XORed v0/v2
  and v1/v3 before hashing. Two differently colored flat 16-pixel images had
  the same hash. Sender suppressed equal-hash frames, leaving an old image.
- RED: `python3 scripts/test_panel_scan.py` cross-compiled/executed the exact
  extracted production scan under QEMU and failed with
  `PANEL_SCAN_CHANGED_FRAME_SUPPRESSED`.
- Scope: retain four accumulators, feed each region into FNV in order instead
  of lossy pre-hash XOR in `kernel/hostlink.cpp`. Protocol, conversion, and
  Settings behavior unchanged. Test covers stable/changed-color images and
  RGBA output. GREEN, kernel built, runtime restarted as PID 138073 with
  64 MiB cache and C++ encoder; waiting for Home at that point.
- Outside-sandbox translation checks: process_vm, DC ZVA, mremap alias, scan
  regression passed. Both shared-clone variants and private-files still failed.
- At 64 MiB after the fix, Settings still hit watchdog: host PID 141242,
  guest PID 182. Scanout fix did not resolve this cold launch.
- Ten new-kernel swipes: 7/10 changed JPEGs, p50 602.3 ms, max/p95 987.9 ms,
  three two-second timeouts. Filtered ring: 86 frames, encode 5.18/9.73 ms,
  receive 3.65/5.69 ms. Single runs with different widget states do not prove
  improvement. Synthetic suppression regression was fixed; guest experience
  still missed targets.
- Separately tested 256 MiB cache, guest 142273, to examine retranslation costs
  without changing watchdog timeout/cache defaults. Boot window: 45 s,
  14 samples, PSS p50/p95 14,075/15,932 MiB, PSI some avg10 0.04/0.51%,
  process swap 0 MiB. This boot phase is not comparable to 64 MiB idle PSS.
- At 256 MiB, Preferences host PID 145187 displayed General at the 16.2 s
  sample, survived 32.5 s and over one minute; About subsequently displayed
  device information. No Preferences termination in that log. Artifacts:
  `build/performance/settings-render-256/`.
- Host denied reading QEMU tb_flush_count through /proc/PID/mem despite an
  offset from the self-built binary's symbols/disassembly. Host ptrace
  permissions were unchanged. Larger cache correlated with successful launch;
  cache-flush causality was not directly measured.
- Completed **5/5 fresh Settings launches** at 256 MiB, host PIDs 145187,
  146311, 146538, 146804, 147142. Each had 32.5 s observation, General images,
  surviving processes, and no Preferences watchdog in its log. Between trials,
  sent SIGTERM only to read-only Preferences and returned Home. First trial
  also verified General → About. One boot, not five cold boots. CLI defaults
  unchanged.
- Session 142273 used 256 MiB. Tested restart command:
  `idroid-x86 session start --root /home/bit01/idroid-ipad/root --translation-cache-mib 256 --panel-port 27042 --web-port 8080`.
  Use runtime QEMU/kernel/helper paths via IDROID_QEMU_AARCH64, IDROID_IKERNEL,
  and IDROID_EXEC_HELPER as in deployment. Sufficiency of 128/192 MiB untested.
- Cache cost: 20-second repeated-settings sample PSS p50/p95
  18,779.72/18,841.21 MiB, ~21% above the earlier 64 MiB app-launch sample,
  with different time/process mix. Host MemAvailable 9,719 MiB, SwapUsed
  1,829 MiB, PSI avg10 0%. Summed smaps Swap 11,809 MiB can double-count shared
  pages and is not physical swap usage. The plan's ≤10% PSS increase was
  unmet; consider 128/192 MiB before choosing low-memory defaults.
- During an 11.25 s post-fix Settings launch sample, the main thread consumed
  10.56 s CPU and only 0.010 s runqueue waiting, without stack dumps. Evidence
  of CPU-bound behavior in that window, not identification of a function.
- A 150-frame memcpy microbenchmark at 1488×2266 took 0.418 s with CPU max,
  0.400 s with SVE disabled. One run is insufficient evidence; CPU flags
  unchanged.

## Runtime deployment and follow-up guest checks

- Ran `idroid-x86 install-runtime` outside the sandbox. Built/runtime kernel
  checksums matched
  `a7d946e755b2282ee9be35cb598890c7ae8010c0943ab082ac6568eb72444b60`.
- Corrected earlier status: sandbox visibility omitted host processes/sockets
  and reported STOPPED, but outside it session PID 112569 still ran from repo
  builds with 64 MiB cache. Stopped/restarted it for the requested deployment.
- New PID 131453 used runtime-ext4 QEMU/kernel, 64 MiB cache, panel 27042,
  viewer 8080, C++ encoder. GPU disabled because the arm64e bundle was missing.
  Actual argv included the launcher's existing
  `--guest-env CA_DISABLE_ASYNCHRONOUS=1`; retained during measurement, not
  an A/B experiment on that flag.
- Home appeared after ~3 minutes; some widgets were white and wallpaper black.
  One SpringBoard SIG30 stack dump during boot may have delayed it several
  seconds. WidgetRenderer, DockFolderViewService, and WorldClockWidget
  watchdogs appeared; this was not a clean-watchdog boot.
- Measured 60 s boot-to-idle with `scripts/measure_linux_x86.py`, 24 procfs
  samples: PSS p50/p95 16,565.36/16,982.09 MiB, procfs guest swap 0 MiB,
  memory PSI some avg10 0%. Only one frame in that window. Artifacts:
  `build/performance/runtime-verification-idle/`.
- Ten horizontal 350 ms swipes, up to two seconds waiting for JPEG changes,
  cropped to the middle to exclude status bar/dock: 7/10 changes in 93–1,811 ms,
  3/10 timeouts. Images had gray/black areas during animation. This is JPEG
  server response, potentially influenced by prior animation, not input-to-display
  latency or a valid FPS sample.
- Post-swipe panel ring contained 86 frames since boot: encode p50/p95
  5.75/~10 ms, receive 3.95/~9.1 ms. It includes boot/idle; full-ring intervals
  cannot establish scrolling FPS. `/api/metrics` reported pillow because it
  read nonexistent `name`, while `/api/status`/argv confirmed C++. Use status
  to identify the backend at this milestone.
- App-opening images/logs/raw timings/checksums:
  `build/performance/runtime-verification/`.
- **Settings failed one cold launch.** Preferences host PID 135646 / guest
  PID 204 existed from 2.1 s to 22.3 s, absent at 24.4 s. No Settings window
  in images. Log confirmed RunningBoard PID 26 termination with namespace
  0xa/code 0x8badf00d. See Settings.log/Settings.json.
- **Files opened once.** At 6.1 s a white window was animating; at 26.4 s the
  Recents/Shared/Browse toolbar appeared. Touching Recents afterward showed
  selected state and “On My iPad is Empty”; later, complete “No Recents” text
  and recent-document guidance appeared. Host PID 135959 was named **Files**,
  not DocumentsApp, so Files.json's name filter missed it. Cross-checked launchd
  children with ps and screenshots. No Files termination in the check window;
  no file read/write testing or five-launch-per-app matrix completed.
- Seven changed swipes gave JPEG proxy p50/p95 602.7/1,811.1 ms, plus three
  two-second timeouts. Interaction targets unmet; not browser display latency
  or grounds to claim 30/60 FPS.
- A 15-second app-test sample: PSS p50/p95 15,543.95/15,686.23 MiB, PSI 0%,
  guest process swap 0 MiB. A 256-frame ring starting before measurement gave
  encode 4.81/9.41 ms and receive 3.41/5.30 ms; not all frames originated in
  those 15 s. Artifacts: `build/performance/runtime-verification-apps/`.
- Next priority: Preferences cold-launch timeline and swipe-render corruption.
  Metal was untested without the arm64e bundle. No A/B evidence that staging
  fixes accelerated the guest. Retained 64 MiB runtime cache/default CLI
  settings and returned Home after testing.

## Follow-up review at `429e5b4d`

Fixed two bugs with failing tests established first.

- `PanelRuntime.stage` installed a library only when the source existed,
  leaving old destination files. LinuxSession selected the encoder by target
  existence and could load a library no longer packaged. Fixed staging to
  unlink the stale file while preserving existing process mappings.
- `LinuxProcessSampleSource` summed readable data and presented it as a total
  when some process smaps were unreadable. The adapter now returns missing
  PSS/RSS/Swap plus a reason whenever sampling is incomplete.
- Scope: those two modules and their integration tests. Staging still returns
  an entrypoint/optional-encoder tuple. Missing metrics still use
  `PerformanceSample(value=None, missing_reason=...)`. Dependency direction
  unchanged.
- RED: two integration suites, seven tests, four assertions failed for the
  expected bugs. GREEN: 7/7. Encoder test verifies old mappings survive unlink
  and repeated staging works. Procfs test verifies an unreadable process
  cannot produce a falsely low RAM total.
- Review found `MetricSummary` and `SummarizePerformanceRun` in the same file.
  Moved the result type to `domain/value_objects/metric_summary.py`, preserving
  the old import through the use-case module. Strict audit: 34 files, zero
  errors/warnings.
- Linux x86 57/57 passed after both fixes; statistics 2/2 passed after type
  extraction. No diff whitespace errors.
- Not yet deployed or measured in the guest at this milestone. These improve
  staging/measurement reliability; no FPS improvement established. Next:
  verify guest Metal and Settings timeline on actual deployed runtime.
- The earlier build omission of 18 tests was resolved in that HEAD.

## Smoothness improvement plan

See [Linux x86 measurement and optimization plan](LINUX_X86_PERFORMANCE_PLAN.md).
Host measurements at `a7caa90f` plus that worktree: C++ encode median 4.283 ms,
Pillow 16.292 ms. A repeated-code QEMU probe showed 64 MiB cache benefits on
repeated blocks, with ~18.5 MiB more PSS than 16 MiB in one test process.
No guest interaction measurements yet. Session stopped at this milestone;
cache defaults, kernel, runtime, and rootfs unchanged.

**Next milestone:** confirm loaded runtime/encoder, measure Home at 16 MiB,
then independently reproduce Settings and Files opening. Record before/after
measurements for each change here.

## Linux x86 review at `a7caa90f` and then-uncommitted work

- At review time `./scripts/idroid-x86 status` reported **STOPPED**. Rootfs
  `~/idroid-ipad/root` existed but lacked
  `System/Library/Extensions/reims-graphics.bundle`. Guest Metal/app opening
  were not verified in that review.
- Update this document after each deployment milestone with changes, commands,
  results, and unverified areas. Distinguish host and guest results.

### Review findings before fixes

1. **P1: incorrect driver selection can block GPU.** With a temporary directory
   containing this machine's `asahi_icd.json` and `lvp_icd.json`, the
   [ICD selector](../../tools/linux_x86/application/use_cases/select_linux_vulkan_icd_use_case.py#L104)
   selected Asahi by filename and [session](../../tools/linux_x86/linux_session.py#L223)
   forced VK_ICD_FILENAMES to one file. Per-file
   `env -u DISPLAY -u WAYLAND_DISPLAY VK_ICD_FILENAMES="$file" vulkaninfo --summary`
   returned ERROR_INITIALIZATION_FAILED for Asahi and llvmpipe for LVP.
   M15 fallback considered filenames only. Need multi-ICD tests and actual
   device validation before forcing a driver, preserving explicit user choices.
2. **P2: reinstall can terminate the viewer.** In a temporary directory,
   staging a fake three-byte `old` libidroid-panel-encoder.so, then restaging
   without a library source, caused
   [PanelRuntime.stage](../../tools/linux_x86/panel_runtime.py#L32) to return
   encoder=None while keeping the target. [LinuxSession](../../tools/linux_x86/linux_session.py#L248)
   passed that file through --native-encoder; viewer exited 1, “file too short”.
   Need upgrade coverage from native-encoder to Pillow-only packaging.
3. **P2: build omitted 18 tests.** [Step 5](../../scripts/build-linux-x86.sh#L42)
   listed tests manually, omitting 15 lifecycle and three panel-runtime tests.
   Include both suites in builds.

### Host verification

- `PYTHONPATH=. python3 -m unittest $(find tests/host/linux_x86 -name 'test_*.py' | sort)`:
  46/46 passed.
- `ctest --test-dir build/linux-x86_64/platform-tests --output-on-failure`:
  14/14 passed on existing binaries.
- `python3 -m unittest scripts/test_{web_panel,web_panel_bridge,frame_encoder,native_panel_encoder,panel_receive}.py`:
  23/23 outside the sandbox because of socket restrictions. Both Node tests,
  test_web_panel_browser.js and test_web_panel_recovery.js, passed.
- CodingPlan `audit_solid_and_completeness.py --target tools/linux_x86 --strict --fail-on-warn`:
  29 files, zero errors/warnings. No rebuild/guest boot at this point.
- Before committing, inspect `git diff --ignore-space-at-eol --stat` and
  `git status --short`; many files differ only in line endings. The
  docker/idroid_web_panel package and new ICD modules were then untracked.

### Notes preserved from earlier sessions

> Later diagnosis confirmed **Preferences watchdog termination**: RunningBoard
> called `terminate_with_payload(370, 0xa, 0x8badf00d, 0)`. Stacks showed the
> main thread waiting in ulock/libdispatch during UIKit initialization, with
> another thread waiting in BoardServices/UIKitServices IPC. The reason for
> noncompletion was unknown; no app-opening fix was verified. Updated C++ normal
> logging to retain namespace/code instead of only “signal 9”; native/ARM64
> tests and kernel build passed, but that kernel was not yet deployed. See
> [app-watchdog-diagnosis.md](app-watchdog-diagnosis.md). Temporary logging
> settings restored; viewer 8081 displayed Home.

> Follow-up during 06:55–07:02 UTC showed the “0 fault / normal app opening”
> statement below was insufficient to describe the then-current state. The
> viewer initially showed the Apple logo, then Home. Settings and Files spawned
> without windows and were terminated by RunningBoard with signal 9. The
> render/watchdog/cache cause was not yet identified.
>
> Fixed ext4 viewer packaging (Python package, HTML, C++ library), atomic file
> replacement, and a trailing command forcing cache selection back to 16 MiB.
> Secondary viewer 8081, PID 54113, ran from ext4 and reported encoder=cpp.
> Cache default stayed 16 MiB. See
> [panel-runtime-packaging.md](panel-runtime-packaging.md) for tests, images,
> and the recovered staging-test incident. Guest was not restarted in that run.

- **Historical branch:** `port/linux-x86`, branched from `main`.
- **Architecture at that milestone:** arm64 ikernel directly on the Linux
  x86_64 host kernel (Ubuntu 24.04 WSL 2) through patched qemu-aarch64
  user mode, **without an ARM64 VM**, plus a native x86_64 exec-validation-helper
  started before threads and a Waydroid-style
  [idroid-x86 CLI](../../scripts/idroid-x86). Runtime binaries are staged to
  **WSL-native ext4** (`~/.local/share/idroid-x86/runtime/bin`) to avoid
  /mnt/c 9P/DrvFs latency.
- **Code standard:** CodingPlan Clean Architecture/SOLID; strict fail-on-warn
  audit had zero errors/warnings; every commit requires DCO Signed-off-by.
- **Earlier boot result, subject to the corrections above:** iPadOS 27.2.1
  (`iPad14,1` / `24B156`) reached complete Home at 1488×2266, Clock/News/Weather
  widgets, FaceTime, Files, Reminders, Maps, Settings, Safari, full Dock;
  reported zero faults/jetsam thrash. Total PSS 3.68 GiB within the real iPad
  mini 6's 4 GiB budget, down from 11.33 GiB plus 3.8 GiB swap. This does not
  supersede later failure/memory measurements.

---

## 1. Implementation milestones (historical M15-uncommitted snapshot)

Labels such as “uncommitted” and “this commit” below are preserved from the
original milestone log; they describe that snapshot, not current Git status.

| Milestone | Commit | Main changes | Verification at that milestone |
| --- | --- | --- | --- |
| **M1** | `c5e3f59d` | SOLID L0/L1 platform seam (`kernel/platform/**`, 18 files), 14 C++20 host tests (`tests/host/platform/**`) | 14/14 ctest PASS (Clang 23 Windows, GCC 13.3 Linux); SOLID audit 0 errors/warnings |
| **M2** | `e4ba9029` | LinuxArm64UcontextAdapter, tools/linux_x86 orchestrator, 13 Python tests, [build-linux-x86.sh](../../scripts/build-linux-x86.sh) | 13/13 unittest PASS; aarch64-linux-gnu-g++ check PASS |
| **M3** | `9229d1d7` | Connected platform seam to kernel/trap.cpp and commpage.h; fwprep CPU flags -ldar/-nopauth/-nolse2/-softpacga and -ikernel none | Linux x86_64, Linux arm64, Android NDK 30 arm64-v8a 57/57, Go tests PASS |
| **M4** | `f51a1fd8` | Inclusive --syscall-user-dispatch ([patch](../../tools/linux_x86/patches/qemu-10.2-inclusive-syscall-dispatch.patch)); pre-thread exec-validation-service (kernel/exec_validation_*, tools/exec_validation_server.cpp) | [test-exec-validation-service.sh](../../scripts/test-exec-validation-service.sh) PASS, native/translated/proc-validator RED→GREEN |
| **M5** | `9342678b` | Waydroid-style [idroid-x86](../../scripts/idroid-x86), clean-room arm64e Mach-O smoke fixture (SyntheticMachoFixtureWriterAdapter, 17 Python tests) | Live smoke PASS: IDROID_HOST_KERNEL_MACHO_OK pid=100, exit 0 |
| **M6** | `fabc1af6` | [idroid-x86-ikernel](../../scripts/idroid-x86-ikernel), init --ipsw; QEMU plugins/core.c:292 fix using --disable-plugins and -cpu max,pauth=off | iPad14,1/24B156 IPSW installation 1m16s; real /sbin/newfs_apfs 1.225s; launchd → fsck → 20+ daemons |
| **M7** | `87198869` | Two GUI-boot root causes fixed with [process-vm-rw](../../tools/linux_x86/patches/qemu-10.2-process-vm-rw.patch) and [dcz-64](../../tools/linux_x86/patches/qemu-10.2-dcz-64.patch) patches, translated_process_vm_rw_test.c and translated_dcz_blocksize_test.c regressions | Reported ZERO FAULTS across iPadOS 27.2.1; backboardd opened 127.0.0.1:27042, streamed 1488×2266 Home (1,463+ frames) to http://127.0.0.1:8080 |
| **M8** | `ec1fcc50` | Set _COMM_PAGE_MEMORY_SIZE (0x038) to identity::physical_memory_bytes() = 4 GiB; device_memory::effective_pressure_kb; -tb-size 16 (16 MiB TCG cache/process) | DEVICE_MEMORY_PROFILE_OK and smoke PASS; actual RAM 11.33 → 3.15–3.68 GiB, swap 75 MiB |
| **M9** | `ae8b2f4b` | Automatic runtime staging (qemu-aarch64, ikernel, exec-validation-helper, fwprep, web-panel.py) to ~/.local/share/idroid-x86/runtime/bin via install-runtime; fixed proc.cpp level-0 jetsam thrashing by scaling 4 GiB pressure with host availability instead of counting QEMU JIT overhead that set avail_kb=0 and killed containermanagerd_system/blocked apps | All processes ran from /home/bit01/.local/share/idroid-x86/runtime/bin; 0 faults/jetsam thrash; PSS 3.68 GiB across 78 processes; WSL host 11 GiB available |
| **M10** | `fbceaa57` | Linux x86_64 GPU host stack: libreims_vgpu.so 188M (private EGL/libdecor-0 fixes for sdl3-sys), reims-vgpu-compile 14M, [GPU-host](../../gpu/host/gpu-host.cpp) 6.2M with Android guard separated from [display_out.hpp](../../gpu/host/display_out.hpp); [build script](../../scripts/build-linux-gpu-host.sh) | reims-device-direct REIMS_CREATE status=0; gpu-host -v --surface-ram 128: wire 3, region 1024 MiB, listening; llvmpipe Vulkan 1.4.318 |
| **M11** | `3bd6cb1e` | --gpu/--surface-ram in [linux_session.py](../../tools/linux_x86/linux_session.py) and [idroid-x86](../../scripts/idroid-x86): launch/stop GPU-host, wait gpu.sock, forward --gpu to ikernel | Live kernel 378/GPU-host 376, encoder=cpp, connected=true, 0 faults; still needed arm64e reims-graphics.bundle under rootfs /System/Library/Extensions for guest Metal context |
| **M12** | `eeb59ce7` | Lower shed_levels() ondemand_pct ceiling 30% → max 18% in [proc.cpp](../../kernel/proc.cpp); [procmemorypressuretest.cpp](../../tests/host/procmemorypressuretest.cpp) regression | PASS: ondemand_pct=18 budget=0 with 28% RAM free on 4 GiB profile; stopped repeated widget/MercuryPosterExtension jetsam |
| **M13** | `4fbfe072` | Clean scratch/.ikernel-shm in stop() and before start() in [linux_session.py](../../tools/linux_x86/linux_session.py) | Prevented stale shared arena across stop/start; live boot kernel 6496 |
| **M14** | `2137ceb9` | Terminate setsid descendants associated with session --scratch through LinuxSession._terminate_scratch_processes(); remove duplicate stage_native_runtime 0 in _session-run; [test_stop_terminates_setsid_descendants](../../tests/host/linux_x86/integration/test_session_lifecycle.py) | Fixed launchd “BUG IN CLIENT OF LIBPLATFORM: asl fd already initialized” (0x18c3a4268) caused by orphan logd retaining /var/run/syslog; lifecycle 12/12 PASS; 25 s boot 0 crashes, stop left 0 processes/0 syslog sockets |
| **M15** | *(uncommitted at that snapshot)* | Replaced hardcoded lvp_icd.json with SOLID selector: VulkanIcdSelectionResult, VulkanIcdManifestCatalogPort, SelectLinuxVulkanIcdUseCase, FilesystemVulkanIcdManifestCatalogAdapter, wired by [container](../../tools/linux_x86/composition/linux_x86_micro_vm_container.py). Explicit VK_ICD_FILENAMES → NVIDIA → other hardware → LVP. Fixed missing ExecValidationService stub in test_gpu_host_pidfd.py. Rebuilt Linux x86_64/arm64/GPU-host/vulkan-probe/exec-validation-helper on native Ubuntu 24.04 ext4 at /home/bit01/Documents/iDroid | Platform 14/14, Linux Python 46/46, test_gpu_*.py 12/12, smoke pid=100, NVIDIA GPU-host E2E PASS. After Ubuntu reboot: GTX 1660 Ti driver 595.112.07, Vulkan 1.4.329, HARDWARE_TRANSFER_OK 0.129 ms; install-runtime OK; iPad14,1/24B156 init to /home/bit01/idroid-ipad/root in 42s; live GPU session kernel 6747/GPU-host 6745, 77 MiB VRAM through /usr/share/vulkan/icd.d/nvidia_icd.json, viewer connected/cpp. Guest still needed arm64e reims-graphics.bundle at this milestone |
| **M16** | *(uncommitted at that snapshot)* | iPad14,1 CPU wallpaper/app fallback fix, padCacheUUID=a9b5c49dec3a39079f126fb734da05a1: [cache.go](../../tools/fwprep/cache.go) padCPU=true for +[PUIImageOnDiskFormat defaultFormat] (0x1B409055C, PNG instead of ASTC), QuartzCore RGBA8 patches (0x1843BA9B8, 0x1843BA9D4, 0x1846BCAD0, 0x1846BCAEC), WeatherUI (0x204EF2CE0, 0x204EB8A9C, 0x2051E8F9C, 0x2051E9018), export idroid-cpu-apps for pad UUID; [loader.cpp](../../kernel/loader.cpp) needs_cpu_apps(): identity::phone() → identity::ios(); TestPadCPUOverlayIncludesWallpaperAndAppFallbacks in [cache_test.go](../../tools/fwprep/cache_test.go) | RED→GREEN; build-linux-x86.sh platform 14/14, Python 28/28, fwprep/ikernel PASS; fwprep job -root /home/bit01/idroid-ipad/root exported idroid-cpu (6 words), idroid-cpu-apps (7 words); live kernel applied idroid-cpu/idroid-always/idroid-cpu-apps |
| **M17** | *(uncommitted at that snapshot)* | Fixed show-full-ui calling tools/panel.py 127.0.0.1 27042 with invalid arguments (docstring, exit 1). cmd_show_ui() prints http://127.0.0.1:<web.port> and uses xdg-open with DISPLAY/WAYLAND_DISPLAY. Regression test_show_full_ui_opens_web_url_instead_of_invalid_panel_args in test_session_lifecycle.py | Lifecycle 16/16 PASS, RED→GREEN |
| **M18** | `233d7fda` | [Performance plan](LINUX_X86_PERFORMANCE_PLAN.md) P0a/P2/CodingPlan section 4: encoder benchmark Pillow 23.415 ms/C++ 4.698 ms; cache probe 16 MiB ~397 ms/41.9 MiB PSS, 32 MiB ~422 ms/59.4 MiB, 64 MiB repeat passes 9.4–10.0 ms/54.8 MiB. Added panel-runtime/lifecycle/three performance suites to build step 5. Added PerformanceSample/PerformanceSampleSource/SummarizePerformanceRun/LinuxProcessSampleSource, metrics_snapshot()/GET /api/metrics retaining /api/status, [measure_linux_x86.py](../../scripts/measure_linux_x86.py) exporting build/performance/<run>/{samples.jsonl,summary.json}. P2 iPad14,1 A/B, 16/64 MiB, 20 swipes | Build platform 14/14, Python 54/54 PASS; web-panel/bridge 15/15 PASS. 16 MiB: one frame after 150s, no Home, PSS 9,359 MiB/139 processes. 64 MiB: Home, 24 frames over 20s swiping; intervals p50/p95 32.24/3511.83 ms, encode median 8.86 ms, receive median 6.48 ms, PSS 15,547 MiB, swap/PSI 0. Decision: use 64 MiB on 31 GiB RAM host, keep 16 MiB script default for smaller hosts. CPU backboardd rendering remained limited without arm64e bundle for NVIDIA |
| **M19** | `ba3a56c4` | P0b SwiftUI AttributeGraph RCA: QEMU target_mremap() rejected old_size=0 with ENOMEM, causing ikernel vm::share_at failure and mach_vm_remap(copy=FALSE) copy fallback, then “attribute failed to set an initial value” crashes in Preferences/SwiftUI widgets. Added [mremap-zero-alias patch](../../tools/linux_x86/patches/qemu-10.2-mremap-zero-alias.patch), [regression](../../tests/host/linux_x86/translated_mremap_zero_alias_test.c) in [translation runner](../../scripts/test-linux-x86-translation.sh); rebuilt/staged QEMU | RED errno=12 → GREEN TRANSLATED_MREMAP_ZERO_ALIAS_OK; smoke PASS. Live iPadOS 27.2.1/64 MiB: Files rendered Recents/Shared/Browse and accepted touch; AttributeGraph errors 0. Preferences stopped that crash but CPU/QEMU cold launch still exceeded 20s watchdog 0x8badf00d |
| **M20** | `9ab63453` | --battery-ac in [main.cpp](../../kernel/main.cpp), battery::default_ac_charging_report() in [battery.h](../../kernel/battery.h)/[battery.cpp](../../kernel/battery.cpp): 100%, kStatusCharging, plugged=1, present=1, 4200 mV/500 mA/5000 mAh; forwarded by launcher for Linux, leaving Android --battery-socket behavior; [batterytest.cpp](../../tests/host/batterytest.cpp) unit test | batterytest under QEMU PASS; build platform 14/14, Python 54/54 PASS; live log: battery 100%, external power, status 2, 4200 mV, 500 mA, 5000 mAh, 1 cycles |
| **M21** | `d2abcac4` | P1 viewer/P4 45-minute soak acceptance, P0b Preferences two-stack RCA, 64 MiB session kernel 94700; build/performance/p4-soak-45m/ | 45-minute soak PASS: 33,348 frames, AttributeGraph=0, guest_fault=0, PSS 12,334.66 MiB/107 processes versus 15.5 GiB boot, swap/PSI 0. Viewer encode p50/p95 4.69/5.37 ms, receive 3.02/3.54 ms (n=256), no viewer bottleneck; Home battery green 100 and Calendar widget complete. Two Preferences stacks four seconds apart progressed Mach IPC → SwiftUI/UIKit, excluding a fixed deadlock/infinite loop in those samples, but launch exceeded 20s watchdog. Guest GPU awaited arm64e bundle built with macOS/Xcode |
| **M22** | `3e7eaa78` | QEMU optimized for i5-13500: --disable-debug-info --disable-qom-cast-debug --disable-stack-protector --extra-cflags="-O3 -march=native"; reran cache probe/Preferences launch | Binary 36 MB → 8.5 MB. 64 MiB probe passes: 472.6 → 368.9 ms (-22%), 10.0 → 5.3 ms (-47%), 9.4 → 6.7 ms (-29%). Preferences still exceeded 20s watchdog under CPU TCG; watchdog unchanged. Needed arm64e bundle to offload NVIDIA rendering |
| **M23** | *(“this commit” in original snapshot)* | Virtual --gpu-bundle DIR overlay in [path.h](../../kernel/path.h)/[path.cpp](../../kernel/path.cpp)/[main.cpp](../../kernel/main.cpp), mapping /System/Library/Extensions/reims-graphics.bundle outside rootfs without modifying iOS/iPadOS root. Launcher discovers IDROID_GPU_BUNDLE → ~/.local/share/idroid-x86/runtime/reims-graphics.bundle → build/gpu/bundle/reims-graphics.bundle and forwards flag. Unit [pathtest.cpp](../../tests/host/pathtest.cpp), lifecycle integration | pathtest under QEMU PASS (resolve/strip_root, sibling boundary, all ok); build platform 14/14 and Python 55/55 including test_gpu_bundle_directory_is_forwarded_to_ikernel_without_modifying_root PASS; install-runtime/smoke pid=100 PASS |

---

## 2. QEMU 10.2.0 patches and required build/runtime flags

Apply patches from the root of QEMU v10.2.0 checkout
`698104725efad4b29079d857dfdebbd804e34c99`:

1. **[qemu-10.2-inclusive-syscall-dispatch.patch](../../tools/linux_x86/patches/qemu-10.2-inclusive-syscall-dispatch.patch)**
   adds PR_SYS_DISPATCH_INCLUSIVE_ON (2) to PR_SET_SYSCALL_USER_DISPATCH,
   routing only `svc #0x80` in [kGuestLo, guest_hi) through SIGSYS to ikernel.
2. **[qemu-10.2-process-vm-rw.patch](../../tools/linux_x86/patches/qemu-10.2-process-vm-rw.patch)**
   implements TARGET_NR_process_vm_readv/writev in linux-user/syscall.c.
   Original QEMU returned -ENOSYS, making memobj::make_entry zero-fill firehose
   buffers and crashing libdispatch in 19 daemons.
3. **[qemu-10.2-dcz-64.patch](../../tools/linux_x86/patches/qemu-10.2-dcz-64.patch)**
   changes cpu->dcz_blocksize 7 (512 B) → 4 (64 B) in aarch64_max_tcg_initfn,
   target/arm/tcg/cpu64.c, matching arm64e dyld/bzero >=32 KiB dc zva behavior
   and avoiding stack overwrite/SIGSEGV in SpringBoard and eight daemons.
4. **[qemu-10.2-mremap-zero-alias.patch](../../tools/linux_x86/patches/qemu-10.2-mremap-zero-alias.patch)**
   supports shared-mapping aliasing with old_size=0; see M19 regression.
5. **Additional x86 SSSE3 TBL/TBX optimization:**
   [qemu-10.2-tbl-ssse3.patch](../../tools/linux_x86/patches/qemu-10.2-tbl-ssse3.patch)
   accelerates table_len=16 with __SSSE3__. Current build uses -march=native
   on i5-13500. Non-SSSE3/multi-register tables retain the old algorithm.
   Run translated_table_lookup_test.c and the translation suite before deployment.
6. **Required flags in the original baseline:**
   `--target-list=aarch64-linux-user --disable-plugins` avoids the post-fork
   plugins/core.c:292 assertion. `-cpu max,pauth=off -tb-size 16` matches
   fwprep -nopauth, retains SME tpidr2_el0 for pthread_exit, and caps per-process
   TCG JIT at 16 MiB. Later entries explicitly describe 64/256 MiB experiments;
   this historical baseline is not the latest deployed cache selection.

---

## 3. WSL 2 environment and artifacts (`Ubuntu-24.04 x86_64`)

- **Native ext4 runtime**, automatically synchronized/executed by idroid-x86:
  `~/.local/share/idroid-x86/runtime/bin/{qemu-aarch64,ikernel,exec-validation-helper,fwprep,web-panel.py}`.
- **Repository build outputs:**
  `build/host-kernel-tools/qemu-user-build/qemu-aarch64`,
  `build/linux-arm64/ikernel`,
  `build/native-exec-validation/exec-validation-helper`,
  `build/linux-x86_64/fwprep`.
- **iPadOS 27.2.1 rootfs**, iPad14,1/24B156, WSL-native ext4:
  root `/home/bit01/idroid-ipad/root`;
  APFS disk (NXSB) `/home/bit01/idroid-ipad/disks/disk0s1`, sparse 128G;
  Windows source IPSW
  `C:\Users\bit01\Downloads\iPad_Fall_2021_27.2.1_24B156_Restore.ipsw`.

### Quick commands and tests inside `wsl -d Ubuntu-24.04`

```sh
# Native Ubuntu uses /home/bit01/Documents/iDroid; WSL uses this path.
cd /mnt/c/Users/bit01/Documents/Projects/iDroid

# Synchronize new binaries to WSL-native ext4 runtime/bin.
./scripts/idroid-x86 install-runtime

# Build/run C++20, Python, Go, substrate tests, and live Mach-O smoke.
./scripts/build-linux-x86.sh
sh scripts/test-linux-x86-translation.sh ~/.local/share/idroid-x86/runtime/bin/qemu-aarch64
./scripts/idroid-x86 smoke

# Start, inspect, and stop the live iPadOS session.
./scripts/idroid-x86 session start --root /home/bit01/idroid-ipad/root --panel-port 27042 --web-port 8080
./scripts/idroid-x86 status
curl -s http://127.0.0.1:8080/api/status
# Web UI from Windows: http://127.0.0.1:8080
# Native GUI (WSLg): ./scripts/idroid-x86 show-full-ui
./scripts/idroid-x86 session stop
```

---

## 4. Previously identified issues and follow-up work

These priorities are preserved from the earlier handoff; later results above
supersede statements about missing bundles or unverified app opening.

### Priority 1: verify app opening and wallpaper

- Following [watchdog diagnosis](app-watchdog-diagnosis.md), retest Settings and
  Files with namespace/code logging. Compare stacks/IPC before termination and
  confirm touch input plus rendered content.
- The worktree at that point used identity::ios() in needs_cpu_apps() and wrote
  cpuAppsFile for iPad in saveCPUOverlay(). Check actual rootfs overlays and
  wallpaper rendering. The black-background root cause was not established.
- M13/M14 fixed scratch/descendant cleanup. Verify migration state survives reboots.

### Priority 2: verify guest Metal

- M10/M11/M15 had host-side results. Check arm64e reims-graphics.bundle packaging,
  guest context creation, commands reaching GPU-host, and displayed frames.
  Track the ICD-selection issue separately.
- A DMA-BUF Wayland presenter remains later work under the
  [GPU contract](../contracts/gpu.md).
