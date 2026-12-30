# Linux x86_64 — review lượt boot Private đầu tiên

Đây là một lượt cold riêng lẻ, chưa chứng minh mục tiêu Home phản hồi trong
30 giây. Artifact cục bộ ở `/tmp/idroid-private-home-trial/cold/`; `/tmp` là
lưu trữ tạm, không phải dữ liệu được đưa vào Git. Các mốc dưới đây dùng cùng
đồng hồ monotonic host, lấy T0 từ `result.json` (`start_ns = 74284897203376`),
sau staging và trước collector/session start. Chưa đo thời gian launcher chuẩn
bị trước T0.

| Sự kiện | Thời gian từ T0 | Nguồn và giới hạn |
| --- | ---: | --- |
| Bắt đầu lệnh session | 0,061 s | `session_start_command_ns` |
| Poll thấy panel kết nối | 12,803 s | Thời điểm bắt đầu poll, không phải timestamp kết nối tại nguồn |
| Encode xong frame 1 | 44,529 s | `recent_frames` của panel, stream và generation 13 |
| Poll thấy frame 1 | 44,964 s | Thời điểm kết thúc poll; `first_frame_s` cũ ghi bắt đầu poll là 44,963 s |
| Encode xong frame 2 | 128,669 s | `recent_frames` cùng stream và generation |
| Poll thấy frame 2 | 129,117 s | Thời điểm kết thúc poll |

Frame đầu được quan sát là logo. Hai ảnh cục bộ `/tmp/private-current.jpg` và
`/tmp/private-after-swipe.jpg` ghi lại Home và kết quả vuốt đã được người kiểm
tra xác nhận. Không có timestamp nguồn gắn với lần đầu Home hợp lệ hoặc frame
phản hồi thứ hai sau động tác, nên không thể suy ra thời gian Home sẵn sàng hay
latency phản hồi từ thời điểm kiểm tra hoặc từ số frame. Lượt này không yêu cầu
Home marker; `home_verification`, `home_appearance_ns` và `home_response_ns`
trong kết quả đều null. Soak mặc định kết thúc thành công sau frame đầu, không
phải là kiểm tra soak sau xác nhận Home.

Trong `ikernel.log`, swap 94 được queue tại 53,765 s và swap 95 tại 128,645 s:
khoảng cách 74,880 s. Các bản ghi swap có `copied=0` và không tự chứng minh
frame đã đến panel. Trong thứ tự log giữa hai swap có 71 sự kiện shed ở mức nhớ
20, bảy lần `asd` abort GS, một Chronod widget watchdog và một lần kết thúc
`WidgetRenderer_Default` với mã `0x8badf00d`. Những dòng này không có timestamp
nguồn; chưa thể xác định nguyên nhân hay thời điểm chính xác trong khoảng trống.

Collector ghi CPU toàn cgroup tăng từ khoảng 459 lên 954 CPU-giây trong khoảng
45–90 s, trung bình gần 11 lõi; bộ nhớ tăng từ 12,97 lên 14,86 GiB. Đây là tổng
của cả scope, không quy cho một tiến trình. `memory.events` không ghi sự kiện
`max` hoặc OOM trong các mẫu đó. Cần đo CPU theo tiến trình và thời điểm sinh,
footprint guest, respawn và chuỗi chờ IPC trước khi chọn tối ưu. Không dùng các
sự kiện đồng thời làm bằng chứng nhân quả.

Bộ kiểm tra liên quan chạy 31 test, một test bị skip. Lượt Private với cache TB
64 MiB đang chạy và chưa có kết quả để so sánh; không suy ra cải thiện từ một
lượt 128 MiB. Các kết luận về tốc độ cần các cặp cold/warm lặp lại và mốc Home
phản hồi theo giao thức trong [kế hoạch](LINUX_X86_BOOT_30S.md).

## Completed 64 MiB experiment

The isolated Private 64 MiB run at `/tmp/idroid-private-home-64/cold` completed with start, stop and collector exits zero. First connection was 12.808 s, first frame encode completed at 45.941 s and frame 2 at 148.926 s from T0. The observer counted 41 frames. Home was visually confirmed in `/tmp/private-64.jpg`, with partially loaded widgets. No precise Home appearance timestamp was recorded.

Against the single 128 MiB trial, frame 2 regressed by approximately 20 s. This single sequential comparison supports retaining 128 MiB as the control. It does not establish a statistical speed difference. No cache size default was changed. Neither run met 30 seconds.

## Private 128 MiB follow-up and host swap correction

The diagnostic run `/tmp/idroid-private-gap-diagnostic` captured SpringBoard and backboardd guest stacks with SIG30. It is excluded from performance comparisons because dumping interrupts execution. SpringBoard main was running in an address range attributed by the authorized local cache image table to libicucore.A.dylib. Backboardd main was in mach_msg2_trap. No exact function name or IPC owner was established. Swap 94 in the original run returned from present in about 10 ms, so its GPU present operation did not itself account for the 75-second interval.

Found and corrected a memory-policy domain mismatch in kernel/proc.cpp. Host-wide used swap was divided by a total scaled to the guest device RAM. Production now passes unscaled host physical RAM for the swap ratio, preserving the guest RAM and available-memory window. A captured host sample had MemTotal 32,613,164 kB and 2,703,764 kB used swap. Against a 4 GiB guest denominator this crosses the 30% policy threshold, while the host ratio is about 8%. This proves the policy calculation problem, without proving it caused the swap gap.

The fixed candidate `/tmp/idroid-memory-timeline-candidate/ikernel` ran without stack signals in `/tmp/idroid-private-memory-fixed/cold`. Frame 1 encoded at 44.480 s and frame 2 at 126.172 s. It produced 938 frames and start/stop/collector exited zero. The largest adjacent queued-swap gap was 72.446 s between swaps 92 and 93. Home A matched the local reference at 127.556 s and was confirmed on another revision at 128.365 s. Saved matching JPEGs were visually checked against the Home layout. These are server template observations with polling gaps, not exact earliest Home readiness or browser presentation.

The observer sent a single 600 ms swipe after confirmation. Page B was not confirmed before session shutdown and the observer ended with observation_interrupted. Therefore no Home-response latency or full UI acceptance is claimed. Frame 2 improved by about 2.5 s against one earlier Private trial, an insufficient sample for a performance claim. The long gap remains and the 30-second target has not been met.

New diagnostics log SwapEnd entry/exit, event release and bounded host/guest memory-policy samples. The standalone template observer has four passing fake-transport tests. The new host swap regression passes under arm64 QEMU, and both candidate builds pass. Full locktest still fails F_SETLK under QEMU. The stale pre-existing 4 GiB threshold assertion was updated to the existing 18% cap. Full Android host testing was unavailable because the configured NDK is absent.

The remaining investigation needs repeated guest stack samples and process CPU attribution across the no-swap interval, with source timestamps linking SpringBoard initialization to its next submission. The available snapshot establishes active ICU-related work at one instant only. It does not justify changing ICU behavior, daemon startup, watchdog timeouts or reporting the cause as resolved.

## Repeated stacks, display discovery correction, and responsive Home

The repeated diagnostic run `/tmp/idroid-private-repeated-stacks` collected per-process and selected per-thread CPU every two seconds, checking PID creation identities, with six requested stack dumps. The CPU windows and raw samples remain local in `cpu-window-summary.json` and `process-cpu.jsonl`. Stack dumping affects execution and these runs are excluded from performance claims.

SpringBoard main thread 165 was in the same type-2 unfair-lock wait at roughly 60 and 80 seconds, on address `0x27578703c` in IOMobileFramebuffer private data. The active worker 2147 at 60 seconds was in CoreServicesStore, with CoreServices/Intents/notification framework callers. At 100 seconds main was active in Swift/AnimationKit, and at 120 seconds in CoreFoundation. These repeated samples supersede the single earlier ICU snapshot as a description of the interval. They do not identify exact redacted internal function names.

| CPU sampling window | SpringBoard main CPU seconds | Additional observation |
| --- | ---: | --- |
| approximately 50–70 s | 2.72 | worker 2147 used 10.69 CPU seconds |
| approximately 70–90 s | 3.78 | main mostly waited |
| approximately 90–110 s | 17.28 | main became CPU active |
| approximately 110–130 s | 16.16 | main remained CPU active |

A follow-up diagnostic `/tmp/idroid-private-owner-diagnostic` logged thread ports. Main's expected lock word `0x7137` matched thread 2348's thread port. That thread was in mach_msg2/CFRunLoop inside the same framework. Completed waits on this lock measured about 30 seconds in SpringBoard, backboardd and other clients. This is evidence of a display-discovery delay, with no demonstrated kernel ulock correctness defect. Bounded timeline-only slow-wait diagnostics and signal-requested dump port/register metadata were retained.

Metadata parsing of the authorized local registry found two advertised device-tree display pipes, `disp0` and `dispext0`, and one served framebuffer under `disp0`. The runtime matching log found one IOMobileFramebuffer service. Public [interface notes](https://github.com/MakrSas/ios-topaz/blob/topaz/NOTES.md) independently describe counting device-tree display pipes and waiting up to 30 seconds for matching services. Only interface behavior was used; no third-party implementation or firmware code was copied.

The fix belongs to fwprep. It omits an unserved dispext0, preserves one backed by a framebuffer service, updates phone registry version 22 and iPad version pad-13, and handles old-registry migration. Existing macOS generation already omits this unsupported pipe. The live source root was not changed. The test wrapper runs the candidate fwprep only inside the disposable overlay and verifies stamp pad-13, absence of ext-display-subsystem, and a registry hash before starting the guest.

An initial trial did not rebuild the iPad registry because only the phone stamp had been bumped. It was stopped and excluded. A regression now checks pad-12 refresh. A separate attempted primary/external-property change did not remove the delay and was removed together with its fixture. No inferred display-role property patch remains.

The corrected verified trial is `/tmp/idroid-private-display-pipes-v2/cold`, with observer evidence in `/tmp/idroid-private-display-pipes-v2-observer`.

| Milestone | Seconds from T0 |
| --- | ---: |
| First encoded frame, logo | 20.005 |
| Second encoded frame | 95.950 |
| First observed Home A template match | 98.184 |
| Home A confirmed on another revision | 102.912 |
| Home B confirmed after swipe attempts | 113.101 |

The observer recorded 2 separate gestures, using the web panel's page-swipe path. Matching Home A/B images were visually checked. The B timestamp is an observed server-frame readiness upper bound, not exact earliest readiness, browser presentation, or response latency attributable to the first gesture. No external manual action was used in this verified trial. The previous P-core-labeled trial had a manual retry and must not be used to attribute a response to its first automatic swipe. SpringBoard/backboardd were already on P-cores by launcher default, so that earlier trial was not a new CPU placement treatment.

The verified registry trial produced 605 frames, and start, stop and collector all exited zero. Observed IOMFB waits in other clients were approximately 0.14–0.38 seconds instead of approximately 30 seconds. The largest queued-swap gap remained 54.477 seconds, between swaps 73 and 74. This is a meaningful protocol correction, but a single upgraded-root trial is not a repeated A/B benchmark. Registry refresh also clears MobileGestalt caches as designed, which is a comparison caveat. The 30-second Home-response target is still unmet.

Validation passed the full fwprep package test suite with the APFS build wrapper and local Unix sockets enabled, targeted registry/migration tests, five observer tests, candidate builds and git diff whitespace checks. Tests cover unserved-pipe pruning, retention of a service-backed external pipe, and retained-tree pad-12 upgrade. Sub-agents used GPT-6 Luna low for analysis and observer work; delegation later stopped because that workspace reported exhausted credits, and the primary agent completed the iPad stamp fix, rebuild, tests and live verification.

Remaining time is primarily after the logo and before Home. Any subsequent optimization needs a fresh profile of that shortened interval and repeated cold/warm observations on the corrected registry. Do not treat the old 72-second interval, an ICU-only hypothesis, or the removed role patch as the current diagnosis.
