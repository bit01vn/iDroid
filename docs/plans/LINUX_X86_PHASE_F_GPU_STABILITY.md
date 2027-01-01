<!-- SPDX-License-Identifier: GPL-3.0-or-later -->

# Linux x86_64 Phase F — GPU Startup and Guest Stability Audit

**Status:** INSUFFICIENT_EVIDENCE for GPU-attributed boot savings; diagnostic design only
**Scope:** Read-only review of Y07/E06 records and current GPU-host source. No runtime or GPU changes.
**Reference artifacts:** `/tmp/ewidgets-eaddwnge/Y07/cold/` and Phase E/E06 records cited below.

## Findings

### Startup timeline and evidence quality

Y07 cold provides these measurements relative to the run's `start_ns`:

| Event | Time | Evidence and limitation |
| --- | ---: | --- |
| Panel connection | 11.746 s | `result.json`; connection polling is not GPU readiness. |
| First render-pipeline log | about 13.20 s | First `newRenderPipelineStateWithDescriptor` log at `17:34:40.807Z`, compared with `start.log` filesystem mtime. This mixes a UTC wall-clock log with a file mtime; use only as an approximate correlation. |
| First panel encode completion | 20.595 s | `metrics.jsonl.summary.json` source publication timestamp; observer first saw it at 21.063 s. This is encode/publication evidence, not input-to-glass. |
| First source frame in E06 | 19.413 s | Separate E06 run, source `CLOCK_MONOTONIC` milestone. It is not a replacement timestamp for Y07. |

Thus the approximate 7.4 s from the first pipeline log to Y07's first encode is an interval between correlated events. It is **not** evidence of 7.4 s of GPU execution, pipeline compilation, or a GPU-caused wait. CPU/guest work, pipeline requests, submission, completion, scanout, relay, encode, and polling can overlap. The panel connection at 11.746 s does not prove that a GPU request was ready then.

The inspected Y07 artifacts do not provide an exact monotonic GPU-host process-start, Vulkan instance/device-ready, first guest GPU request, first queue submission, first completed GPU work, first surface scanout, or viewer-receive timestamp. `--trace-frames` provides an opt-in monotonic display-request ledger, while `--trace` adds command-buffer completion traces and `--trace-pipelines` records pipeline/object information for diagnosis. None supplies the full, consistently clocked startup chain in the captured run. The panel metrics distinguish encode completion, observed polling, and receive/encode durations, but do not identify the earlier GPU stages.

The end-of-session gpu-host aggregate reports `rt-pipeline-creation-ns=8.316 s`, `rt-back-library-ns=7.416 s`, `pipeline-create-waiting-ns=1.973 s`, and `GPU=218.4 ms` across a long run. These are lifetime aggregates, not the first-frame critical path; some sum work across calls/threads. They cannot be subtracted from the boot interval or used to assign the 7.4 s gap to the GPU. The log also records 70 pipeline-create replies over 16 ms and a maximum reply of 78.6 ms, which may justify measurement but do not prove serial stalls blocking the first frame.

### Guest aborts, resource pressure, and health

- Y07 cold `ikernel.log` contains 11 `/usr/libexec/asd` `abort_with_payload` records, all shown as namespace 1024, code `0x1: GS`. The log alone does not establish the originating compatibility defect or whether each abort delayed Home. Historical `c01-procs.jsonl` accounting attributes 8.12 CPU-seconds across 8 PIDs, about 0.8% of F→A CPU. This is a cleanup lead, not a 25-second performance lever. Preserve daemon behavior; do not suppress aborts, disable `asd`, bypass protections, or change watchdogs.
- The same run records 94 jetsam shed lines and reached a reported 15.72 GiB peak/session memory in the Phase F feasibility record. Treat that as guest/resource health evidence under the recorded envelope, not GPU causality. Check each run's resource and service state independently from timing.
- The GPU log ends `quiesced (not clean)`. The collector records successful stop/collector exits, but that is not proof of clean GPU shutdown. Its final sampled session state is `removed_or_unavailable_after_last_sample`; do not upgrade that to a clean-health PASS. No Y07 artifact reviewed here establishes a watchdog baseline comparison or a complete GPU fault/health verdict.
- The run's GPU summary includes `command-buffers-failed-invalid-resource=176`, five decode refusals, and four refused translations. These are aggregate diagnostic counters. Without event timing and expected-fallback semantics, they are neither 176 fatal command failures nor proof that startup was blocked.

### Recoverable-time estimate

**No GPU-specific savings estimate is verified.** The older Phase F feasibility document labels about 1–3 s as a host/GPU startup upper bound, but this audit found no source-clock evidence that makes this a measured recoverable amount. Keep it as an unverified hypothesis only. The interval from first pipeline log to encode completion is not a savings estimate. Any claimed improvement needs paired runs showing the event moved and Home A improved without worsening health. The `asd` CPU accounting is under 1% of F→A CPU and does not support a large boot-time claim.

## Minimum next diagnostic step

Add one **default-off** startup milestone option at the GPU-host source boundary; do not change scheduling, warm caches, pipeline policy, daemon behavior, guest services, or defaults. Emit a compact event record with a shared run identifier and `CLOCK_MONOTONIC` nanoseconds for:

1. gpu-host entry and Vulkan instance/device readiness;
2. first guest GPU request, first pipeline request/return, first queue submit, and first completed work;
3. first surface/present accepted and first completed display request;
4. panel encode completion and viewer receive, using existing monotonic source timestamps where available.

Use a single documented host monotonic clock domain for host stages. For panel/viewer events, confirm they use the same host clock; otherwise record the clock domain and avoid subtracting incomparable values. Capture event pairs without verbose per-command logging. Include stage outcome/error codes and pipeline cache hit/miss where the existing boundary can report them. Validate with the flag off and on for no behavior change and bounded diagnostic overhead before a controlled GPU-capable run. Keep all graphics or signal loss handling unchanged. Use repository GPU patch workflow if an upstream source change becomes necessary.

Then collect repeated cold/warm pairs on the unchanged reference configuration, retaining failed runs and artifacts. Compare source-clock GPU-stage durations against total first-frame and Home A deltas; correlate, do not infer causality from ordering alone. Separately investigate `asd` with permitted abort payload/stack and service launch evidence, then validate any compatibility fix for behavior and resource health before measuring performance.

## Blockers and current environment

The Y07 session is stopped. Initial restricted-sandbox probes could not see
`/dev/dri` or `/dev/nvidia*` and `nvidia-smi` exited 9. This was a sandbox
visibility restriction, not a failed host driver. An approved unrestricted
read-only preflight later found NVIDIA GeForce GTX 1660 Ti, driver `595.112.13`,
with device nodes available and `nvidia-smi` exit 0. Evidence is local in
`build/phase-f-session/gpu-preflight-unrestricted.json`.

No new GPU boot or GPU source modification was performed. The live F1.6 path is
blocked by a separately reproduced QEMU plugin fork/thread assertion and the
profiler's failed overhead screen, not by globally unavailable GPU hardware.
The proposed GPU source milestones remain DESIGN_ONLY and were not validated.

## Sources consulted

- `/tmp/ewidgets-eaddwnge/Y07/cold/result.json`, `metrics.jsonl.summary.json`, `gpu-host.log`, `ikernel.log`, `session-before-stop.json`, `start.log`, and `web-panel.log`.
- `docs/plans/LINUX_X86_PHASE_F_BACKEND_FEASIBILITY.md` (startup timeline, CPU and `asd` accounting).
- `docs/plans/LINUX_X86_PHASE_E_ARCHITECTURE.md` (E06 monotonic startup milestones and first-frame window).
- `gpu/README.md` (GPU-host and frame trace semantics).
- `gpu/host/gpu-host.cpp`, `gpu/host/frame_trace.hpp`, and `tools/linux_x86/domain/boot_cache_warmer.py` (existing opt-in trace and startup boundaries).

**Conclusion:** GPU startup is a secondary diagnostic track. Current evidence supports instrumenting the startup chain with default-off source timestamps, but does not support attributing the 7.4 s pipeline-to-encode interval to GPU work or promising a recoverable time saving.

## Continuation qualification

The historical plugin fork assertion is repaired in the isolated experimental
QEMU build; it is no longer the blocker for that build. The new sampler still
fails the 3% overhead screen and writes only on process exit. No new live boot
or GPU soak was run. See [latest checkpoint](LINUX_X86_HANDOFF.md).
