# Linux x86_64 app responsiveness

Proposed 2026-12-29 against `76aab695` and the [handoff](LINUX_X86_HANDOFF.md).
Start with iPad14,1 on native Ubuntu, GPU rendering and a 60 Hz display. Report
the Linux window and localhost web viewer separately. Keep WSL, other machines
and refresh rates in separate cohorts. These targets have yet to be verified.
The [earlier performance plan](LINUX_X86_PERFORMANCE_PLAN.md) records previous
experiments. Use the phases and acceptance criteria below for new work.

## Experience targets

Compare with a physical iPad of the same generation, OS, content, refresh rate
and swipe path using the same external camera. Document input device differences.
Require both the budgets below and response and launch p95 within 20% of the
reference for each scenario. Without a reference, report only budget compliance.

| Scenario | Measurement | Target |
| --- | --- | --- |
| Touch, Home drag or scroll | Contact to visible movement in the expected region | p50 ≤50 ms, p95 ≤100 ms |
| Continuous motion | Time between distinct displayed frames during drag | p95 ≤20 ms, p99 ≤33.4 ms, none >100 ms |
| Resume a living app | Tap to correct content and successful interaction | p95 ≤500 ms |
| New process after boot settles | Same test with a verified new process | p95 ≤1,500 ms |
| Reliability | All attempted inputs | 100% correct destinations, no lost release, crash, watchdog or hang |

Film contact and display together at ≥240 fps. Record frame numbers and sampling
uncertainty. Cross-check presentation timestamps against video within one camera
frame. Browser decode and requestAnimationFrame are diagnostic only. Account
separately for interaction probe delays. Exclude stationary periods from scrolling
but report duplicate frames and missed refreshes during motion.

## Evidence behind the order of work

- Four swipes took 0.119–1.343 ms to reach the HID queue and 232.6–1,308 ms
  to change the server JPEG. Swap logging had already exhausted its window.
- At 64 and 128 MiB, JPEG p95 was 1,314 and 559.7 ms. Widget readiness differed.
  Neither 20-swipe run saw capacity flushes. Keep the cache setting unchanged.
- SpringBoard main consumed 4.84 CPU seconds over 6.685 seconds including pauses.
  Guest, JIT and host costs remain unresolved. Settings once reopened under a new PID.
- Seven synthetic prehits do not establish memory or UI gains. Recheck both
  shared-clone failures and private-files on the actual binary. Keep shared TB opt-in.

## P1 — Verify each trial

1. Extend the [benchmark](../../scripts/benchmark_linux_x86_ipad.py) using the
   [swipe probe](../../scripts/measure_panel_swipes.py). Capture private references
   for Home A/B, Settings General, Files Recents and the switcher. Fix dimensions,
   locale, icons and data. Mask clocks, moving widgets and the pointer.
2. Calibrate on independent wrong, black and transitional frames. Require two
   fresh matching frames with a clear margin over the runner-up. Label ambiguous
   matches unknown. Record first match and confirmation separately. For static
   scenes with one frame, verify via a predictable interaction. Reject stale reads.
3. Collect before and during blocking HTTP actions. Enforce one monotonic 8 s
   deadline across all I/O. Record Home failures, missing images, wrong destinations
   and timeouts. Restore the start scene or stop. Never replace failed trials.
4. Check executable, PID and start time before and after. Separate resume, new,
   unknown and first launch after boot. Avoid forced kills. Verify interactivity
   by scrolling a fixed distance and returning.
5. Test PID reuse, stale frames, slow HTTP, wrong targets, disconnects, timeouts
   and motion outside the region using synthetic inputs. Require labeled failures,
   zero false positives on negatives and manual agreement on ten trials per scene.

## P2 — Locate the delay

- Inspect each viewer path. Replace the fixed log limit in `kernel/iokit.cpp`
  with a bounded diagnostic window armed after boot, disabled by default and
  automatically closed. Count lost samples. Avoid synchronous render-path I/O.
  Test rearming after 4,096 swaps, overflow and concurrent producers.
- Record source input → HID queued → swap queued → present return → receive →
  encode → send → decode → presentation where available. Mark missing stages.
  Present return confirms only call completion. Preserve event and frame IDs
  and one-to-many relationships. Report timestamp-only matches as estimates.
  Exclude ambiguous matches from causal analysis.
- Use one host monotonic nanosecond clock. Estimate browser offset and drift
  with repeated ping pairs before and after. Above 2 ms uncertainty, compare
  only within each clock domain. Never directly subtract unrelated clocks.
- Store run, trial, scene, viewer, process generation, event, frame, clock,
  timestamp, outcome and missing reason in JSONL under `build/performance/`
  with configuration and reports. Test reordered timestamps, coalescing and loss.
- Compare 20 swipes per path with tracing on and off. Require ≥95% matching
  for the segment under study, zero overflow and ≤5% p50/p95 overhead. Reduce
  instrumentation and repeat if needed. Accept only untraced performance runs.
  Rank stages within the slowest trials instead of adding percentiles. If perf
  is unavailable, use schedstat and windowed TCG counters, leave sysctls alone
  and identify unclassified CPU time.

## P3 — Establish repeatability

1. Capture SHA, diff, running binary hashes, CPU, governor, temperature, GPU,
   driver, renderer, TB size, affinity, ASLR enabled, panel, resolution, image
   quality, refresh and browser. Use one viewer. Wait for migration, matching
   widgets and 30 s stable CPU. Record wait times and reject unready sessions
   before input.
2. Use normalized coordinates and 600 ms drags. Run Home A ↔ B, Home → Settings
   → scroll → Home, Home → Files → scroll → Home and Settings ↔ Files via the
   switcher separately. Add a local static Safari page later. Isolate Internet,
   CAPTCHA and video tests.
3. Screen each configuration with 20 trials per scenario. For acceptance use
   ≥5 independent boot pairs alternating AB/BA, ≥100 trials per class and viewer
   per configuration and ≥1,000 frame intervals for p99. Flag insufficient data.
   Log order, seed, rest periods and restarts.
4. Report nearest-rank p50/p95/p99, counts, failures, timeouts, per-boot results
   and 95% confidence intervals by paired boot bootstrap. Measure whole-tree PSS
   including gpu-host and viewer at idle, load and recovery. Split JIT, file,
   shared and anonymous mappings. Record CPU, swap traffic and memory pressure.
   Pool file size cannot establish resident savings.

## P4 — Run one experiment at a time

| P2 observation | First experiment | Reject on |
| --- | --- | --- |
| Delay before HID | Measure HTTP queuing and move cadence, coalesce pending moves per contact | Reordered down/up, lost multitouch or changed trajectory |
| HID to swap with runnable wait | Compare affinity with default scheduling at fixed cache | Audio glitches, starvation or gains confined to one boot |
| HID to swap with busy CPU | Count lookup, translation and flush reasons per app and SpringBoard, change one correlated parameter | No p95 gain or excessive PSS |
| Slow presentation on both paths | Separate fences, GPU RPC, copy and pacing, bound outstanding frames | Tearing, color errors, lost final frame or fence reordering |
| Web only | Time conversion, resize, JPEG, socket and decode, retain latest pending frame for slow clients | Pixel or quality loss, slower fast clients or leaked threads |
| New launches only | Measure faults, I/O and translation from exec to first frame, test readahead if I/O dominates | Memory pressure or slower resume |

Pursue [shared TB](qemu-shared-translation-cache.md) when repeated cross-process
translation contributes to measured latency. Before live testing verify CPU model
isolation, signal/unwind PC, SMC, fork, threads, flush, corruption and private
fallback. Compare private and experimental binaries from matching sources with
ASLR enabled. Track the three substrate failures independently. Stop on incorrect
results or unresolved safety issues. Viewer work can proceed independently.

## SOLID responsibilities

- **S** — Runner coordinates, classifier identifies scenes, trace collector
  records and offline analysis summarizes. Keep statistics outside ikernel.
- **O** — Describe workloads by scenes, actions and checks. Add frame adapters
  without changing statistics.
- **L** — Run the same contract tests on fake, web and native sources. Represent
  missing presentation time explicitly. JPEG timestamps have different semantics.
- **I** — Separate input, frame, process identity and clock interfaces. Percentiles
  require no sockets or GPU.
- **D** — Inject functions at the CLI. Use fake clocks and replay in tests.
  Reuse the encoder and split modules only for distinct responsibilities.

Follow the [layers](../layers.md), [links](../contracts/links.md) and
[GPU contract](../contracts/gpu.md). Viewers cannot read the arena. Prefer
existing logs. Propose wire changes separately with legacy host tests. Preserve
XNU behavior and Android paths. Follow the [GPU workflow](../../gpu/README.md).

## P5 — Acceptance, rollback and handoff

- Run the two P1 suites below each iteration. For panel changes also run
  `scripts/test_web_panel.py`, `scripts/test_web_panel_bridge.py` and
  `scripts/test_native_panel_encoder.py` with Python. For translator work run
  `sh scripts/test-linux-x86-translation.sh PATH_TO_QEMU` on both binaries
  and report differences. Include precache and shared RX tests when applicable.
  Investigate every new failure.
- Preselect the primary metric. Require ≥10% p95 improvement with a confidence
  interval above zero, ≤5% increases in other p95 metrics and PSS, and no
  functional failures. Add boot pairs for noisy results. Report local gains
  separately from overall experience acceptance.
- Run 30 minutes of audio, switching, scrolling, idle and reconnects. Check
  threads, FDs, post-idle PSS and audiovisual defects. On regression disable
  the experiment, restore A by hash and configuration, rerun smoke and ten
  reproduction trials. Keep evidence for diagnosis.
- Review P1, P2, P3 and each P4 experiment separately. Update the single
  [handoff](LINUX_X86_HANDOFF.md) at each milestone, live run, blocker or rollback.
  Include date, tested SHA, commands, environment, n, results, report paths,
  limitations, decision and next step. Use `git commit -s`. Keep captures,
  traces, firmware and binaries out of Git.

```sh
python3 scripts/test_measure_panel_swipes.py
python3 scripts/test_benchmark_linux_x86_ipad.py
```
