# Linux x86_64 — kế hoạch boot đến Home trong 30 giây

Trạng thái đề xuất, chưa đạt mục tiêu. Phạm vi là máy Ubuntu, guest iPad đã
khởi tạo Data, GPU NVIDIA và panel C++ của [handoff, pha 39–41](LINUX_X86_HANDOFF.md).
Đo một phiên khởi động mới. Tách riêng lần cài đặt/migration, resume và Android ARM64.

## Review bằng chứng

Đối chiếu từng thư mục pha với `result.json`, `metrics.jsonl`, `ikernel.log`.
Nguồn tạm trên máy là `/tmp/idpriv-60BNvn/private/cold` và
`/tmp/idgotoptr-RIpb86/async/{cold,warm}`. Mỗi hàng chỉ có một lần chạy.

| Chế độ | Kết nối (s) | Encode xong frame 1 (s) | Poll thấy frame 1 (s) | Số frame tối đa | Soak (s) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Private cold | 12,81 | 45,45 | 45,96 | 1 | 30 |
| Async cold | 23,81 | 87,56 | 88,18 | 1 | 120 |
| Async warm | 25,07 | 86,90 | 87,41 | 1 | 120 |

- Cả ba đều thiếu xác nhận Home. Pha 17 từng thấy logo ở 46,94 s và xác nhận
  Home thủ công ở 190,52 s. Không suy ra nội dung frame của pha 41 từ pha 17.
  Giảm 15,45 s (~34%) mới đủ đưa **frame đầu** của Private về 30 s.
  Khoảng cách tới Home tương tác còn chưa đo được.
- [Validator](../../scripts/validate_async_ui.py) lấy mẫu khoảng 1 s/lần và
  mặc định bắt đầu soak khi có một frame. [Panel](../../docker/idroid_web_panel/panel_bridge.py)
  ghi `recent_frames[].monotonic_ns` khi encode xong. Frame Private mất 6,06 ms
  từ nhận xong tới encode xong. Ưu tiên đo đoạn trước panel và khoảng im lặng
  sau frame 1. Số này không đo thời gian render GPU hay hiển thị trên trình duyệt.
- Private dùng khoảng 94 / 190 / 366 / 494 CPU-giây tại +13,06 / 19,08 /
  30,09 / 46,07 s. Đoạn 13–30 s gần kín quota 16 lõi, đoạn 30–46 s dùng
  trung bình khoảng 8 lõi. Kiểm tra cả cạnh tranh CPU và chờ tuần tự.
  903,63 CPU-giây trong handoff bao gồm cả soak và dừng. Không so trực tiếp
  với tổng Async có soak dài hơn. Trừ bộ đếm đầu từng pha, nhất là warm.
- Private có 44 dòng `jetsam: pid ... shed` và 6 lần `asd` abort (GS),
  dù cgroup không OOM. Chưa biết sự kiện nào nằm trên đường tới Home.
  Phân biệt RAM guest báo 4 GiB với giới hạn host 16 GiB theo
  [chính sách RAM](device-memory-default.md).
- Chọn Private làm đối chứng và hướng tối ưu đầu tiên. Async warm vẫn chậm
  hơn khoảng 41,45 s theo poll. Patch 20 từng qua 31 test nhưng làm launchd
  fault. Giữ bản revert, không ghép `CF_PCREL + GOTO_TB`. Không bật Async mặc định.

## Định nghĩa hoàn thành

Dùng cùng đồng hồ monotonic của host. T0 là `start_ns` trong `observe_boot`,
trước collector và session start, sau staging. Ghi riêng thời gian từ thao tác
Start của người dùng tới T0 nếu launcher còn chuẩn bị đĩa. Chỉ công bố số
end-to-end khi đã đo cả phần đó.

| Mốc | Ngân sách cộng dồn đề xuất | Bằng chứng |
| --- | ---: | --- |
| Kết nối panel ổn định | 9 s | Stream và generation gắn với frame đầu |
| Frame đầu | 20 s | Timestamp encode, lưu cả mốc poll |
| Home A | 27 s | Wallpaper, dock và icon đúng trang, không có lớp phủ chặn thao tác |
| Home phản hồi | 30 s | Vuốt A → B thành công, lấy thời điểm frame B thứ hai |

Đây là ngân sách để khoanh vùng, chưa phải dự báo. Tiêu chí chính là mốc cuối.
Đo tại server, dùng động tác 600 ms và hai frame riêng biệt theo
[giao thức Home](linux-x86-p3-protocol.md). Xác nhận B → A sau mốc 30 s.
Không dùng ACK, số frame, logo, ảnh cũ, hoặc thời điểm người kiểm tra bấm
xác nhận làm bằng chứng phản hồi. Không thay đổi các điều kiện P0–P3 hiện có.

## Thứ tự triển khai

### 1. Đóng khoảng trống đo lường trước khi chỉnh runtime

1. Trong `scripts/validate_async_ui.py` và `scripts/collect_linux_x86_ui_soak.py`,
   thêm chế độ đo boot tùy chọn. Ghi T0, session start, exec launchd, spawn/exit
   backboardd và SpringBoard, kết nối, lần submit GPU đầu, frame 1 và 2, Home,
   input và frame phản hồi. Dùng sự kiện có timestamp tại nguồn. Đánh dấu
   dữ liệu lấy mẫu và độ phân giải riêng. CPU của gpu-host không chứng minh
   GPU đã submit. Thiếu sự kiện thì ghi unknown.
2. Bổ sung observer cục bộ theo revision của panel, ghép ảnh với run, phase,
   stream, generation, frame và timestamp. Nhận diện trang bằng các vùng
   icon/dock ổn định, bỏ đồng hồ và widget động. Kiểm tra bằng ảnh đã gán
   nhãn cục bộ gồm logo, màn đen, khóa, Home A/B và chuyển cảnh. Kích hoạt
   vuốt ngay khi A hợp lệ. Không đợi người xác nhận để tính latency.
   Giữ `--require-home-marker` cho xác minh và soak. Marker hiện tại cần
   được cung cấp riêng. Không đưa ảnh firmware vào Git.
3. Thêm test vào `scripts/test_validate_async_ui.py` và
   `scripts/test_collect_linux_x86_ui_soak.py` cho một frame đứng yên,
   reconnect, ảnh stale, trùng revision, sai trang, timeout, counter warm kế
   thừa và mốc 29,99/30,01 s. So sánh observer bật/tắt để đo chi phí.
4. Chạy ba cặp Private cold/warm. Nếu vẫn chỉ có một frame, ưu tiên tìm
   sự kiện cuối thành công giữa SpringBoard, compositor, GPU, panel và viewer.
   Kiểm tra guest có đang đợi unlock hay input. Báo riêng nếu cần thao tác
   người dùng. Chưa chuyển sang tối ưu tốc độ khi chưa tái hiện được Home.

### 2. Tìm đoạn chậm bằng một lượt chẩn đoán riêng

- Thu theo cửa sổ T0 → connect → frame 1 → Home → phản hồi. Ghi CPU từng
  cây tiến trình theo PID và thời điểm tạo, runnable, thời gian chờ IPC,
  page faults, PSS, throttling, memory.events và số lần dịch/flush TB.
  Bổ sung timestamp spawn, jetsam, abort và respawn trong chế độ chẩn đoán.
  Không cộng dồn các snapshot lặp, không dùng SIG30 trong lượt tính điểm.
- Khoanh khoảng trống dài nhất. Nếu luồng chính chờ reply, theo tới daemon
  trả lời và đo hàng đợi. Nếu CPU bão hòa, tách thời gian dịch TCG, thực thi
  guest và syscall. Nếu đã có submit nhưng chưa có frame, đo fence, present,
  relay và encode. Chỉ chọn sửa khi tái hiện cùng điểm chậm ở ít nhất 2/3 lượt.
- Đầu ra là bảng thời gian từng mốc, ba nguyên nhân tốn thời gian nhất kèm
  bằng chứng và giới hạn số giây có thể tiết kiệm. Không cộng các đoạn chạy song song.

### 3. Thử từng thay đổi độc lập trên Private

| Ưu tiên | Giả thuyết và thử nghiệm | Điều kiện giữ |
| --- | --- | --- |
| A | Nếu jetsam đi kèm respawn trước Home, kiểm tra cách tính footprint trong `kernel/proc.cpp`, tách bộ nhớ translator và trang dùng chung khỏi chi phí guest khi có bằng chứng tính sai. Đối chiếu cùng workload với cache TB 128, 64 rồi 32 MiB mỗi process. | Giảm dịch lại hoặc respawn và cải thiện Home, không tăng áp lực host hay đổi RAM thiết bị. |
| B | Nếu `asd` hoặc widget nằm trên chuỗi chờ, truy nguyên lỗi đầu tiên từ log và lời gọi dịch vụ, thêm test mô phỏng hành vi XNU trước khi sửa. | Rút ngắn thời gian chờ đo được. Không vô hiệu daemon, watchdog hoặc bỏ widget. |
| C | Nếu TCG chiếm phần lớn, đo TB dịch lại khi fork/exec, flush và chi phí lookup. So Private chuẩn với bản experimental chạy Private cùng cấu hình. Thử một thay đổi mỗi lần. | Thắng trên boot thật và qua test invalidation, COW, fork, FD reuse. Không lấy microbenchmark làm tiêu chí duy nhất. |
| D | Nếu luồng UI runnable nhưng thiếu CPU, thử điều phối theo QoS hiện có, đo cả daemon cung cấp IPC cho UI. | Giảm chờ runnable, không làm đói tiến trình nền hoặc tăng watchdog khi mở app. |

Chọn thứ tự thực tế theo số giây có thể thu hồi ở bước 2. Nếu các đoạn đã
xác định không đủ bù khoảng cách tới 30 s, báo phần còn thiếu và đo lại
đường chờ sau mỗi thay đổi. Không cộng lợi ích ước tính thành cam kết.

### 4. Chỉ đánh giá lại Async khi có bằng chứng

Giữ Patch 19 làm mốc. Tách chi phí miss, map refresh, kiểm tra generation,
import và writer trên cùng cửa sổ. So tốc độ warm với Private đã tối ưu.
Theo dõi số bản ghi mới, kích thước store và hit hữu ích. Không nới kiểm
tra identity, seal, COW hoặc byte mã. Chỉ cân nhắc đổi mặc định khi warm
thắng lặp lại, cold không thoái lui và toàn bộ kiểm tra UI, bộ nhớ, tính
đúng đắn đều đạt. Nhánh này độc lập với mục tiêu Private.

## Quy trình chạy và quyết định

- Cố định hash QEMU Patch 19, ikernel sealed TSD pha 39, GPU bundle, driver,
  encoder, root đã chuẩn bị, độ phân giải, viewer, CPU affinity và tải nền.
  Dùng scope bảo vệ 16 GiB / 16 CPU, overlay riêng, không chạm phiên đang dùng.
  Lưu manifest tham số, hash và biến môi trường hiệu lực trong từng lượt.
- Với harness hiện tại, dùng nhóm cờ dưới đây cùng đường dẫn artifact,
  source, output mới và hai cổng trống theo `scripts/validate_async_ui.py --help`.
  Cần observer hoặc người xác nhận marker. Timeout rộng để đo cả lượt chậm.

  ```text
  --mode private --boots 2 --tb-mib 128 --surface-mib 128
  --boot-seconds 420 --soak-seconds 120 --require-home-marker
  ```

- Mỗi cặp bắt đầu từ bản sao sạch cùng Data đã khởi tạo. Warm dùng lại overlay
  của cold, không giữ tiến trình. Cold ở đây không đảm bảo page cache host lạnh.
  Validator hiện tắt host network/audio. Lặp lại bản thắng với cấu hình launcher
  thực tế trước khi kết luận cho người dùng.
- Sàng lọc A/B bằng ba cặp mỗi cấu hình, xen kẽ thứ tự AB/BA. Giữ thay đổi
  khi median Home phản hồi cải thiện vượt dao động baseline, ít nhất 2/3 cặp
  cùng chiều, không phát sinh lỗi. Nếu sát ngưỡng, tăng mẫu trước khi quyết định.
- Nghiệm thu đề xuất với 20 cặp mới. Báo riêng cold/warm, median, p95
  (mẫu thứ 19 sau khi sắp tăng), max, số lượt đạt và mọi timeout. Yêu cầu
  p95 ≤ 30 s cho cả hai nhóm, không lượt mất Home, crash host, OOM, watchdog
  UI hoặc mất stream trong 120 s sau xác nhận. Kiểm tra Settings và Files mở
  được rồi quay lại Home. Lượt lỗi không được bỏ khỏi báo cáo.
- Nếu thất bại, trả cấu hình thử về đối chứng, giữ log và báo mốc đầu tiên
  vượt ngân sách. Phân biệt rõ đạt frame đầu, Home hiển thị và Home phản hồi.
