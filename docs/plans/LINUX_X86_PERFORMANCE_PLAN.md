# Linux x86_64 performance plan and early measurements

This historical plan covered Home and system apps on native Ubuntu through
the web panel. For new trials use the [responsiveness plan](linux-x86-smoothness.md)
and check the [handoff](LINUX_X86_HANDOFF.md) for implementation status.
The phase numbers and thresholds below belong to the original experiments.
Measure WSL separately. Android and the panel protocol were outside scope.

## Implementation checkpoint

The guest stayed at 1488×2266 by user request. The official beta APK bundle
matched the source lock. With corrected native GPU capability selection the
guest reached Home with wallpaper without requiring a Mac for this test.
Next steps were to repeat after the CPU topology fix, check Settings and Files
on the new kernel and trace touch → queue → render → server frame. Median
RGBA receive and encode took 3.55 and 5.44 ms against a roughly 308 ms JPEG
response proxy. These figures alone cannot justify changing presenter or
image quality. Repeat at least three times and soak before changing defaults.

## SIMD resampling and lifecycle review

In 32 interleaved trials per variant at 1488×2266, JPEG bytes matched.
Median gradient time fell from 4.26 to 3.02 ms and noise from 6.18 to 4.92 ms.
Integer bilinear rounding, guest and viewer sizes and quality 82 stayed fixed.

| File | Responsibility |
| --- | --- |
| `tools/panel/bilinear_row.h` | Resample one RGB row with scalar reference and runtime SSE4.1 selection |
| `tools/panel/native_encoder.cpp` | Prepare maps and invoke resampler while preserving ABI and libjpeg lifetime |
| `tests/host/linux_x86/native_panel_resample_test.cpp` | Compare guarded buffers, odd sizes, edges and weights 0–256 |
| `scripts/test_native_panel_encoder.py` | Compile and run fixture and ABI/JPEG tests |
| `docker/idroid_web_panel/panel_bridge.py` | Publish atomically per connection generation and identify the backend correctly |

The pure row function consumes two RGBA rows, left/right/weight maps, vertical
weight and output width. Write exactly width × 3 bytes, ignore alpha and stay
within RGBA bounds. Fall back to scalar on unsupported CPUs. Measure queue and
encode from RGBA completion through encode start/end on one monotonic clock.
Run unit tests, compile with `-Werror`, audit and stage the viewer on the same
guest. Report browser input-to-glass separately from server stages.

Locale reinitialization and a Settings watchdog invalidated live animation A/B.
Reserve exclusive input, verify each scene and wait for actual readiness with
a documented timeout instead of a fixed three seconds. Collect runnable wait,
QoS and live guest stacks before choosing a kernel optimization.

## 1. Early evidence

One host run at `a7caa90f` plus local edits used existing binaries with the
session stopped. Reproduce from the repository root.

```sh
python3 scripts/test_native_panel_encoder.py --benchmark
python3 scripts/probe_translation_cache.py --cache-mib 16 32 64
```

Across 24 warm encodes at 1488×2266, Pillow median was 16.292 ms and C++
4.283 ms. Avoid counting this saving again on native encoder deployments.
A single Linux process repeated 131,000 ARM64 code blocks.

| Per-process cache | Pass 1 (ms) | Pass 2 (ms) | Pass 3 (ms) | PSS (KiB) |
| --- | ---: | ---: | ---: | ---: |
| 16 MiB | 407.020 | 406.533 | 420.649 | 40,942 |
| 32 MiB | 370.505 | 392.053 | 399.552 | 59,361 |
| 64 MiB | 418.079 | 5.455 | 4.602 | 59,850 |

64 MiB warranted repeat-code tests without clear first-pass gains. Avoid
extrapolating launch time or multiplying PSS differences by guest process
count. The original decision kept 16 MiB pending live data.

[Prior diagnosis](app-watchdog-diagnosis.md) confirmed a Preferences watchdog
and only signal 9 for Files. Translation, IPC and render attribution remained
open. Guest Metal required separate verification beyond host GPU availability.

## 2. Original comparison protocol

1. Record commit, diff, running paths and Build IDs, CPU/GPU, effective cache,
   encoder from `/api/status`, browser and resolution. Fix one viewer, power
   and background load. Separate first migration and preserve Data between runs.
2. Allow Home to settle for 60 s, idle for 60 s, perform 20 equal alternating
   swipes and 20 predictable taps, then open Settings and Files five times each.
   Separate initial and repeat launches. Count all failures and timeouts.
3. Film contact and correct region response together. Document sampling rate
   and error. Mask clock and widgets. Leave display latency missing for
   server-only logs, even with HTTP 200, a PID and JPEG counts.
4. Record moving frame intervals, RGBA receive, encode, MJPEG send, per-process
   CPU, total PSS, swap traffic and memory PSI each second. Split input waiting
   from payload reads. Save metrics only in `build/performance/<run>/` as JSONL.
5. Alternate A/B for ≥3 runs per configuration changing one variable. Report
   per-run median, p95 and n. Repeat the best configuration for 30 minutes.
   Add trials if variability exceeds gains.

| Original scenario | Proposed gate at that time |
| --- | --- |
| Continuous swipe | Display interval p95 ≤33.3 ms, <1% over 100 ms during motion |
| Tap | Visible p95 ≤100 ms with no lost press, release or cancellation |
| Launch | 5/5 interactive windows per app, individual timings and no watchdog |
| 30 minutes | No extra jetsam, restart loop or sustained swapping, matched median PSS growth ≤10% |
| Selection | ≥15% target p95 gain or meet target, ≤5% other interaction regression and unchanged image quality |

## 3. Original phases

| Phase | Experiment and decision |
| --- | --- |
| P0a baseline | Verify 16 MiB and encoder, measure Home and both apps, add 18 missing tests to build step 5. Diagnose boot failures before timing. |
| P0b launch | Verify termination logging Build ID. Trace process creation, IPC, ulock, first window, interaction and exit reason. Follow unanswered requests to their service, reproduce semantics and retain watchdogs. |
| P1 viewer | Test temporary reinstalls with and without encoder. Compare Pillow/C++ on identical inputs and time PanelBridge stages. Move on if native encode is small. Split encode only on backlog, retain one latest pending frame, preserve input and POWER, invalidate stale frames on reconnect. |
| P2 QEMU | Compare 16/32/64 via `--translation-cache-mib` in separate sessions with fixed renderer. Inspect child argv, CPU, PSS and PSI. Choose smallest passing size, stop on pressure or jetsam, revert to 16 on failure. |
| P3 GPU | Test an ICD file without a device, honor explicit settings and verify transfer, arm64e bundle, guest context and submit. Compare matching correct CPU/Metal scenes only. Continue CPU tests if bundle absent. Consider Wayland presenter only for measured transfer costs. |
| P4 regression | Repeat matrix, slow viewer, reconnect, stop/start and soak against P0a. Restore regressed settings and log results before changing defaults. |

## 4. Original CodingPlan design

Inventory existing tools first. CLI constructs adapters and injects them into
use cases that depend on measurement contracts.

| Proposed path | Responsibility |
| --- | --- |
| `tools/linux_x86/domain/value_objects/performance_sample.py` | PerformanceSample stores run, scenario, source, monotonic_ns, metric, value and unit with explicit missing reasons |
| `tools/linux_x86/domain/ports/performance_sample_source.py` | PerformanceSampleSource provides samples for a window |
| `tools/linux_x86/application/use_cases/summarize_performance_run.py` | SummarizePerformanceRun groups by run and scenario for p50, p95, jank and errors |
| `tools/linux_x86/infrastructure/adapters/linux_process_sample_source.py` | LinuxProcessSampleSource reads procfs, checks PID/start time and handles exits |
| `docker/idroid_web_panel/panel_bridge.py`, `docker/web-panel.py` | Optional PanelBridge timings, bounded HTTP metrics and backward-compatible status |
| `scripts/measure_linux_x86.py` | Compose sources and report per run, read-only by default without boot or stop |

Keep clock domains separate. Compare instrumented and plain runs, reducing
sampling and repeating above 5% p95 overhead.

- Unit tests cover empty samples, invalid units, known percentiles, duplicate
  frames, idle separation, timeouts and launch failures.
- Integration uses temporary runtime/state, fake procfs with PID reuse, denied
  reads, older encoders, slow clients, disconnects, multiple ICDs and overrides.
- Run the handoff suites, new regressions and strict CodingPlan audit. Record
  cause, impact, failing reproduction and fixed results.
- For guest acceptance use section 2 and verify XNU behavior before kernel work.
  Synthetic probes alone cannot establish guest acceptance.

Update the handoff after each milestone with version, configuration, commands,
A/B results, retain or revert decision, limitations and next milestone.
