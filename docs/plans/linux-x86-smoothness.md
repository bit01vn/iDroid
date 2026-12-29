# Linux x86_64 app responsiveness

Revised 2026-12-29 against `87640b94` and the [handoff](LINUX_X86_HANDOFF.md).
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

## Execution order after the handoff review

Reviewed at `87640b94`. The [handoff](LINUX_X86_HANDOFF.md) contains historical
results from different binaries. The current worktree also has local changes.
Run P0 before editing the benchmark. Finish P1 before comparing latency, then
P2 before choosing an optimization. P3 freezes the comparison protocol. P4
selects one change from evidence. P5 decides whether to ship it. None of these
live gates has passed in this review.

| Step | Deliverable | Blocking condition |
| --- | --- | --- |
| P0 | Reproducible manifest, clean control and test inventory | Running binary or input path unidentified |
| P1a | Frame identity and scene fixtures | Repeated JPEG reads can satisfy confirmation |
| P1b | Concurrent input and observation with bounded cancellation | Late action can affect next trial |
| P1c | App lifecycle, readiness and recovery tests | New process counted as resume or failed action omitted |
| P2a | Complete server timeline and coverage report | Unreported ring loss or clock mismatch |
| P2b | Separate native and web presentation evidence | No reliable presentation endpoint for a display claim |
| P3 | Matched per-scenario control runs | Different workload, readiness, renderer or process class |
| P4 | One reversible patch and its counterexample test | No measured relationship to slow trials |
| P5 | Paired report, soak and rollback rehearsal | Functional failure or regression outside budget |

### P0 — Freeze the control

1. Record the branch, commit, relevant diff including untracked fixtures, actual
   session state directory and command line. Check running executable paths and
   hashes against staged runtime files. Do not restart an existing session for
   inventory. For live A/B use isolated state and matched Data snapshots, never
   reset the user's Data. Store private evidence under `build/performance/<run>/`.
2. Separate committed and local capabilities. At review, `kernel/iokit.cpp`,
   `kernel/log.h` and `kernel/main.cpp` have local timeline changes absent from
   HEAD. The helper runner and experimental builder also differ, and
   `tests/host/linux_x86/translated_precache_helpers.S` is untracked. Record
   exact inputs before relying on those results. Review and test those changes
   independently of benchmark work. A clean build must reproduce each claimed
   feature before it becomes a prerequisite.
3. Read effective `QEMU_TB_SIZE` and child argv. The session defaults use the
   lower available host/cgroup limit with 16/64/128 MiB tiers at <12, ≥12 and
   ≥24 GiB. Check overrides, shared flags, actual pool mappings, pool reuse and
   GPU selection. Use the private path as control for shared experiments.
   Never enable the failed background cap or disable ASLR for a comparison.
4. Run the checks below. Archive exit status, counts and failures alongside the
   tested revision. Keep known substrate failures visible in a separate column.
   A passing Python suite establishes only tool behavior.

```sh
git status --short
git rev-parse HEAD
./scripts/idroid-x86 status
python3 scripts/test_measure_panel_swipes.py
python3 scripts/test_benchmark_linux_x86_ipad.py
python3 scripts/test_web_panel_bridge.py
python3 scripts/test_web_panel.py
for test_file in \
  tests/host/linux_x86/unit/application/test_summarize_performance_run.py \
  tests/host/linux_x86/unit/domain/test_performance_sample.py \
  tests/host/linux_x86/integration/test_performance_window.py \
  tests/host/linux_x86/integration/infrastructure/test_linux_process_sample_source.py
do
  python3 -m unittest discover -s "$(dirname "$test_file")" -p "$(basename "$test_file")" || exit 1
done
```

### P1a — Identify the actual frame before tuning recognition

- In [PanelBridge](../../docker/idroid_web_panel/panel_bridge.py), reuse the
  guarded publication of JPEG, frame counter and revision. In the
  [HTTP handler](../../docker/web-panel.py), snapshot bytes and metadata in
  one lock acquisition, release before writing. Add optional response headers
  for stream identity, revision and monotonic publication time. Define restart
  and reconnect behavior. No change to the guest link or JPEG payload.
- Keep old clients working. An older server lacking identity can still supply
  diagnostic observations. Mark freshness unknown and exclude it from verified
  two-frame confirmation. Never infer identity by a separate status fetch.
- Test repeated identical bytes with different revisions, duplicate revision,
  reconnect while encoding, HTTP 503 before first frame, restart with a reused
  counter and a slow client. Assert the bytes and metadata always belong together.
- Extract the existing crop, distance and classification logic into pure functions
  shared by both scripts. Version reference sets by resolution, orientation,
  language and layout. Record digests and calibration parameters locally.
  Hold out negative fixtures before selecting thresholds. Freeze thresholds
  across A/B. An English and a Vietnamese UI need separate references.

### P1b — Unify gestures and preserve every attempt

Current `benchmark_linux_x86_ipad.py` posts a 450 ms swipe before polling,
taps Settings at (0.59, 0.75), sleeps 1.5 s after Home and hardcodes
`destination_verified=False`. Its windows are 4 s for Settings and 2.5 s
for swipes. `measure_panel_swipes.py` runs input concurrently for 600 ms
swipes, checks two pages and can wait another 9 s joining a worker. Its
100 ms polling interval cannot resolve 60 Hz motion. Keep legacy reports
readable and assign a new schema version to concurrent measurements.

1. Use a shared gesture descriptor. For Home use x=0.82 → 0.18 at y=0.81
   and reverse, duration 600 ms. Validate the starting scene and dimensions
   before any action. Bind app coordinates to the selected reference set.
2. Model the trial as prepare → armed → sent → observed → confirmed →
   interactive → recorded. Start the observer before dispatch and record
   dispatch and HTTP completion separately. Ignore pre-dispatch frames for
   latency. Require successful action completion before declaring success.
3. A single 8 s monotonic budget covers the action and observation. Use remaining
   time for reads and worker shutdown. An expired or uncertain action ends that
   sequence. Persist the outcome before recovery. Never resend a tap on timeout.
   Recovery has a separate bounded budget and may start only after input has
   stopped. If cancellation cannot be confirmed, stop the run.
4. Test a transition entirely inside the blocking POST, reversed callbacks,
   a worker that never returns, a late frame after timeout and failed Home.
   Assert one result per attempt, no surviving input worker on continuation
   and no contamination of the next trial.

### P1c — Verify the app can be used

| Scenario | Required start | Success evidence | Restore |
| --- | --- | --- | --- |
| Home A → B and B → A | Matching page and layout | Expected page, stable reference margin | Reverse only after confirmation |
| Settings | Verified icon page | Preferences identity, General content, predictable row movement | Reverse scroll and verify Home |
| Files | Verified icon page and controlled local content | Files identity, Recents content and a known local interaction | Return to Recents then Home |
| Switcher | Both apps previously verified | Selected app identity survives and content responds | Verify both states before repeating |
| Safari later | Local static page ready | Known scroll marker moves | Return to top without external network |

Read process identity outside the frame hot path. Include boot identity, PID,
start time and executable. If the process exits between reads or access fails,
record unknown. A changed PID alone cannot establish a cold filesystem cache.
Record dispatch-to-content and dispatch-to-probe-response separately. Use the
latter for interactive acceptance. Keep raw and probe delay fields, never
subtract an assumed animation duration. Count wrong scene, no change, unknown,
timeout, lost input and recovery failure separately.

### P2a — Validate existing measurement infrastructure first

[measure_linux_x86.py](../../scripts/measure_linux_x86.py) polls the panel
during its loop and again at the end. It deduplicates by timestamp and metric.
The panel holds 256 entries, about 4.27 s at 60 publications/s. A full ring
alone cannot prove a loss. Compare successive frame sequences per connection.
Test 300 frames in overlapping batches, a gap larger than the ring, duplicate
timestamps, reset counters, a stalled procfs sample and an end-window sample.
Report missing ranges, reset reason and coverage. Preserve intervals only when
both endpoints lie inside the measured window. Isolate slower resource sampling
if it can stall the frame collector. Measure the collector's own CPU cost.

Join raw trace and HTTP events offline. Use these proposed files per run.

| File | Contents and invariant |
| --- | --- |
| `manifest.json` | Schema, hashes, viewer, hardware, settings, scenario order and clock calibration |
| `trials.jsonl` | One terminal outcome per attempt, start/target, identity before/after, input timestamps, confirmation and recovery |
| `events.jsonl` | Source, clock, timestamp, connection, sequence, trial if known, correlation method and uncertainty |
| `samples.jsonl` | Existing PerformanceSample values and explicit missing reasons, with source and units |
| `summary.json` | Valid and attempted counts, failures, percentiles by class, trace loss, overhead, confidence intervals and decision |

Reuse `PerformanceSampleSource` and `SummarizePerformanceRun`. The existing
summary groups by run, scenario, metric and unit. Keep viewer, process class
and distinct measurement sources separate before grouping. Test nearest-rank
consistency between scripts including empty cohorts. Never substitute zero for
missing times. Show a failure rate beside success-only latency percentiles.

### P2b — Separate presentation evidence from server evidence

First demonstrate a fresh bounded window on the exact instrumented binary.
Verify touch phases including move coverage, clock origins and whether
`queued_ns` belongs to the observed swap. The local trace filters touch phases.
Test missing move samples explicitly. Document which timestamps come from
the host, guest, compositor or browser. Trace native and web separately. For
each path capture one slow and one typical trial with all available stages.
If display feedback is unavailable, retain the verified server result and
leave display acceptance open. Require independent camera validation before
making a near-native claim.

### P3–P5 — Decision record for each change

1. Start with Home A/B in both directions. Once repeatable, add Settings and
   Files separately, then switcher. Do not mix idle, migration, first launch
   and resume. A failure blocks acceptance for that scenario, while independent
   measurements can continue.
2. Predeclare the primary metric, expected affected segment, control hash,
   single variable, adverse case and rollback command or configuration.
   Compare the affected segment on the same slow trials as total latency.
   If the segment improves but total latency does not, check overlapping work
   before attempting another patch.
3. Keep the original control per pair. Revert an unsuccessful experiment before
   starting another. After individual acceptance, retest combined changes
   against the original baseline to catch queue, scheduling and memory effects.
4. Report each phase as pending, passed, failed or blocked with an evidence
   path and the next executable step. Record negative results in the handoff.
   Deliver each change with tests and a signed-off commit. Keep diagnostics
   off by default and verify the normal path after removing instrumentation.

## P1 — Verification checklist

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
