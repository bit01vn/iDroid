# P3 protocol: server-observed Home trials

Status: protocol draft for review. **Freezing this protocol does not pass the
live P0–P2 gates or authorize a P3 acceptance claim. The P0 host inventory is
now recorded for `b76e22af`; however, a clean build must reproduce the exact
control artifacts before relying on their features. Live execution remains
gated as listed below. This protocol measures identified server frames and
action delivery for Home page changes. It does not measure contact-to-glass,
browser presentation, physical touch, or near-native responsiveness.

## Scope and claim

The first cohort is iPad14,1 on native Ubuntu, with the NVIDIA renderer, C++
panel encoder, one viewer, and the panel's current resolution and refresh. The
workload is Home page A → B and B → A, using normalized 600 ms drags at y=0.81
(x=0.82 → 0.18, then reverse). Each trial must start from a verified matching
page and end with two distinct identified frames matching the expected page.
Other scenes, viewers, operating systems, browsers, renderers and refresh rates
are separate cohorts; no pooled results.

Report only server-observed measures: action dispatch and completion, time to
first changed identified frame, and time to confirmed expected scene. Keep
transport, direction, process class and boot separate. A missing presentation
timestamp is `unknown`, never zero or inferred from an HTTP/JPEG timestamp.

## Manifest

Write one immutable `manifest.json` before each run. Include these fields; use
`unknown` plus a reason where a field cannot be observed.

```json
{
  "schema_version": 1,
  "run_id": "unique id",
  "cohort": "native-ubuntu-ipad14,1-server-home",
  "started_utc": "RFC3339 UTC",
  "git": {
    "head": "full SHA",
    "dirty": true,
    "diff_sha256": "hash or null",
    "untracked_paths": [],
    "untracked_fixture_hashes": {}
  },
  "runtime": {
    "session_id": "opaque id",
    "boot_id": "host boot id",
    "data_snapshot_id": "opaque matched snapshot id",
    "qemu_path": "absolute path",
    "qemu_sha256": "hash",
    "ikernel_path": "absolute path",
    "ikernel_sha256": "hash",
    "panel_path": "absolute path",
    "panel_sha256": "hash",
    "argv": [],
    "pids_and_executable_paths": {},
    "tb_size_mib": 128,
    "shared_tb": false,
    "aslr": "enabled"
  },
  "host": {
    "os_kernel": "",
    "cpu_model": "",
    "logical_cpus": 0,
    "affinity": "",
    "governor": "",
    "temperature_c": null,
    "memory_gib": 0,
    "gpu": "",
    "gpu_driver": "",
    "gpu_icd": ""
  },
  "display": {
    "viewer": "web",
    "resolution": "",
    "refresh_hz": null,
    "panel_stream_id": "",
    "encoder": "",
    "jpeg_quality": null,
    "browser_and_version": "unknown",
    "browser_presentation_clock": "unknown"
  },
  "guest": {
    "device": "iPad14,1",
    "firmware_build": "24B156",
    "orientation": "",
    "locale": "",
    "scene_fixture_set": "",
    "scene_fixture_hashes": {}
  },
  "control": {
    "transport": "websocket or http",
    "gesture": {"x0": 0.82, "y0": 0.81, "x1": 0.18, "y1": 0.81,
                "duration_ms": 600},
    "observation_deadline_ms": 8000,
    "readiness_rule": "matching scene and layout plus 30 s stable CPU"
  },
  "clock": {
    "trial_clock": "CLOCK_MONOTONIC",
    "clock_origin_and_calibration": "",
    "uncertainty_ms": null
  }
}
```

`git.diff_sha256` covers tracked changes; untracked artifacts must be listed
and hashed individually. Record the actual executable paths, hashes and full
arguments from the running processes, not just intended build paths. Do not
restart an existing session merely to inventory it. Use an isolated session
and matched Data snapshot for a live pair; do not reset or alter the user's
Data. Any config difference between A and B must be named as the single
independent variable. All other manifest fields must match within a boot pair.

## Readiness and trial state

Before any input, record session and process identity, panel stream ID, frame
revision, resolution, orientation, renderer and encoder. Require the matching
Home page fixture with stable classification margin and 30 seconds of stable
CPU after migration/widgets settle. Reject an unready trial before dispatch;
record the rejection. Start frame observation before input dispatch.

Use this state sequence:

`prepare → armed → sent → observed → confirmed → recorded`

Record a terminal result for every attempt, including rejected readiness,
action failure, unknown scene, timeout, cancellation, lost release, wrong
destination, recovery failure and process exit. One monotonic 8-second budget
covers action and observation. On timeout or uncertain delivery, do not resend
the gesture and do not begin another trial until input is known stopped. Persist
the result before bounded recovery. If stop/cancel cannot be confirmed, stop
the run. Count recovery as a separate event, not a successful trial.

Confirmation requires: successful action completion; a frame published after
dispatch; the same stream ID; two distinct increasing revisions; and expected
scene classification on both. Record the first matching revision/time and the
second confirmation revision/time separately. Repeated reads of one revision
do not count. Direction is an explicit stratum. Use the exact same gesture,
fixtures, threshold, image crop and classifier version for all compared runs.

## Trial record and artifacts

Create `build/performance/p3-home-<run_id>/` (ignored/local evidence) with:

- `manifest.json`: frozen configuration above.
- `trials.jsonl`: one line per attempt, including rejected/unready attempts.
- `events.jsonl`: raw events with source, clock, timestamp, connection, stream,
  frame revision, trial ID, correlation method and uncertainty.
- `samples.jsonl`: frame and process samples with explicit units and missing
  reasons; never substitute zero for a missing sample.
- `coverage.json`: collection window, sequence ranges, ring-loss/reset evidence,
  poll failures and unknown coverage.
- `summary.json`: attempts, terminal outcomes, failure rate and per-cohort,
  per-direction percentiles/counts.
- `references.json`: fixture names, hashes, locale/layout, crop, classifier
  version and frozen thresholds.

Each `trials.jsonl` record has at least:

```json
{
  "trial_id": "unique id",
  "boot_pair": 1,
  "order_index": 1,
  "variant": "A or B",
  "scenario": "home-a-to-b",
  "direction": "a-to-b",
  "transport": "websocket",
  "state": "recorded",
  "outcome": "confirmed or explicit failure class",
  "start_scene": "home-a",
  "target_scene": "home-b",
  "process_identity_before": {},
  "process_identity_after": {},
  "dispatch_ns": null,
  "action_completion_ns": null,
  "action_success": true,
  "first_changed_frame_ns": null,
  "first_changed_revision": null,
  "confirmed_ns": null,
  "confirmed_revision": null,
  "stream_id": "",
  "observation_deadline_ns": null,
  "recovery": {"attempted": false, "outcome": "not-needed"},
  "failure_reason": null
}
```

Use nullable timestamps when an event did not occur. `first_changed_frame_ns`
means first server publication after dispatch that differs from the starting
scene, not display presentation. Preserve raw evidence so summaries can be
recomputed. Report nearest-rank p50/p95/p99, valid and attempted counts,
failures, per-boot results and 95% paired-boot bootstrap confidence intervals.
Do not calculate latency only from successes without also reporting the total
failure rate.

## Screening and acceptance sizes

1. Screen each scenario, direction and viewer with 20 attempts per variant.
   This is a smoke/repeatability screen only; label it insufficient for
   acceptance.
2. Acceptance requires at least 5 independent boot pairs, alternating AB/BA
   order across pairs, with at least 100 trials per scenario/direction class
   and viewer per variant, and at least 1,000 continuous-motion frame intervals
   per variant for any p99 frame-interval claim. Record seeds, order, rest
   periods and restarts. If a class misses its count, mark it insufficient.
3. Compare only matched pairs with the same workload, readiness, firmware,
   renderer, encoder, refresh, process class, fixture and configuration, except
   the explicitly named variable. Do not mix Home A→B with B→A or process
   resume with new-process launches.

The server-only report can establish repeatability of server-observed Home
changes. It cannot satisfy the plan's display targets. Input-to-visible-motion,
continuous-motion displayed frame intervals, browser presentation, native
Linux-window latency and physical-iPad comparison remain `unknown` until
independent synchronized camera evidence exists. This uncertainty does not
block writing or reviewing this protocol; it blocks any display or near-native
acceptance claim.

## Gate evidence before live P3 execution

| Gate | Current handoff evidence | Cheapest remaining validation |
| --- | --- | --- |
| P0 control identity | The current host inventory and exact artifact/settings record are now available; this removes the former restricted-sandbox visibility blocker. Clean-build reproduction of the exact control artifacts remains open and is required before relying on them. | Rebuild the current ikernel and required QEMU control from identified source/patch inputs in isolated output paths, compare hashes/configuration, and retain any known substrate failures separately. |
| P1a frame identity/scenes | Stream ID, revision and publication timestamp are implemented. Identity tests (3) and recognition tests (5) passed; Home-only live classifications/references exist. Full classifier/fixture coverage, atomicity stress and slow-client testing remain; Settings/Files/switcher fixtures are absent. | Re-run the 3 identity + 5 recognition tests, validate Home A/B held-out fixtures, and run repeat-identical-bytes/reconnect/slow-reader atomicity cases. Scope first P3 to Home only. |
| P1b action/observation | WS ordered input, release ACK, disconnect cancellation and the nine socket tests exist. The latest shared-gesture and journal-integration groups passed 11 and 5 tests respectively. This is still partial P1b evidence; late-action cancellation/recovery and complete observer/benchmark integration must be explicitly closed. | Run transition-inside-POST, reversed-callback, stuck-worker, late-frame, failed-Home and no-worker-on-continuation cases against the current benchmark path. Verify one durable terminal record per attempt and no replay after uncertain delivery; release ACK is the WebSocket completion boundary. |
| P1c usable app lifecycle | Home swipes have been observed, and some historical Files/Settings interactions exist, but this cohort lacks current repeatable Settings/Files/switcher readiness and recovery evidence. | Keep P3 at Home A↔B until each additional scenario has current start/target fixtures, process identity, successful interaction and restore evidence. No need to block Home protocol review. |
| P2a server timeline/coverage | Fixed-window sampling and coverage reports/tests are partial; handoff explicitly says global coverage, stream identity/window boundaries and independent collection are open. | Run a bounded exact-binary smoke with sequence continuity, >256-entry gap and overlap, reset, failed-poll, fixed-window and stalled-resource cases. Report ring loss/coverage as unknown if sequence continuity is not proven. |
| P2b presentation | No synchronized browser/native presentation endpoint or camera evidence; web API and localhost throughput tests are not presentation evidence. | No presentation test is required for this server-only protocol or server-observed Home report. Keep presentation fields `unknown`; synchronized ≥240 fps contact/display capture is required only before display-target or near-native claims. |

The plan can proceed with P3 **protocol design and review** while these live
gates are explicitly open. P3 **live execution** may begin only after P0,
Home-scoped P1a/P1b, and P2a have evidence sufficient to identify the exact
clean-built control and produce reliable server observations. P1c blocks scenarios that
depend on app lifecycle, not Home-only server trials. P2b blocks presentation
claims, not this protocol or server-only statistics.

## Rollback and stop rules

P3 is measurement-only. Do not change guest, renderer, TB sizing, affinity,
ASLR, Data, fixture thresholds or panel quality to improve a result. If a
candidate/control change is needed, stop and return to the unchanged control
before collecting more trials; record hashes and configuration. Preserve run
artifacts, do not overwrite failures, and never replay an uncertain gesture.
If input cancellation is uncertain, stop the cohort. For any future P4 change,
restore the baseline by exact binary/configuration hash, verify the smoke
scenario, then collect ten reproduction trials before reopening the cohort.
