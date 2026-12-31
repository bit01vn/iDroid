# AArch64 TB-state getter prototype results

This records the bounded validation of the default-off prototype described in
[`LINUX_X86_A64_TB_STATE_INLINE.md`](LINUX_X86_A64_TB_STATE_INLINE.md). It does
not establish a whole-boot improvement.

## Build identity

The three QEMU binaries were built from the same clean experiment source copy
at `build/boot90/a64-tbstate-inline/source`, based on the canonical
`build/boot90/pageflags-proto/source`. The source was read-only for the cold
runs. GCC 13.3.0, PIE, `-O3 -march=alderlake -mtune=alderlake`, and identical
fixed Alder Lake cache parameters were used. The control `cpu-exec.c` compile
was generic; only the inline and verify variants compiled that translation
unit in QEMU's AArch64 per-target context. The exact Ninja commands and hashes
are in ignored artifact `build/boot90/a64-tbstate-inline/ninja-command-manifest.txt`.

| Variant | QEMU SHA-256 | Getter mode |
| --- | --- | --- |
| control | `8f98628fd49f5aa1ffb1cd6d5031d43d1a37ddfd83203e0077e039e12393bc1c` | callback |
| inline | `871fb9c25838fe3543d2997a88bf47850f834c3a650c4af2e42868bee4bfa178` | opt-in fast path |
| verify | `d2a235b643f1267087f8c27caa5846d064e093e88ca3f2268b0b34e78b207504` | fast path plus reference comparison |

All builds used the same source and runtime configuration. The pageflags cache
option was off. The candidate remains opt-in; no standard build or product
binary was changed.

## Fixture results

Control, inline, and verify produced identical successful results for the
translated indirect dispatch, mremap alias, threaded fork/signal, and
page-flags cache stress fixtures. QEMU's `bti-2`, `mte-1`, and `mte-2` tests
passed on `-cpu max`; a no-BTI indirect-call fixture passed on both `max` and
`cortex-a72`. Feature-requiring BTI/MTE tests produced the same unsupported
feature errors on `cortex-a72` for each variant. The verify mode completed its
eligible-path reference comparisons without assertion failures.

## Cold-run protocol and results

The verify diagnostic run and the performance pair used separate fresh
pad-13 registry refreshes, read-only source, the same Home fresh-frame retry
protocol (`--home-retry-fresh-frame`), and matching 16 GiB memory / 16 CPU
limits. Each cold boot had a 180-second observation limit and a 30-second soak
after B confirmation. The runs used native GPU with 128 MiB TB/surface limits;
TCG diagnostics and boot profiling were disabled. A/B are the harness's
confirmed Home milestones; they are not claims of user acceptance. All three
runs had zero panel poll errors and completed soak.

| Run | A | B | B upper bound | First connected | First frame |
| --- | ---: | ---: | ---: | ---: | ---: |
| Verify diagnostic | 100.998 s | 114.003 s | 114.786 s | 11.794 s | 18.825 s |
| Control | 97.081 s | 110.039 s | 110.770 s | 11.797 s | 21.846 s |
| Inline | 99.203 s | 111.792 s | 112.023 s | 11.820 s | 19.852 s |

Inline A was 2.18% slower than control, inside the observed run-to-run
variation and below the 3% threshold used to trigger a repeat. No reverse-order
or extra cold runs were made. The inline variant did not reach the 90-second
goal. The bounded indirect-call microbenchmark's 29.5% median reduction is
local to that loop and did not translate into a demonstrated boot improvement.

The verify run is diagnostic because its checks call the original getter for
comparison. The inline run's live SpringBoard host process was confirmed to
execute the inline QEMU SHA above. The control executable was launched from its
matching build path and its build SHA is listed above; no live `/proc` capture
was retained for that process.

## Cleanup and disposition

For each successful run, the registry refresh was verified, source hashes
remained unchanged, the stop and collector commands exited successfully, and
the transient systemd run scope was inactive after cleanup. Run outputs,
firmware-derived runtime data, generated binaries, and build artifacts remain
outside Git under `/tmp` or ignored `build/` paths.

The prototype stays default-off. These results do not justify another getter
optimization or a production-path change. Further boot-hotpath work should
wait for a separate normal-mode measurement of TCG translation-buffer capacity
flushes under the same boot workload.
