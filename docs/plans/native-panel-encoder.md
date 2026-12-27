# Native panel encoder

Move frame resizing and JPEG encoding into an optional C++ shared library.
The Python HTTP service and existing guest session remain the integration points.
Build with the system libjpeg-turbo development package, without firmware input
at build or test time. Keep the current Pillow encoder as the default unless
an explicit native-library path is supplied.

Files and contracts:

- `tools/panel/native_encoder.cpp` exports a bounded RGBA-to-JPEG C ABI and a
  matching release function. It resizes to at most 720 pixels wide using
  bilinear pixel-center sampling, ignores alpha as the existing viewer does,
  and encodes at quality 82. Invalid input returns failure without terminating
  the server. No guest binary or protection changes are involved.
- `docker/idroid_web_panel/native_frame_encoder.py` owns ctypes interop and
  native output lifetime. Writable receive buffers cross without a payload copy.
- `FrameEncoder` selects the native adapter once from
  `IDROID_PANEL_NATIVE_ENCODER`, or continues using Pillow when unset.
- `scripts/build-panel-encoder.sh` produces the host shared library.
- Dedicated tests check pixel content, dimensions, alpha, bounds and benchmark
  repeated full-size frames. Native interpolation can differ from Pillow's
  antialiasing, so exact JPEG identity is required only for the existing path.

Deploy only after measured improvement. Validate the live JPEG and viewer
health after restarting the side viewer. Guest RAM and AttributeGraph fixes
cannot be called deployed without a permitted kernel restart.

## WSL results

Installed Ubuntu `libjpeg-dev` / libjpeg-turbo 2.1.5 development packages.
Build with `sh scripts/build-panel-encoder.sh`. Select the built library using
the viewer's `--native-encoder /absolute/path/libidroid-panel-encoder.so` option.
`/api/status` reports `encoder=cpp` when the selected adapter is native.
No Python package installation or firmware preparation is needed.

The encoder compiles with C++20, O3 and warnings as errors. Stack buffers hold
one output row and 720 horizontal sampling positions. The C ABI validates the
64 MiB input bound and exact size; invalid inputs cannot reach the pixel reads.
Libjpeg errors return through a contained recovery boundary, and the adapter
releases every successful native JPEG buffer in a finally block. Writable RGBA
receive buffers pass through ctypes without another full-payload copy.

- Five native tests passed, including direct invalid C ABI calls, adapter
  selection, ignored alpha, dimensions, and smooth-gradient image comparison.
- Existing 15 panel tests, two receive tests and one JPEG-compatibility test
  passed; both Node pointer/recovery tests passed.
- Strict CodingPlan audits passed for the native source, eight package source
  files and native test. Python compilation and git diff checks passed.
- Synthetic 1488×2266 frames measured 15.439 ms Pillow versus 4.101 ms native
  median, over 24 timed encodes after warm-up.
- An actual panel frame measured 15.517 ms versus 4.422 ms (71.5% reduction).
  Mean per-channel absolute pixel difference versus Pillow was 1.21–1.31 on a
  0–255 scale. Native bilinear sampling is not Pillow's antialiased resize;
  detail can look different. No byte-equivalence claim is made for native output.
- Side viewer 8081 runs PID 37135 with the explicit native CLI option. API
  reports `encoder=cpp`; a live Home frame was visually checked.
- Live `/api/swipe` moved page 1 to page 2 (frame 1→82); browser-style
  `/api/touch` moved back to page 1 (159→168). Screenshots under
  `build/host-kernel-tools/touch-rca-8081-*` record both transitions. This is a
  control correctness check, not an input-to-display latency benchmark.
- Twenty live stream open/close cycles passed on the final process, with three
  viewer threads before and after cleanup. Rebuilds atomically replace the
  library path so an existing process keeps its mapped inode intact.

The iPadOS/kernel session was not restarted. The latest log sample has eight
AttributeGraph precondition failures; RAM 4 GiB and the kernel priority changes
are still not applied to the running guest. Restarting through the current
pointer-authentication-disabled firmware path was not performed.
