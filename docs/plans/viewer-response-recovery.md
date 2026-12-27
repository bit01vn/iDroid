# Viewer response and recovery

Current receive builds a growing bytearray then copies the entire frame into
bytes. Use a preallocated bytearray and recv_into to keep the frame receive
allocation near one payload. Test with a 4 MiB fragmented socket transfer,
exact payload equality, truncated EOF, and a traced peak allocation budget.

The browser does not reconnect MJPEG on image errors, ignores HTTP control
failures, and allows status requests to wait indefinitely. Add bounded fetches,
image-error retry with bounded exponential delay and cache-busting URLs, and
prevent the status overlay from intercepting pointer input. An image recovery
state must survive successful API polls until the image loads. Failed controls
must clear stale queued gestures and attempt a contact cancellation. Keep all
guest and kernel behavior unchanged.

Tests exercise the browser event logic with a controlled clock and HTTP mocks,
plus the existing loopback panel and pointer regressions. Accept stream query
parameters at the HTTP routing layer. Deploy only the side viewer 8081 and
confirm live frame decoding and idle-stream cleanup on WSL.

## Verified results

- Before receive-buffer changes the 4 MiB test failed with peak traced
  allocation 8,904,892 bytes. Afterward it passed at 4,195,537 bytes. This is
  allocation in the frame receive step, not whole-session memory usage.
- The recovery test failed first because there was no image-error handler.
  It now covers one retry timer, retry URL, successful API polls during an
  image failure, successful image reload, HTTP control failures, cancellation
  and dropping obsolete queued gestures. HTTP deadlines also cover JSON reads.
- Fifteen panel Python tests, two receive tests, the JPEG compatibility test,
  and both Node browser tests passed. Strict audits of the package, HTTP
  entrypoint and new tests passed with zero errors or warnings.
- Side viewer 8081 updated to PID 36051. Live screenshot shows Home with
  1488×2266 source dimensions. Twenty stream open/close cycles kept its thread
  count at 3. The original viewer 8080 and guest kernel were not restarted.
- Twenty Windows localhost API requests measured median 2.26 ms and p95
  3.77 ms. These timings do not measure guest input-to-display response.

At the initial sample WSL had 3,836 MiB available RAM, 4,032 MiB swap in use,
and memory PSI full avg60 0.03%. Large resident/swap usage alone does not
establish the cause of present interaction latency. The guest's white widget
placeholders remain visible; the viewer changes do not establish a fix for
AttributeGraph or missing content rendered inside the guest. Existing browser
tabs need a reload to run the updated JavaScript.
