<!-- SPDX-License-Identifier: GPL-3.0-or-later -->

# F1.6 profiler sampling review

This review is based on the checked-in F1.6 plugin and the local QEMU source in
`work/src/reims-vgpu/vendor/qemu`. It proposes a measurement path; it is not
live guest evidence and does not authorize production integration.

## Implemented follow-up qualification

This design review predates the renewal sampler implementation. The current
sampler and isolated QEMU patch were tested on the patched source under
`build/phase-f1.6-fork/qemu-src`. They pass fork-reset/state fixtures, but the
three-run overhead screen still fails at both tested sampling periods. See the
[latest coverage checkpoint](LINUX_X86_PHASE_F_GUEST_COVERAGE.md) for measured
results and limitations; recommendations below are not acceptance evidence.

## Main finding: sample TB entries, do not count every branch

The current plugin emits exact dynamic counts by registering one inline add at
every TB entry and another at each classified branch instruction
(`tools/linux_x86/profiling/f1_6_tb_profile.c:302-369`). QEMU's public API
places TB-entry operations in the TB callback list and instruction operations
in the instruction callback list (`vendor/qemu/plugins/api.c:122-170`). The
TB entry callback runs on direct-chained TB entries in the checked fixture,
but each inline operation is still executed on every event. A conditional
callback saves callback work; it does not remove the unconditional counter
operation used to reach its condition. Keeping exact counters is therefore
incompatible with treating the present +15.48% benchmark result as a <=3%
instrumentation design.

The smallest plugin-only experiment is systematic sampled TB-entry collection:

1. Keep translation-time instruction classification and immutable TB metadata.
2. Replace each per-TB exact execution scoreboard with one per-vCPU sampler
   counter scoreboard shared by every TB.
3. At every TB entry, inline increment the sampler counter. Register a
   conditional TB callback for equality with the configured stride `N`; in
   that callback reset the counter and atomically increment that TB's sampled
   hit count. Use `QEMU_PLUGIN_CB_NO_REGS`.
4. Initialize each vCPU with a reproducible pseudo-random phase in `[0,N)`;
   include the seed/phase, stride, sample count, and vCPU in metadata. Derive
   estimates from inclusion probability `1/N`, and label them estimates. Do
   not serialize estimated values as exact dynamic counts.
5. Keep branch target collection off in this pass. A separate targeted run can
   instrument a bounded set of hot indirect sites discovered by the TB sample.

This retains one inline add per TB entry and adds a condition check there, but
removes all per-branch additions and avoids one execution scoreboard per TB.
The conditional callback runs only once per stride and writes to the sampled
TB record. The measured overhead must decide whether the design meets 3%; the
source alone cannot predict that threshold.

QEMU source confirms the mechanism's boundaries: `plugin_gen_tb_start()`
activates TB plugin instrumentation (`accel/tcg/plugin-gen.c:414-438`),
`plugin_gen_tb_end()` injects the registered operations (`:493-505`), and the
TB entry inline API appends an operation at the entry (`plugins/api.c:122-130`).
The fixture's known-count direct-chain loop is still required after this
change because preserving callback placement is an empirical gate.

## Sampling validity and bounded error

One-in-N systematic samples have exact sample counts, not exact population
counts. A fixed phase can alias periodic execution: a loop whose period is
related to `N` can be consistently included or excluded. Randomizing phase
per vCPU avoids always selecting the same phase across runs, but does not make
one systematic sample IID. Keep a seed in output, repeat with independent
seeds, and report between-seed spread. For a population count `M` and sample
count `s`, the simple expansion `N*s` is an estimator, not a deterministic
bound. Do not claim a binomial confidence interval for a systematic sample.

For address hotness and opcode-class estimates, aggregate sampled hits by TB
translation instance, then weight the sampled instance's static instruction
and branch metadata by `N`. Report the per-vCPU sample count and the number of
distinct sampled TBs. A TB can be translated more than once at one guest PC;
keep translation-instance IDs and do not merge versions before counting.
The existing static classifier remains a screening proxy, not proof that a
full trace compiles. Faults or exits inside a TB can make
`sampled_TB_entries * TB_insns` overcount retired/executed guest instructions;
label the result as a TB-entry-weighted instruction estimate.

Target samples require a separate caveat. The current branch callback resets
the per-site counter when it reaches `target_sample` (`f1_6_tb_profile.c`
`target_observed()` and `tb_translate()`), so sites have independent sampling
phases. A periodic indirect-target stream can still alias. Report observed
sample shares only. For a modest hot-site set, use a profile-seeded random
phase per `(vCPU, site)` or repeat independent seeds; never call sampled
top-target share predictor accuracy.

## Process, thread, fork, and window identity

The plugin's output generation ID and `%p` expansion at finalization protect
against ordinary PID reuse and separate output names, but they do not isolate
child counters. QEMU's user-fork hook explicitly notes that child plugin state
may need reinitialization (`plugins/core.c:816-827`); the current profiler
also records `fork_state_isolation=not implemented`. A child profile can
therefore inherit the parent's pre-fork samples and translation state. It
must not be combined as independent coverage.

For live F1.6, add a QEMU plugin fork lifecycle hook as a separate compatibility
change: quiesce and finalize a parent snapshot before fork; in the child,
assign a new generation ID, clear dynamic sample counters and sampled hit
counts, and start a fresh window while retaining translation metadata only if
the output marks it inherited. Keep the existing fork/thread fixture as a hard
gate. Do not infer clean per-process samples from `getpid()` alone.

`vcpu_index` is not a host TID. If per-thread attribution is needed, capture
`SYS_gettid` in the sampled TB callback and write the pair `(vcpu_index, tid)`
into the sample/output metadata; retain vCPU index as the authoritative
counter identity. The profiler's fixed `MAX_VCPUS=64` is a real bound: any
out-of-range callback must be counted, and profiles with such drops cannot
claim complete coverage.

The current `window=` field is only a caller-supplied label; counters are
process-lifetime and output is written at exit. A live SpringBoard process
that spans the Home A interval needs explicit window boundaries. A low-rate
sampler callback can check monotonic time at sampled TB entries and rotate
window accumulators, recording actual first/last sample timestamps. This gives
sample-bounded boundaries and must report edge uncertainty up to the sampling
interval. A host-controlled start/stop signal is another option, but needs a
signal-safe control path and cannot consume a signal used by the guest. Do not
label an entire long-lived process profile `Home A` without observed window
boundaries.

## Accounting and race checks

- Keep direct-chain validation. QEMU plugin instrumentation does not inherently
  mean a callback at every TB, and future code changes must verify the
  generated entry placement with the exact-count fixture.
- A shared sampler counter must be per-vCPU, never a process-wide counter
  updated concurrently by guest threads. A sample callback may atomically
  increment a TB's sampled total; final serialization must happen after QEMU
  has quiesced callbacks (QEMU's plugin exit path stops CPUs and flushes TBs
  before the atexit callback in `plugins/core.c:775-812`).
- Put sampler drops, untracked vCPUs, callback failures, stride, phase, and
  boundary timestamps in the schema. Any sample/table cap must have an
  explicit drop count; a cap must not silently truncate the hot set.
- Keep exact static translated-TB counts distinct from sampled dynamic TB
  entries. Static translations are not evidence of dynamic execution.
- Measure the no-plugin and sampler runs with the same fixture, QEMU binary,
  CPU placement, and workload; include plugin startup and finalization exactly
  as the existing benchmark does. Repeat before promoting the profiler to a
  live boot.

## Evidence limits

The available +15.48% overhead result, direct-chain fixture pass, and fork
assertion reproduction are synthetic/firmware-free evidence. No live guest
profile has been captured. The local QEMU source is a read-only implementation
reference here; this review changes no QEMU source, firmware, or profiler code.
