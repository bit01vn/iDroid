# Linux x86_64 · Boot tới Home tương tác trong 60 giây

**Trạng thái ngày 31/12/2026:** Boot 90s Home A đã **PASS** từ Phase 47; **Boot 60s Home A đang `IN_PROGRESS`** (Cold `83,349 s` / Warm `73,121 s` trên S00 `Y`); **Full interactive 60s** (`B`/`U`/browser) là mục tiêu nâng cao riêng và là regression guard. Review [handoff pha 47](LINUX_X86_HANDOFF.md)
tại `18ecb9bf`, đối chiếu [T11](LINUX_X86_BOOT_90S.md) và đọc lại 10 pha Y.
Bắt đầu ở S00. Giữ Y làm đối chứng. Ưu tiên đo đoạn frame đầu → Home trên Y
vì riêng đoạn này ở cold đã dài hơn toàn bộ ngân sách. S00 đã có 3 overlay cold/warm, S01 có smoke browser (`B01`) cùng hai cặp toàn dịch vụ (`B02`, `B03`; `B04` cold timeout chờ click),
S02 đã có `P01`–`P03`, diff cold/warm và phân bổ CPU cgroup (`P03` cold `F→A` `882,588 s` cgroup CPU), S03 đã có đo tách `D03`/`D04` đã sửa sai số cửa sổ/cắt ngọn, và S07 đã sàng lọc loại `Z1` (`CPUJumpCache` 2-way) và `Z2` (`exec_page_cache`). Trên cấu hình hiện tại (`i5-13500`, `CPUQuota=1600%`, QEMU private từng tiến trình), các tối ưu cục bộ chưa đủ bù `~32 s` cold / `~17 s` warm; cần hướng kiến trúc mới (xem kết luận trong handoff). Xem [bảng kết quả](LINUX_X86_BOOT_60S_PROFILE_RESULTS.md)
và checkpoint mới nhất trong handoff.

## 1. “Boot toàn bộ” được đo thế nào?

Đề xuất hai phép nghiệm thu để vừa so được với lịch sử vừa phản ánh trải nghiệm thực.

| Phép đo | Bắt đầu | Kết thúc | Điều kiện |
|---|---|---|---|
| **KPI chính Home A** | `result.start_ns` | `observation.a.confirmed.published_ns` | ≤60.000.000.000 ns, riêng từng lượt cold/warm; timing không thay thế health/toàn phiên |
| Hồi quy Y | `result.start_ns` trước collector và lệnh start | `observation.b.readiness_upper_bound_ns` sau vuốt A → B | ≤60.000.000.000 ns mỗi lượt cold và warm |
| Toàn phiên người dùng | Thao tác Start trước mọi chuẩn bị mỗi lần chạy | Trang B đã được trình duyệt hiển thị và xác nhận ổn định sau input thật qua viewer | ≤60.000.000.000 ns mỗi lượt cold và warm, bật đủ dịch vụ của cấu hình sử dụng |

Checkpoint Phase F: `report_boot60.py` bổ sung `home_a_within_budget`,
`a_to_b_within_3s`, thời gian B và U, delay observer/input và service liveness.
Cột `within_budget`/`pass` lịch sử vẫn chấm U và các guard toàn phiên;
Home A=59 s, U=65 s được chấm A PASS và toàn phiên FAIL. Thiếu B/soak không
xóa timing A đã xác minh; health được đánh giá riêng và unknown không thành PASS.
Browser reporter dùng thời gian receipt toàn phiên, kiểm tra health summary cùng
t0 và dịch vụ; CLI thất bại khi `overall_pass` không đạt. Receipt không phải
compositor presentation. Các artifact cũ vẫn đọc được, nhưng thiếu bằng chứng
health không thể chứng minh nghiệm thu. Chưa có timestamp first-changed-frame
trong observer này; báo unknown, không dùng B-first thay thế.

A là trang Home đầu, B là trang kế sau vuốt ngang. Yêu cầu A ổn định,
B đúng trang, cùng stream/generation, revision B tăng, B mới sau input.
Trong phép đo toàn phiên, đòi **một lần vuốt**. Ghi riêng thời điểm Home
xuất hiện, thời điểm xác nhận, số lần thử và độ trễ đến phản hồi đầu.
Soak 30 s sau B, mở Settings và kiểm tra dịch vụ là kiểm tra chất lượng
ngoài đồng hồ 60 s. Không đợi tất cả daemon thoát hoặc mọi app được mở.

Phạm vi đầu tiên theo T11 là Ubuntu native i5-13500, NVIDIA Vulkan, iPadOS
Data đã khởi tạo, đúng hình học màn hình gốc, panel native, QEMU private,
MemoryMax=16G, CPUQuota=1600% (quota, không ghim 16 lõi). Cold tạo overlay
mới từ cùng nguồn, warm khởi động lại guest trên overlay đó, state mới.
Không xóa cache host, không dùng snapshot hay resume. Ghi trạng thái cache
shader, Data và tải nền. Không suy rộng sang cold sau mất điện, WSL hay Android.

Nếu tính cả cài đặt và migration lần đầu, lập thêm nhóm **Data mới** từ bản
nguồn riêng, đo từ lúc yêu cầu khởi tạo, tách chuẩn bị firmware, tạo Data,
migration và boot tới B. Đo 3 lần thăm dò rồi 5 lần nghiệm thu với cùng
ngưỡng nếu công bố cho nhóm này. Không dùng Data đã migrate để chứng minh.
Chưa có baseline đó. [Kế hoạch 30 s](LINUX_X86_BOOT_30S.md) là lịch sử riêng.

## 2. Review handoff và bằng chứng

### Số đo có thể tái kiểm tra

Nguồn cục bộ tại thời điểm review là `/tmp/b90.t11-gate.20261231/Y{1..5}/run/{cold,warm}/`.
Đọc `result.json`, `observation.json`, `config.json`, `metrics.jsonl`, summary
và log từng pha. Bảng giữ lại số liệu khi /tmp hết hạn. Đơn vị giây, trừ hai
cột cuối. F là lúc encode xong frame 1. A và B dùng `confirmed.published_ns`.
U là cận trên xác nhận B của observer. Tính hiệu bằng ns trước làm tròn.

| Y | Pha | F | F→A | A | A→B | B | U | Vuốt | Shed / asd |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | cold | 19,373 | 67,053 | 86,426 | 8,987 | 95,413 | 95,740 | 2 | 97 / 10 |
| 2 | cold | 20,408 | 65,837 | 86,244 | 8,752 | 94,996 | 95,620 | 2 | 96 / 11 |
| 3 | cold | 19,265 | 64,863 | 84,128 | 8,470 | 92,598 | 93,520 | 2 | 85 / 11 |
| 4 | cold | 19,652 | 66,504 | 86,156 | 8,339 | 94,495 | 95,292 | 2 | 105 / 8 |
| 5 | cold | 19,199 | 65,883 | 85,082 | 9,638 | 94,720 | 94,723 | 2 | 117 / 10 |
| 1 | warm | 19,501 | 56,929 | 76,430 | 7,748 | 84,178 | 84,324 | 2 | 50 / 4 |
| 2 | warm | 18,183 | 56,016 | 74,199 | 1,968 | 76,167 | 77,100 | 1 | 35 / 5 |
| 3 | warm | 18,590 | 55,427 | 74,016 | 4,545 | 78,561 | 78,632 | 1 | 34 / 9 |
| 4 | warm | 19,595 | 53,930 | 73,524 | 4,170 | 77,694 | 78,092 | 1 | 34 / 2 |
| 5 | warm | 19,641 | 58,467 | 78,108 | 6,380 | 84,488 | 85,469 | 2 | 34 / 10 |

| Pha | Median F | Median F→A | Median A | Median A→B | Median B | Median U | Thiếu median / max U |
|---|---:|---:|---:|---:|---:|---:|---:|
| Cold | 19,373 | 65,883 | 86,156 | 8,752 | 94,720 | 95,292 | 35,292 / 35,740 |
| Warm | 19,501 | 56,016 | 74,199 | 4,545 | 78,561 | 78,632 | 18,632 / 25,469 |

Mỗi cột lấy median độc lập. Không cộng các median để tính tổng. Cả A, B và U
đều 0/5 ở 60 s cho từng pha. Cold cần giảm khoảng **37%** median U. Lượt demo
ngoài T11 có B 97,030 s, vượt cả max B trong bảng. Năm lượt chưa mô tả p95.
Ngay cả nếu vuốt tức thì, cold median A vẫn thiếu 26,156 s.

### Phát hiện theo mức ảnh hưởng

1. **P0 — Phạm vi T11 hẹp hơn boot toàn phiên.** [Validator](../../scripts/validate_async_ui.py)
   thực hiện staging và refresh registry trước `observe_boot`. `execute_session`
   truyền `--no-host-network --no-host-audio`. [Observer](../../scripts/observe_private_home.py)
   đọc ảnh server, không đo trình duyệt. Với stable_scene 1 s, hai poll có thể
   dùng cùng revision. Y1 cold A publish 86,426 s, observer xác nhận khoảng
   87,881 s. B publish 95,413 s, U 95,740 s. Không lấy đồng hồ web, poll
   đầu, logo hay trạng thái RUNNING làm thời gian hoàn thành.
2. **P0 — Báo cáo cũ không thể chấm 60 s.** [Reporter](../../scripts/report_boot90.py)
   cố định 90 s, trả mã 0 sau khi in CSV, cho phép thiếu U bằng cách dùng B.
   `valid=yes` vẫn có thể quá hạn. Mọi dòng trong CSV T11 cục bộ có tên
   `run` vì lấy basename. Phải bảo toàn ID overlay, không ghép theo vị trí.
3. **P1 — Sức khỏe guest bị đếm thiếu.** Bảng local `build/boot90/T11-5x5-acceptance.md`
   ghi Y1 cold 0/0. Trong toàn bộ `ikernel.log` cùng pha có 97 dòng chứa
   ` shed at memory level ` và 10 dòng chứa cả `abort_with_payload` lẫn
   `/usr/libexec/asd)`. Đây là số dòng cả phiên, gồm soak, chưa quy được
   chi phí trước A. Cả 10 pha có delta max/oom/oom_kill bằng 0. Cgroup
   và jetsam guest đo hai hiện tượng khác nhau. Không kết luận hết áp lực RAM.
4. **P1 — Tách lỗi quan sát và shutdown.** Observer không lỗi poll nhưng
   collector có 5–6 `panel_request_errors` mỗi pha, nằm ở mẫu đầu và cuối.
   Cả 10 `gpu-host.log` kết thúc bằng `quiesced (not clean)`. Đối chiếu thời
   điểm stop, mã thoát, tài nguyên còn sót và nguyên nhân trước khi kết luận
   mất kết nối hay crash. Không tự bỏ qua lỗi giữa phiên.
5. **P1 — Chưa định lượng được nguyên nhân trên Y.** T08 đo binary cũ.
   X→Y đổi cả ikernel và TB. T05a 256/96→384/80 cũng đổi hai biến.
   T11 tắt profile, cả 10 summary thiếu mốc spawn SpringBoard, backboardd
   và GPU submit đầu. Frame 2 sau F chỉ 0,305 s ở Y2 cold nhưng 63,040 s
   ở Y1 cold. Dùng phân loại hình và mốc công việc thay cho số thứ tự frame.
6. **P2 — Hướng dẫn khởi động lại đã cũ.** T00/T03 của kế hoạch 90 s
   trỏ binary sealed và TB 128. Smoke T16 thuộc cấu hình khác. Giữ các
   kết quả này làm lịch sử. Không dùng để xác nhận Y hoặc mặc định sản phẩm.

### Những việc giữ lại và những thử nghiệm chưa đáng lặp

- Giữ ba policy pha 47, private O3 native, 384/80, surface 128, registry
  pad-13 trong overlay. [Patch QEMU](../../tools/linux_x86/patches/qemu-10.2-shared-tb-experimental.patch)
  bỏ qua cap ngoài 4–127 MiB và có danh sách foreground. Kiểm tra cap thực
  trên từng nhóm tiến trình. Không coi 128 là cap nền có hiệu lực.
- Pha 41–46 ghi nhận lỗi hoặc timeout khi thử chaining và async. Patch 22
  có frame nhưng không tới Home trong 180 s. T06 gần xóa throttling chỉ
  cải thiện A khoảng 1% trên control cũ. Hạ nice diện rộng từng làm chậm cold.
  T07 không chứng minh lỗi ABI. Không vô hiệu daemon, giả Keychain thành
  công, bỏ widget, giảm độ phân giải hoặc thay đổi hành vi firmware.
- Không đặt cược kế hoạch vào LTO, PGO, cache page flags, tăng jump cache
  hoặc [inline TB state](LINUX_X86_A64_TB_STATE_INLINE_RESULTS.md) khi chưa có
  profile Y mới. Hai snapshot T14 về scene/layout chỉ gợi ý nơi lấy mẫu.
  Pha 22 đo đến HID enqueue, chưa chứng minh SpringBoard tiêu thụ input.

## 3. Ngân sách và điểm quyết định

Ngân sách kỹ thuật đề xuất cho cold và warm. Đây là mục tiêu để loại sớm
hướng thiếu tiềm năng, chưa phải dự báo. Dùng cùng một đồng hồ cho từng lượt.

| Đoạn | Ngân sách | Mốc cộng dồn | Việc cần chứng minh |
|---|---:|---:|---|
| Start → t0 tương đương Y | 2 s | 2 s | Đo cả chuẩn bị lặp lại trên đường chạy sản phẩm |
| t0 → F | 15 s | 17 s | Tiết kiệm khoảng 4,4 s cold so với Y |
| F → A publish | 35 s | 52 s | Tiết kiệm khoảng 30,9 s cold và 21,0 s warm |
| A → trang B hiển thị ổn định | 6 s | 58 s | Kể cả xác nhận A, vuốt, render, truyền và hiển thị |
| Dự phòng | 2 s | 60 s | Hấp thụ dao động giữa lượt |

Có thể điều chuyển ngân sách giữa các đoạn trong cùng lượt. Nếu F vẫn
19,373 s và dành 2 s chuẩn bị, 6 s tương tác, F→A chỉ còn 32,627 s kể cả
dùng hết dự phòng. Trong **một** cold T05a 384/80, F→A 65,120 s gồm
40,265 s chạy CPU trên luồng chính SpringBoard, 8,331 s đợi được lập lịch
và khoảng 16,5 s còn lại. Nếu chuỗi phụ thuộc giữ nguyên, bỏ toàn bộ thời
gian ngoài CPU vẫn vượt 35 s. Nếu còn 10 s ngoài CPU thì phải kéo runtime
về 25 s, giảm khoảng 38%. Đây là giả thuyết cần S02 kiểm tra trên nhiều lượt.
Không cộng CPU của các tiến trình song song hay `throttled_usec` vào wall time.

## 4. Backlog thực thi

### S00 · Khóa môi trường và dựng lại đối chứng

Đã chạy 3 overlay cold/warm ngày 31/12/2026. Median cold F/A/U là
19,235/83,349/91,986 s, warm 19,032/73,121/77,150 s. Cả hai pha lệch
dưới 5% so với Y lịch sử. Xem checkpoint S00 trong handoff để biết giới hạn
và artifact. S01 và S02 vẫn đang triển khai.

- [ ] Lưu revision, diff, hash binary, bundle, helper, encoder, fwprep,
  driver, topology, giới hạn cgroup thực, profile thiết bị, kích thước ảnh,
  cấu hình observer và ID riêng từng lượt trong `build/boot60/`. Đối chiếu
  binary được tiến trình thực sự dùng. Hash cục bộ đã kiểm tra khi review
  nằm bên dưới. Nếu khác, đặt ID baseline mới và đo lại.
- [ ] Kiểm tra nguồn không có phiên đang ghi, đủ dung lượng, cổng 19601–19603
  trống. Dùng overlay riêng. Kiểm tra `registry-refresh.json` giữ hash nguồn
  pad-12, merged pad-13. Chạy 3 overlay Y độc lập, cold rồi warm. So với
  bảng trên. Nếu median F, A hoặc U lệch >5%, giải thích trước khi so ứng viên.
- [ ] Khóa observer 720×1096 theo config T11, threshold 20, margin 6, poll
  0,5 s, stable 1 s, retry 3 s, fresh-only tắt. Đây là kích thước ảnh so
  khớp. Giữ nguyên độ phân giải guest. Kiểm tra bằng mắt hai ảnh chuẩn độc lập.

Lệnh cho **một** overlay Y từ gốc repo, sau kiểm tra trên. Dùng tên mới
mỗi lượt. Timeout 180 s giữ lại bằng chứng khi quá hạn 60 s.

```bash
set -eu
bin="$HOME/.local/share/idroid-x86/runtime/bin"
refs="$PWD/build/boot90/references-current"
qemu="$PWD/build/host-kernel-tools/qemu-native-o3-build/qemu-aarch64"
ik="$PWD/build/linux-arm64/ikernel"
mkdir -p build/boot60
out="$(mktemp -d /tmp/b60.XXXXXX)/Y01"
systemd-run --user --scope -p MemoryMax=16G -p CPUQuota=1600% \
  python3 scripts/validate_async_ui.py --mode private --boots 2 \
  --source "$HOME/idroid-ipad/root" --output "$out" --qemu "$qemu" --ikernel "$ik" \
  --helper "$bin/exec-validation-helper" --gpu-host "$bin/gpu-host" \
  --gpu-bundle "$PWD/build/gpu/bundle/reims-graphics.bundle" \
  --panel-encoder "$bin/libidroid-panel-encoder.so" \
  --writer "$PWD/build/host-kernel-tools/shared-tb-writer" \
  --panel-port 19601 --web-port 19603 --tb-mib 384 --bg-tb-mib 80 --surface-mib 128 \
  --boot-seconds 180 --soak-seconds 30 --boot-metrics --observe-home \
  --reference-a "$refs/a-confirmed.jpg" --reference-b "$refs/b-confirmed.jpg" \
  --soak-after-b --refresh-registry --fwprep "$PWD/build/linux-x86_64/fwprep"
python3 scripts/report_boot90.py "$out"
```

```text
ikernel  985d9a94a36a0725c9ae1690ab15c6f5ace87c9215ff8c76b4d9cef9979dbf75
QEMU     fc15fabd587d2c9a62f6048c7683cc5187a2c05fdb089add73a8d9238477f080
ref A    fcbde1ec993baa315a1d646f0b7eb7a3971c1a00c855921b641e577585e07b37
ref B    0e8dd7c1eaad8d7df713b0baabbe918982bb330ea8d3bd20454387b11ea11e0c
```

### S01 · Đo đúng kết quả trước khi tối ưu

Đã có reporter server 60 s, health attribution, full-service mode, mốc trước
staging và observer bitmap browser mặc định tắt. Browser đòi A ổn định 1 s,
click Next thật và B ổn định 1 s. Reporter riêng giữ cả thời gian chờ thao tác.
Đây là bằng chứng ảnh đã decode, chưa phải compositor. B01 smoke thành công,
B02 đã hoàn tất cold/warm; B03/B04 còn tiếp tục. Không đánh dấu nghiệm thu
60 s hay chức năng audio/Internet chỉ dựa trên bridge còn sống.

- [ ] Tách hàm đọc pha trong reporter để tái sử dụng. Thêm chế độ 60 s
  riêng, giữ giao diện cũ. Bắt buộc U thật, khớp `home_response_ns`,
  t0 và phase khớp, F ≤ A ≤ dispatch < B ≤ U ≤ end. Kiểm tra ID, generation,
  revision, swipe thành công, số lần, các mã thoát, đủ soak và log. Tách
  `valid`, `within_budget`, `healthy` và `pass`. Trả nonzero khi thiếu pha,
  sai dữ liệu hoặc trượt. Test 60 s đúng, +1 ns, thiếu U, trùng ID, ảnh cũ,
  đổi stream, timeout, lỗi thu thập và soak ngắn. Replay T11 phải ra 0/10 đạt.
- [ ] Sửa thống kê health theo mẫu log ở mục 2. Test log tổng hợp chứa cả
  shed, abort, watchdog, crash và dòng tương tự không khớp. Đánh dấu unknown
  nếu thiếu log. Gắn mốc stop để tách lỗi collector trước, trong và sau phiên.
- [ ] Tạo phép đo toàn phiên độc lập qua [launcher](../../tools/linux_x86/linux_session.py)
  và [viewer](../../docker/idroid_web_panel/page.html). Ghi Start trên host
  trước lệnh và thời điểm host nhận xác nhận hình B từ browser automation.
  Đối chiếu ảnh viewport đã render với vùng chuẩn và ổn định 1 s. Dùng
  input con trỏ qua viewer. Không trừ timestamp JS khỏi monotonic host.
  Ghi lần đầu viewer nhận ảnh và thời điểm hiển thị riêng. Không coi ACK
  socket là bằng chứng hiển thị. Chạy 3 cặp đầy đủ để đo chi phí còn thiếu,
  xác minh mạng, âm thanh và GPU thực sự lên. Điều chỉnh ngân sách nếu cần.

### S02 · Xác định đường găng trên Y

- [ ] Chạy hai overlay với `--boot90-profile`, xen hai overlay không profile.
  Dùng [sampler](../../scripts/boot90_sampler.py) theo PID, start time và TID.
  Nếu sai lệch A >3%, giảm tần suất hoặc chia lượt đo. Luôn tắt profile khi
  nghiệm thu. Đo TCG riêng sau khi xác minh binary có xuất counter thực.
- [ ] Hoàn thiện mốc còn unknown trong [collector](../../scripts/collect_linux_x86_ui_soak.py).
  Lấy thời gian từ nguồn phát sự kiện, ghi sai số nếu chỉ có poll. Dựng
  timeline start → launchd → spawn backboardd/SpringBoard → GPU submit →
  scanout → F → A → input → B. Giữ thứ tự thực khi các nhánh chạy song song.
- [ ] Chia cửa sổ F→A thành các khoảng 5 s. Ghi runtime, runqueue, phần
  còn lại, wchan và tiến trình đánh thức nếu xác định được. Đối chiếu TB
  translate/lookup/flush, fault, I/O, swap, PSI, shed và respawn. Không coi
  mọi futex là chờ dịch vụ. Phân biệt chờ worker với worker chờ CPU.
- [ ] Xuất `critical-path.csv` có thời lượng, bằng chứng, sai số và phần
  chưa giải thích cho từng khoảng. So cold với warm cùng overlay để tìm
  nguồn chênh F→A gần 10 s. Chỉ chọn tối ưu khi có số giây có thể thu hồi
  trên đường găng. Không hạch toán hai lần các khoảng chồng lấn.

### S03 · Giảm CPU trong F→A, ưu tiên cao nhất

- [ ] Nếu runtime luồng chính vẫn >35 s, lấy mẫu host riêng cho SpringBoard
  và worker liên quan. Phân biệt mã guest đã dịch, sinh mã TCG, lookup,
  helper và xử lý syscall. Ghi tỷ lệ mẫu chưa phân loại. Nếu perf bị giới hạn,
  dùng counter có giới hạn trên binary chẩn đoán. Không đoán hàm từ địa chỉ JIT.
- [ ] Nếu dịch lại đáng kể, xác định flush do đầy vùng hay invalidation bắt
  buộc. Thử 256/80 so 384/80, rồi 384/96 so 384/80 để tách hai yếu tố.
  Nếu Y không còn flush do dung lượng thì bỏ thử nghiệm tăng TB. Nếu lookup
  chiếm ưu thế, đo miss và chi phí mỗi miss trước khi chọn một thay đổi
  ở private QEMU. Giữ ngữ nghĩa mapping, signal, fork và invalidation.
- [ ] Nếu phần lớn thời gian ở mã đã dịch, đo nhóm instruction/helper nóng,
  chọn một nhóm có chi phí lớn, viết fixture tổng hợp so kết quả và ngoại lệ
  với control. Nếu nóng ở ikernel, đếm syscall/MIG, thời gian mỗi lần và
  công việc lặp. Chỉ tối ưu đường tương đương, kiểm tra [ABI](../../tests/abi/README.md).
- [ ] Với mỗi ứng viên ghi chi phí nóng H và hệ số tăng tốc r. Trần tiết
  kiệm trực tiếp là H × (1 − 1/r) khi H hoàn toàn nối tiếp. Ví dụ 8 s nhanh
  gấp đôi chỉ thu 4 s. Nếu tổng trần độc lập chưa đủ, mở lại S02 để tìm
  việc có thể bỏ trùng hoặc chạy song song an toàn. Chưa cam kết 60 s.

### S04 · Giảm chờ, áp lực RAM và khác biệt cold

- [ ] Tách shed trước A khỏi sau A, nối theo tên dịch vụ và lần sinh lại.
  Chỉ thử sửa khi thấy cùng dịch vụ bị thu hồi rồi khởi động lại trên chuỗi
  mà UI đang chờ. Đo cả CPU sinh lại, RSS, swap, độ trễ XPC và watchdog.
- [ ] Nếu runqueue chi phối, thử từng thay đổi placement cho đúng worker
  đang giữ phụ thuộc. Nếu bị chặn I/O, so fault và byte đọc theo cửa sổ
  trước khi thử đọc trước có giới hạn. Nếu do cache, tách trạng thái Data
  và shader bằng overlay thử riêng. Không đưa cache warm vào số cold.
- [ ] Kiểm tra lại `kernel/proc.cpp`, `kernel/widget_shedding_policy.h` và
  các policy priority/capacity khi dữ liệu chỉ tới đó. Dừng nếu max/oom
  tăng, UI mất widget, dịch vụ restart nhiều hơn hoặc chuyển tải sang sau B.

### S05 · Rút ngắn thời gian tới F

- [ ] Tách chi phí lặp lại của launcher, tạo process, tải thư viện, GPU
  init, shader compile, surface đầu, encode và publish. Chỉ song song hóa
  hai công việc đã xác minh độc lập. Kiểm tra lỗi khởi động từng nhánh và
  cleanup khi một nhánh thất bại.
- [ ] Pha 47 cho thấy panel connect khoảng 11,8 s chạy bất đồng bộ. Chỉ sửa
  retry nếu có frame sẵn phải chờ kết nối. So thời điểm F **và** A, U.
  Loại thay đổi chỉ đẩy logo ra sớm rồi kéo dài F→A tương ứng.

### S06 · Xác nhận tương tác lần đầu

- [ ] Trên cold Y, median từ A publish tới dispatch đầu là 1,462 s, từ
  hoàn tất vuốt cuối tới B publish là 1,918 s. Ghi cả hai lần dispatch,
  down/move/up, HID enqueue, frame mới sau từng lần, trạng thái scene và B.
  Phân biệt mất input, UI bận, animation kéo dài và observer đọc lại A cũ.
- [ ] Chạy thí nghiệm chẩn đoán một vuốt không retry, rồi so với
  `--home-retry-fresh-frame` ở nhánh riêng. Đếm timeout và vuốt quá sang
  App Library. Nếu B tới muộn sau một vuốt, tìm nút nghẽn render/dispatch
  trước khi sửa retry. Không rút stable window, đổi ảnh hoặc hạ ngưỡng.
- [ ] Nghiệm thu lại bằng observer T11 cố định và một vuốt thật trên viewer.
  Kiểm tra hai chiều A↔B, Settings → Home, không kẹt touch hoặc ảnh cũ.

### S07 · Chọn và kết hợp ứng viên

- [ ] Mỗi thử nghiệm chỉ đổi một yếu tố, mặc định tắt. Chạy test liên quan,
  sau đó hai cặp đảo thứ tự Y/Z và Z/Y, mỗi overlay cold rồi warm. So delta
  cùng cặp. Giữ để thử tiếp nếu hai cặp cùng cải thiện và median U cold giảm
  ≥3% hoặc loại được lỗi tương tác tái hiện được. Điều tra mọi hồi quy warm
  >3% và mọi lỗi sức khỏe trước khi gộp. Ngưỡng này dùng sàng lọc.
- [ ] Đo lại tổ hợp sau từng lần gộp, vẫn giữ Y gốc. Các mốc theo dõi max U
  cold và warm là 90 → 75 → 65 → 60 s. Khi trượt, ghi đoạn vượt ngân sách
  và quay lại S02. Nếu bằng chứng không đủ khả năng bù phần còn thiếu,
  báo rõ giới hạn trên phần cứng này và đề xuất thử nghiệm kiến trúc riêng.
  Không thay mục tiêu bằng resume hoặc chỉ báo warm.
- [ ] Với thay đổi kernel/launcher chạy `scripts/build-linux-x86.sh`. Với QEMU
  chạy fixture đúng binary và `PYTHONPATH=scripts python3 -m unittest discover -s scripts -p 'test_qemu_*.py'`.
  Chạy test observer, validator, sampler, collector, reporter và web panel khi
  đổi phép đo. Ghi pass/fail/skip. Giữ patch, mã và artifact đúng AGENTS.md.

### S08 · Nghiệm thu và rollback

- [ ] Sau khi khóa hash, chạy 5 overlay Y và 5 Z xen kẽ, đảo thứ tự từng cặp,
  mỗi overlay cold rồi warm, profile tắt. Lặp riêng 5 overlay Z toàn phiên
  với dịch vụ thật. Báo từng lượt, median, max, số đạt/5 riêng từng pha
  và phép đo. Không thay lượt timeout bằng lượt chạy lại. Thiếu dữ liệu
  khiến đợt nghiệm thu chưa đạt. Lưu nguyên nhân và mở đợt mới nếu cần.
- [ ] Cả hai phép đo cần 5/5 cold và 5/5 warm ≤60 s. Mỗi pha phải đủ A/B,
  soak 30 s, không đứt stream hoặc lỗi poll giữa phiên, delta max/oom/oom_kill
  bằng 0, không crash, watchdog mới, GPU device-lost hay restart dịch vụ
  trọng yếu. So shed, abort, swap, thời gian mở Settings và độ trễ sau B
  với Y. Điều tra mọi suy giảm, kể cả khi đồng hồ đạt.
- [ ] Chạy thêm smoke toàn phiên 300 s, kiểm tra Settings, Home, vuốt hai
  chiều, widget, hình, audio và mạng. Xác minh stop, mount, scope, PID và
  cổng. Giải thích trạng thái GPU shutdown trước khi công bố ổn định.
- [ ] Chỉ sau khi đạt mới đề xuất mặc định qua cấu hình launcher có test.
  Giữ nguyên binary và manifest Y để quay lại. Khi lỗi, tắt riêng thay đổi
  mới, khôi phục hash Y trong phiên thử, xác nhận lại một cold/warm và cleanup.
  Không ghi đè runtime người dùng. Cập nhật handoff với phạm vi, hash,
  bảng kết quả, lỗi còn mở và quyết định. Chỉ đưa số liệu tổng hợp vào Git.
