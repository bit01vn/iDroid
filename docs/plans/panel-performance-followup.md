# Panel performance follow-up

The frame receiver currently allocates a full RGBA Pillow image and then a
second RGB image before resizing. A local WSL measurement at 1488×2266 found
20.55 ms for this path and 14.47 ms for direct RGBX decoding. Both paths must
retain the same RGB bytes and JPEG output, including ignored alpha.

The HTTP MJPEG handler also waits indefinitely when a viewer disconnects
while the guest screen is idle. Repeated reloads retain waiting handler threads.

Implementation follows the existing panel separation. A `FrameEncoder` in
`docker/idroid_web_panel/frame_encoder.py` owns image conversion and JPEG output.
`PanelBridge` calls it. The HTTP handler detects closed stream connections
between condition waits and bounds blocked stream writes. No panel wire format
or guest changes are required.

Validation covers idle viewer disconnect, bridge shutdown, exact JPEG equality
with the former encoder across alpha and resizing cases, existing integration
and pointer tests, and a synthetic repeatable WSL encoder benchmark. Live panel
status and screenshots provide a separate deployment check.

## Results on WSL 2

- Idle-disconnect regression failed before the fix and passed afterward.
- 15 panel tests, the encoder compatibility test, and the Node pointer test passed.
- At 1488×2266, 24 synthetic encodes after warm-up measured median full JPEG
  pipeline time of 25.412 ms previously and 16.290 ms with RGBX decoding (35.9%
  reduction). Run `python3 scripts/test_frame_encoder.py --benchmark` to repeat.
  This measures the viewer encoder, not guest rendering or end-to-end input latency.
- Exact JPEG byte equality passed for mixed alpha and dimensions 2×2, 720×11,
  1488×2266, and 721×1.
- Updated the side viewer on loopback 8081, PID 35236. It received live
  1488×2266 frames, and the Home image was visually inspected.
- Opening/closing 20 live MJPEG streams left the viewer at 2 threads before and
  after cleanup. Stream write timeout is 5 seconds; idle disconnect checks run
  every 0.5 seconds.
- Strict CodingPlan audits passed for panel modules, HTTP entrypoint, encoder test
  and bridge test. Compilation and `git diff --check` passed.

The guest session and its existing memory policy were not reloaded. No change
to the status of the unresolved widget AttributeGraph failure is claimed.
