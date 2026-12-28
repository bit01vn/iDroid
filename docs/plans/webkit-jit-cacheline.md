# WebKit JIT cache-line coherence investigation

**English** | [Tiếng Việt](webkit-jit-cacheline.vi.md)

## Evidence and root-cause candidate

WebContent first asserts in JSC::JITCode::dfg(), then a replacement process
faults while handling a JavaScript exception with generated JIT frames on its
stack. These are not DNS failures. No assertion or certificate check will be
removed to make the page pass.

The existing kernel commpage advertises Cache64 and a 64-byte cache-line field.
The selected QEMU user-mode max CPU instead has CTR_EL0=0x80038003: 32-byte I/D
lines. Its IC IVAU helper invalidates exactly the emulated line. A fresh original
test with separate shared RW and RX mappings, generated functions at RX+32,
and 64-byte-stride instruction maintenance returns stale code on round two.
The runtime-stride RX control succeeds. This reproduces a concrete substrate
mismatch; linkage to the real Safari crash still requires the guest comparison.

An earlier RW-alias-only flush experiment also failed, but is a different alias
limitation and is not the proposed fix. Do not conflate it with this RX-address,
64-byte-stride regression.

## Blueprint, boundaries and tests

Dependency: firmware cache-maintenance request → ARM IC IVAU semantics → QEMU
translation invalidation. Fix the L0 virtual CPU geometry rather than disabling
JavaScript optimization or adding a browser/vendor switch in ikernel.

| File | Responsibility |
| --- | --- |
| tests/host/linux_x86/translated_jit_cacheline_test.c | Original generated-code regression, shared-file and mremap aliases, runtime-stride control |
| tools/linux_x86/patches/qemu-10.2-cacheline-64.patch | Align user-mode max CTR I/D geometry with the existing commpage contract |
| scripts/test-linux-x86-translation.sh | Build/run the new regression beside existing substrate tests |
| docs/plans/linux-x86-host-kernel.md | Apply order and expected CPU/cache contract |

No new class or cross-layer API is needed. The patch follows dcz-64 and changes
only user-mode max's I/D line geometry. Keep the existing translation-cache
selection and guest resolution for the matched live test. Preserve unrelated
dirty files in the QEMU build checkout.

RED: compile with warnings as errors; demonstrate stale RX+32 code before the
patch, with runtime-stride controls passing. GREEN: repeat both backing modes
and multiple function offsets/rounds after rebuilding. Regression: existing
DC ZVA, indirect dispatch/invalidation, mremap alias and guest network smoke;
run the full translation suite while identifying its already known failures.
Then run the real guest, load Google repeatedly, observe new WebContent faults
and assert counts, and retain a working simple page/network control. Record
actual coverage and any other failures; no blanket stability claim from one run.

The C/patch files need compiler/runtime/patch-application checks. The CodingPlan
auditor does not support .c or .patch; a zero-file scan is not a successful audit.
All evidence binaries, cache metadata and screenshots stay ignored in build/.

Behavior references, read for interface understanding only; no Apple code is
copied into the implementation:
[ARM64 cache maintenance in WebKit](https://github.com/WebKit/WebKit/blob/main/Source/JavaScriptCore/assembler/ARM64Assembler.h),
[Darwin cache-control implementation](https://github.com/apple-oss-distributions/libplatform/blob/main/src/cachecontrol/arm64/cache.s).

## Observed result

The fixed-stride regression was RED on both backing modes and both runtime
controls passed. After the patch all four passed with I=D=64. Mach-O/network
smokes and 123 Linux Python tests passed; three known unrelated translation-suite
failures remain. The fixed guest was booted and its actual binary hash verified.
No new WebContent fault/assert/termination was logged over the observed Safari
window, but Google is showing CAPTCHA, so normal Google content/reload acceptance
is pending a human completing the challenge. Do not claim full site stability.
