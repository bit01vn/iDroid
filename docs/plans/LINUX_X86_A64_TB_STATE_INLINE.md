# Opt-in AArch64 TB-state getter prototype

This prototype specializes the common AArch64 user-mode case in QEMU's
`helper_lookup_tb_ptr`. It is compile-time opt-in with
`IDROID_A64_TB_STATE_INLINE`; normal builds retain the original callback path.
The patch keeps QEMU's existing LGPL source notice and is not added to the
standard build scripts.

The fast path requires the callback pointer to be exactly
`arm_get_tb_cpu_state`, `AARCH64_STATE` to be set, and `SS_ACTIVE` to be clear.
It copies `env->hflags`, `env->pc`, and `flags2` from the returned ARM flag
state, then applies the same BTI feature check and BTYPE deposit as the
original getter. Any other callback, AArch32 state, or active single-step
state uses the original callback. `cflags`, breakpoint checks, portable TB
handling, and `tb_lookup` remain after the getter selection. An optional
`IDROID_A64_TB_STATE_INLINE_VERIFY` build calls the original getter and
asserts equality of `pc`, `flags`, and `cs_base`.

## Verification performed

Control, inline, and verify variants were built separately from the canonical
QEMU source copy with GCC 13.3, PIE, `-O3 -march=alderlake -mtune=alderlake`,
and the fixed Alder Lake cache parameters. Only the `libuser` compilation of
`accel/tcg/cpu-exec.c` in the opt-in variants used the target context
`COMPILING_PER_TARGET` and `CONFIG_TARGET="aarch64-linux-user-config-target.h"`.
The control object stayed in QEMU's generic compile context. The exact Ninja
commands are in ignored build artifacts under `build/boot90/a64-tbstate-inline/`.

All three variants produced identical successful output for these ARM64
fixtures: indirect dispatch with generated code and MAP_FIXED reuse,
zero-size mremap aliasing, threaded fork plus signals, page-flags BTI split,
MAP_FIXED, fork, NX, and concurrent mprotect. QEMU's `bti-2`, `mte-1`, and
`mte-2` fixtures also passed on `-cpu max`. A separate no-BTI indirect-call
fixture passed on both `-cpu max` and `-cpu cortex-a72` for all three variants.
The BTI and MTE fixtures that require those features return the same
unsupported-feature errors on `cortex-a72` for all variants.

## Bounded microbenchmark

`tests/host/linux_x86/translated_tbstate_inline_microbench.c` calls eight
noinline targets through a volatile function-pointer table for ten million
iterations and checks a checksum. Three alternating control/inline runs on
`-cpu max` measured these guest-side durations:

| Variant | Run 1 | Run 2 | Run 3 | Median |
| --- | ---: | ---: | ---: | ---: |
| Control | 201.70 ms | 199.01 ms | 197.73 ms | 199.01 ms |
| Inline | 140.22 ms | 140.53 ms | 138.16 ms | 140.22 ms |

The median reduction in this narrow loop is 29.5%. This loop result does not
establish a whole-boot speedup. A verify-mode cold boot and a no-verify
control/inline cold pair were completed with the pad-13 refresh and fresh-frame
Home retry protocol. The cold pair did not show a qualifying improvement; see
[`LINUX_X86_A64_TB_STATE_INLINE_RESULTS.md`](LINUX_X86_A64_TB_STATE_INLINE_RESULTS.md).
