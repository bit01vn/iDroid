<!-- SPDX-License-Identifier: GPL-3.0-or-later -->

# Phase F correctness checkpoint

Base `d28139a0`, `linux_amd64`; changes below are an uncommitted working tree.
The existing F1.1–F1.5 PASS statements describe their original fixture set.
The later review found three additional failures. These affect the standalone
lifter, not private QEMU Y or a live guest: no runtime integration was added.

## Reproduced defects and fixes

The correctness agent ran new assertions against the original implementation
before editing it. The lead repeated the three red regressions using the original
implementation and a compatible header with the new field appended; architectural
assertions fail before inspecting that field. Local evidence is in
`build/phase-f-session/red/results.json`. BLR X30 failed the expected target `0x3000`; MOV X0,XZR
returned SP rather than zero; modified-LR RET continued at the predicted caller
continuation, changing x0 to 1 rather than exiting at actual LR `0x2004`.

| Defect | Corrected behavior | Regression |
| --- | --- | --- |
| BLR X30 target clobbered by LR write | Read target before x30=PC+4 | Verify target PC and updated LR |
| Register 31 treated uniformly as SP | Operand-specific SP/XZR reads and discarded XZR writes | MOV/MOVZ/MOVK, ADD/SUB immediate vs shifted register, EOR, MADD, CMP, CBZ, loads/stores |
| Statically inlined RET ignored changed LR | Compare actual x30 to prediction; mismatch exits with actual PC | Changed LR preserves registers and selects actual continuation |
| Cold exits relied on compile-time metadata | Terminal RET/BR/BLR write actual `pc` and runtime `trace_exit` | Terminal/indirect/cold-path tests and differential dispatcher |
| Unpredictable pair operand overlap | Reject writeback base overlap and duplicate LDP destinations | Explicit compile rejection |

`TraceCompileResult.exit_reason` describes compilation, not the path taken.
`GuestState.trace_exit` is runtime metadata. Consumers must honor actual `pc`
and runtime exit before any legacy prediction heuristic. Matching inlined
returns continue in the trace. The structure and emitter are experimental test
interfaces, not a QEMU ABI. Code remains RW during emission and RX at execution;
no production path, launcher, guest firmware, or QEMU Y binary was changed.

## Verification and limits

Strict GCC and Clang unit binaries pass. GCC AddressSanitizer and UBSan pass
with `ASAN_OPTIONS=detect_leaks=0`; this environment cannot establish leak-check
success. The differential suite expanded beyond the original 11 fixtures to
cover the three failures and nested calls. It compares terminal state rather
than arbitrary asynchronous signal boundaries. See the final handoff for the
current exact fixture count and run result.

The oracle trampoline owns x16/x17, so those registers are excluded from its
comparison. Process-specific code/return/stack pointers are mapped to documented
synthetic addresses before comparison; unrelated integer values are not dropped.
Stack effects are compared after pointer normalization. Runtime exit metadata is
not an AArch64 register and has no QEMU counterpart; the unit tests verify it.
Full NZCV, FP/SIMD, atomics, faults/signals, protected mappings, asynchronous
invalidation and arbitrary guest memory are not established by this fixture set.
The PoC's Z-only state is insufficient for F2. Unsupported semantics must be
rejected rather than treated as architectural coverage.

## Rebenchmark after guards

Five interleaved single-process runs, GCC `-O2`, no sanitizers, on the i5-13500.
Original source was exported from HEAD into ignored `build/phase-f-session/before`.
Both old and new lifters were executed in each iteration. The old source is
retained solely for comparison; its correctness defects remain known.
QEMU Y SHA-256:
`fc15fabd587d2c9a62f6048c7683cc5187a2c05fdb089add73a8d9238477f080`.
These runs are outside the boot resource scope and contain no live guest.

| Runner | int_direct median s | calls median s | indirect median s |
| --- | ---: | ---: | ---: |
| Native x86_64 | 0.060991 | 0.036132 | 0.020595 |
| QEMU Y | 0.086249 | 0.575576 | 0.396352 |
| Handwritten ceiling | 0.062149 | 0.035912 | 0.029275 |
| Automatic before correction | 0.082282 | 0.084917 | not implemented |
| Automatic after correction | 0.078102 | 0.080963 | separate new experiment |

Corrected automatic calls is `7.109x` over Y. Generated size is `1799 B` vs
`1488 B`; median compile+RX publication is `17.76 us` vs `16.16 us`. In this
final run corrected calls is about 4.66% faster than the old binary, while an
initial five-iteration run measured 3.34% slower (`0.082528` vs `0.079858 s`).
The initial raw report is retained as `f1-benchmark-initial.json`. The final run
adds source hashes and monotonic/UTC provenance; it was not chosen by timing.
The reversal demonstrates noise: neither run proves that guards improve or
regress execution time, or that compilation latency improved. No tail percentile
is claimed. Full samples, min/max/variance, compiler
versions, command/output and binary hashes are local in
`build/phase-f-session/f1-benchmark.json`. The handwritten ceiling and automatic
results cannot be substituted for live eligibility, PIC misses, signal recovery,
or critical-path wall-time savings.

## Reproduction

```sh
mkdir -p build/phase-f-session
gcc -std=c11 -O2 -Wall -Wextra -Werror \
  tests/host/linux_x86/test_a64_trace_lifter.c \
  tests/host/linux_x86/a64_trace_lifter.c -o build/phase-f-session/unit-gcc
build/phase-f-session/unit-gcc
clang -std=c11 -O2 -Wall -Wextra -Werror \
  tests/host/linux_x86/test_a64_trace_lifter.c \
  tests/host/linux_x86/a64_trace_lifter.c -o build/phase-f-session/unit-clang
build/phase-f-session/unit-clang
gcc -O1 -g -Wall -Wextra -Werror -fsanitize=address,undefined \
  -fno-omit-frame-pointer tests/host/linux_x86/test_a64_trace_lifter.c \
  tests/host/linux_x86/a64_trace_lifter.c -o build/phase-f-session/unit-asan
ASAN_OPTIONS=detect_leaks=0 build/phase-f-session/unit-asan
ASAN_OPTIONS=detect_leaks=0 python3 tests/host/linux_x86/test_a64_diff_qemu.py
python3 scripts/bench_tier2_f1.py --iters 5 \
  --out-dir build/phase-f-session/after \
  --json-out build/phase-f-session/f1-benchmark.json
```

To include the old lifter, export its `.c`, `.h` and `_poc.c` from
`git show d28139a0:tests/host/linux_x86/NAME` into a separate directory, compile
with `gcc -O2 -Wall -Wextra -Werror`, and add
`--baseline-lifter /absolute/path/to/old-binary`. Never overwrite the current
source or baseline QEMU executable for this comparison.

## Automatic indirect PIC experiment

The isolated prototype decodes the BLR and ADD/RET target bodies with the lifter.
A generated x86 guard chain compares actual target PCs, tail-dispatches matching
compiled traces with SysV stack alignment intact, and uses a bounds-checked
ADD/RET decoder on misses. Rejected targets preserve the entire input state,
including a nonzero exit tag. It is single-threaded test infrastructure with
process-local fallback context, not a production cache or general interpreter.

The C driver selects the same deterministic target sequence and iteration count
for native, QEMU and automatic variants. QEMU translates the C loop; the automatic
variant runs that driver natively and translates selected branch/target bodies.
Therefore these are **semantic workload measurements**, not the speedup of an
identical complete lifted AArch64 loop. They are also a different fixture from
the original handwritten indirect ceiling; no direct ceiling ratio is claimed.

Final protocol: 1,000,000 iterations, five repeats; native/QEMU/automatic capacities
1/2/4/6 are interleaved within each target/repeat and backend order alternates.
The table fixes capacity at 4, avoiding selection of the fastest capacity after
measurement. Times include compilation and guard rebuilds. Subtracting compile
time is available only as a diagnostic.

| Targets | Native median ms | QEMU Y ms | Auto total ms | QEMU / Auto | Hit share | Fallback calls |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 3.108 | 20.485 | 5.192 | 3.95x | 99.9999% | 1 |
| 2 | 3.051 | 20.571 | 6.318 | 3.26x | 99.9998% | 2 |
| 4 | 3.483 | 20.282 | 9.523 | 2.13x | 99.9996% | 4 |
| 6 | 2.967 | 21.127 | 7.844 | 2.69x | 68.7496% | 312,504 |
| 16 | 5.139 | 21.114 | 5.158 | 4.09x | 25.0006% | 749,994 |

Each row records 1,000,000 BLR exits and 1,000,000 RET exits. Code bytes and
compile cost are in the JSON for all 20 configurations, with cumulative emitted,
resident logical, peak logical and guard/target sizes distinguished. These are
instruction-byte counts, not RSS or mapped-page residency measurements.

**G2 general PIC screen: not passed.** All-hit four-target dispatch misses 3x.
The 16-target result includes about 75% execution in a tiny decoder fallback and
cannot establish compiled-target throughput. Native is faster in all-hit cases.
Raw samples show substantial variation; five short runs do not establish tails,
statistical confidence or guest representativeness. Keep the failed screen as
evidence to redesign dispatch/side exits before considering F2.

A first grouped-backend measurement was superseded because it did not implement
the requested interleaving; a provisional interleaved run lacked full provenance.
Both are retained locally as `grouped-historical.json` and
`interleaved-provisional.json`; neither was selected or removed by speed. The
final `build/phase-f-session/indirect/report.json` includes command order,
UTC/monotonic start/end, compiler versions, source/binary hashes, raw samples,
min/max/variance, checksums and accounting. The final fixture/driver hashes must
match before reusing this table.

```sh
ASAN_OPTIONS=detect_leaks=0 python3 tests/host/linux_x86/test_a64_diff_qemu.py
python3 tests/host/linux_x86/test_indirect_pic_auto.py
python3 tests/host/linux_x86/bench_indirect_pic_auto.py \
  --iters 1000000 --repeats 5 --targets 1,2,4,6,16 --capacities 1,2,4,6 \
  --json-out build/phase-f-session/indirect/report.json
```

The Clang indirect smoke disables only its function-pointer metadata check at
the JIT invocation boundary: generated pages do not carry Clang's function type
preamble. ASan and remaining UBSan checks stay enabled. The differential suite
still excludes oracle scratch x16/x17 and compares terminal state, not recovery
at every intermediate side exit or asynchronous interruption.

The continuation adds a separately measured [fused PIC experiment](LINUX_X86_PHASE_F_PIC_FOLLOWUP.md); earlier benchmark cohorts above remain unchanged.
