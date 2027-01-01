<!-- SPDX-License-Identifier: GPL-3.0-or-later -->

# Linux x86_64 Phase F1.6 — Guest Coverage Profiler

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


**Checkpoint:** Instrumentation and aggregate utilities are implemented; live guest representativeness is **INSUFFICIENT_EVIDENCE**. The profile plugin's 3% overhead screen **FAILS**.
**Tree base:** `d28139a038beb6af4ef1da5168daa2f85506596e`, plus working-tree changes listed below.
**Scope:** Isolated, default-off QEMU linux-user TCG plugin and metadata aggregation. QEMU Y and firmware are unchanged. No Tier-2 production integration was attempted.

## Instrumentation

The external module uses QEMU's plugin API. It does not patch or change the default runtime. Dynamic counters are inserted as inline per-vCPU scoreboard additions at TB and branch instruction entries. When requested with `targets=on`, QEMU inserts an inline stride counter and an equality-conditional callback; the callback reads a BR/BLR/RET source register once per configured sample interval. Default target collection is off. Target table updates and its mutex run only in that conditional callback.

The module inspects AArch64 words in memory during translation to classify branches and apply a screening proxy based on the current F1 lifter's supported opcode patterns. It never writes guest instruction bytes, disassembly, symbols, or firmware content. Eligibility is a proxy and can overstate actual compile coverage when trace context or lifter constraints reject a region.

Each TB translation instance has a unique ID and its own immutable size/classification record. Aggregation sums execution counts per translation instance for instruction estimates and separately combines address hotness. This avoids using one overwritten TB size for multiple versions of the same PC. Process output includes a unique generation ID and vCPU index. QEMU's vCPU index is not presented as a host TID. Output is finalized through a temporary `.partial` file before rename.

Profiler bounds are explicit: 500,000 TB translation records, 4,096 indirect/return site records, 16,384 sampled target rows and 64 QEMU vCPU indices. Metadata records TB-record, target-site, hash-table, register-read, and out-of-range-vCPU drops. The module does not observe QEMU TB invalidation or cache flushes. It cannot reset inherited counters after `fork`; child output is marked `fork_state_isolation=not implemented` and must not be combined as independent process coverage.

## Coverage fields and limitations

- **TB entry/reuse:** Inline count per translated TB instance, weighted hot addresses, reuse distribution and top-1/2/4 entry shares.
- **Branch mix:** Exact inline execution-attempt counters by direct branch, direct call, conditional branch, indirect branch, indirect call and return, per QEMU vCPU index.
- **Targets:** Optional deterministic every-N source-register samples at BR/BLR/RET. This captures the architectural target operand for retained samples, separated by translation site and vCPU. It reports distinct sampled targets and top-1/2/4 shares, including return sites. These shares describe samples only; periodic sampling can alias periodic target patterns. They are not unbiased population estimates or predictor accuracy.
- **Dynamic instruction estimate:** TB entry count multiplied by static TB instruction length. A synchronous fault or interruption that exits within a TB can make this estimate count instructions that did not retire. It is not an exact retired-instruction count.
- **Eligibility:** Static instruction proxy weighted by TB entries. It is not an actual compiled trace success ratio and may include contextual false positives.
- **Unsupported and confidence:** Proxy unsupported share, profiler drop counters, and explicit confidence labels. TB invalidation, invalidated trace reuse, code-cache drop coverage and production Tier-2 side-exit rate remain unknown.
- **Windowing:** One file covers one QEMU process lifetime with a caller label. It does not take monotonic window snapshots or split Home A/Home B phases by itself.

## Synthetic evidence

The firmware-free `arm64_dbt_bench` run demonstrated block and branch counters and optional target sampling. One sample produced 360,588,936 TB entries across 1,496 translated instances; branch counters included 180,559,620 conditional branches, 70,002,692 direct calls, 20,000,045 indirect calls and 90,002,732 returns. The sampled target run observed target values at 25 sites. These are synthetic fixture counts only and are not evidence about iPadOS guest instruction mix.

The firmware-free direct-chain validation **PASSed**. The fixture has an explicit B edge into the first labelled loop TB; the two labelled TB PCs each recorded exactly 9,999 entries using the inline TB counters. Source inspection shows QEMU 10.2 injects plugin TB callbacks at generated TB start (`plugin_gen_tb_start`); the measured known-count loop also verifies that the inline TB entry counter observes linked/chained entries in this plugins-enabled build.

The fork-then-pthread check is firmware-free, bounded to five seconds, and runs with core dumps disabled. It keeps a parent pthread blocked on a pipe across `fork`, then creates and joins a new pthread in the child. The unchanged QEMU Y control passed. The plugins-enabled QEMU reproduced `plugins/core.c:292` assertion failure and child status `0x86`. The diagnostic script returns 2 for this reproduced compatibility failure. Counter reset after fork is not implemented, so even a clean child exit would not make its profile independent.

## Overhead screen

Same plugins-enabled QEMU binary, identical `arm64_dbt_bench` workload, three runs per mode (wall time includes QEMU startup and profile-file finalization):

| Mode | Samples (s) | Median | Delta vs no plugin |
| --- | --- | ---: | ---: |
| No plugin | 1.4570, 1.4729, 1.4545 | 1.4570 s | — |
| Inline TB + branch counters; target collection off | 1.6826, 1.7228, 1.6770 | 1.6826 s | +15.48% |
| Target collection every 16 branches | 1.8693, 1.8900, 1.9069 | 1.8900 s | +29.72% |
| Target collection every 100 branches | 1.7241, 1.7253, 1.7861 | 1.7253 s | +18.41% |

Inline scoreboards materially reduce callback overhead compared with the initial callback-per-TB profiler (+108.5%), and conditional target callbacks avoid target register reads/table locks on unsampled branches. The current instrumentation still misses the required <=3% screen, so it is diagnostic only.

## Live status

No live profile was attempted. The earlier in-sandbox NVIDIA query could not see the device, but an approved out-of-sandbox preflight later confirmed an NVIDIA GTX 1660 Ti and driver `595.112.13`; hardware availability is no longer the blocker. The remaining blockers are the reproduced QEMU plugin fork/thread assertion and instrumentation overhead above 3%. No live guest boot or firmware-derived profile was run.

## Files and reproduction

- `tools/linux_x86/profiling/f1_6_tb_profile.c` — QEMU plugin; no raw instruction output.
- `scripts/build_f1_6_profiler.sh` — strict `-Wall -Wextra -Werror` module build against the plugins-enabled QEMU header.
- `scripts/analyze_f1_6_tb_profile.py` — schema validation and summaries. It rejects malformed/truncated records, negative/bool counters, duplicate IDs, PID/profile mismatch, target sites without corresponding branch records, and target totals greater than exact site executions.
- `scripts/test_analyze_f1_6_tb_profile.py` — ten firmware-free tests for multiple TB versions, target accounting, malformed/truncated/drop and PID-generation cases.
- `build/phase-f1.6/fork-validation/run-2-1798775859163185024/result.json` — fixture counts, assertion result, hashes, commands and monotonic/UTC timestamps from the diagnostic run.
- `tests/host/linux_x86/f1_6_plugin_fixture.c` — clean-room loop and fork/thread fixture.
- `scripts/test_qemu_f1_6_plugin_fixture.py` — bounded plugin-on/off fixture runner with `RLIMIT_CORE=0`.

Configure QEMU in an ignored isolated build directory with plugins enabled, then build the module:

```sh
mkdir -p build/phase-f1.6/qemu-plugin-build
cd build/phase-f1.6/qemu-plugin-build
../../host-kernel-tools/qemu/configure \
  --target-list=aarch64-linux-user --disable-system --disable-docs \
  --disable-tools --disable-guest-agent --disable-werror --disable-rust \
  --disable-slirp --disable-capstone \
  --extra-cflags='-O3 -march=x86-64-v3 -mssse3' \
  --extra-cxxflags='-O3 -march=x86-64-v3 -mssse3'
ninja -j 4 qemu-aarch64
cd ../../..
scripts/build_f1_6_profiler.sh
```

Run short firmware-free captures:

```sh
mkdir -p build/phase-f1.6/profile-smoke
aarch64-linux-gnu-gcc -O2 -static -Wall -Wextra -Werror \
  tests/host/linux_x86/arm64_dbt_bench.c \
  -o build/phase-f1.6/profile-smoke/bench-a64
build/phase-f1.6/qemu-plugin-build/qemu-aarch64 \
  -plugin build/phase-f1.6/f1_6_tb_profile.so,out=build/phase-f1.6/profile-smoke/raw.jsonl,window=synthetic \
  build/phase-f1.6/profile-smoke/bench-a64 1
build/phase-f1.6/qemu-plugin-build/qemu-aarch64 \
  -plugin build/phase-f1.6/f1_6_tb_profile.so,out=build/phase-f1.6/profile-smoke/targets.jsonl,window=targets,targets=on,target_sample=100 \
  build/phase-f1.6/profile-smoke/bench-a64 1
python3 scripts/analyze_f1_6_tb_profile.py build/phase-f1.6/profile-smoke/raw.jsonl.*
python3 -m unittest discover -s scripts -p 'test_analyze_f1_6_tb_profile.py'
python3 scripts/test_qemu_f1_6_plugin_fixture.py
```

The direct-chain check passes. In the current environment the fixture script returns exit code 2 after recording the reproduced plugin fork/thread assertion; that exit code is the diagnostic gate failure, not a profiler build failure.

The direct-chain gate passed. F1.6 is still **INSUFFICIENT_EVIDENCE** because plugin fork/thread compatibility failed, overhead exceeds 3%, sampled branch targets and Tier-2 eligibility are synthetic only, TB invalidation/drop coverage is absent, and live guest capture is blocked.
