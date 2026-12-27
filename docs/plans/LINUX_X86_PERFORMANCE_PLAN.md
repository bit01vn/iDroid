# Kế hoạch cải thiện độ mượt iDroid Linux x86_64

**Phạm vi đề xuất** — Ubuntu native, iPad14,1, Home và ứng dụng hệ thống qua
web panel. Ưu tiên chạm có phản hồi, cuộn đều, mở app dùng được và duy trì
hiệu năng sau 30 phút. Đo WSL riêng nếu cần. Không thay đổi Android hay
giao thức panel trong đợt này. [Handoff](LINUX_X86_HANDOFF.md) giữ trạng thái triển khai.

## Cập nhật triển khai

Đã giữ nguyên guest 1488×2266 theo quyết định của người dùng. Bundle dự án
lấy từ APK beta chính thức có source lock khớp, kết hợp native GPU runtime đã
sửa capability selection, đã chạy guest lên Home với wallpaper. Thiếu Mac
không còn chặn lượt nghiệm thu này. Chi tiết phiên bản, test và số đo trong
[handoff](LINUX_X86_HANDOFF.md).

Các mốc tiếp theo dựa trên lượt GPU đầu gồm đo lại sau sửa CPU topology,
nghiệm thu Settings/Files trên kernel mới, rồi thu timeline touch → event
queue → guest render → server frame để tìm khoảng trễ còn lại. Stage nhận
RGBA/encode hiện chỉ khoảng 3.55/5.44 ms ở trung vị, trong khi proxy phản hồi
JPEG khoảng 308 ms. Chưa đủ căn cứ đổi presenter hoặc giảm chất lượng ảnh.
Cần đo lặp ít nhất ba lượt và chạy bền trước khi đổi mặc định cache.

## Triển khai resampling SIMD và review lifecycle

Prototype xen kẽ 32 lần mỗi bản trên 1488×2266 cho cùng JPEG từng byte,
median gradient 4.26 → 3.02 ms, noise 6.18 → 4.92 ms. Chỉ tối ưu thuật toán
bilinear nguyên hiện có, giữ kích thước guest/viewer, quality=82 và rounding.

| File | Trách nhiệm |
| --- | --- |
| `tools/panel/bilinear_row.h` | Resample một hàng RGB, scalar reference và SSE4.1; chọn bằng CPU capability |
| `tools/panel/native_encoder.cpp` | Chuẩn bị maps rồi gọi resampler, giữ nguyên ABI và libjpeg lifecycle |
| `tests/host/linux_x86/native_panel_resample_test.cpp` | So byte toàn buffer có guards, chiều lẻ, cạnh ảnh, weights 0–256 |
| `scripts/test_native_panel_encoder.py` | Compile/chạy fixture và test ABI/JPEG hiện có |
| `docker/idroid_web_panel/panel_bridge.py` | Publication atomically theo connection generation và nhãn backend chính xác |

Phụ thuộc encoder → resampling thuần, không phụ thuộc guest/kernel. Contract
row function nhận hai hàng RGBA, các map left/right/weight, vertical và số
pixel đầu ra; ghi đúng width×3 byte, bỏ alpha, không đọc ngoài pixel RGBA.
SSE4.1 chỉ chạy khi CPU hỗ trợ, các kiến trúc khác dùng scalar. Queue metrics
đo từ nhận xong RGBA tới bắt đầu/kết thúc encode bằng cùng monotonic clock. Sau test unit,
compile -Werror và audit, stage viewer rồi đo animation/chuyển app trên cùng
guest đang chạy. Tách số đo stage server khỏi input-to-glass của browser.

Lượt live sau stage chưa đủ điều kiện kết luận A/B animation vì locale đang
khởi tạo lại app và có watchdog Settings. Lượt tiếp theo phải có cửa sổ input
độc quyền, kiểm tra đúng cảnh từng bước và chờ app-ready thực trước input kế
(tối đa timeout ghi rõ), không dùng fixed 3 giây. Thu thêm runnable-wait, QoS
và stack của guest đang chạy để chọn tối ưu ở kernel thay vì chỉ encode.


## 1. Căn cứ và quyết định ban đầu

Đo một lượt trên host ở `a7caa90f` cùng thay đổi chưa commit, session STOPPED.
Dùng binary sẵn có. Có thể lặp lại từ thư mục gốc bằng hai lệnh sau.

```sh
python3 scripts/test_native_panel_encoder.py --benchmark
python3 scripts/probe_translation_cache.py --cache-mib 16 32 64
```

- 24 lần encode sau làm nóng, đầu vào 1488×2266. Trung vị Pillow 16,292 ms,
  C++ 4,283 ms. Nếu viewer đã dùng C++, không cộng lại mức tiết kiệm 12 ms này.
- Probe 131.000 khối mã ARM64 lặp trong một tiến trình Linux cho kết quả dưới đây.

| Cache mỗi tiến trình | Lượt 1 (ms) | Lượt 2 (ms) | Lượt 3 (ms) | PSS (KiB) |
| --- | ---: | ---: | ---: | ---: |
| 16 MiB | 407,020 | 406,533 | 420,649 | 40.942 |
| 32 MiB | 370,505 | 392,053 | 399,552 | 59.361 |
| 64 MiB | 418,079 | 5,455 | 4,602 | 59.850 |

64 MiB đáng thử với mã chạy lặp. Lượt đầu chưa có lợi rõ ràng. Không ngoại suy
sang thời gian mở ứng dụng hoặc nhân chênh lệch PSS với số tiến trình guest.
Giữ mặc định 16 MiB đến khi có số đo thật.

[Chẩn đoán trước](app-watchdog-diagnosis.md) xác nhận watchdog với Preferences.
Files mới có bằng chứng signal 9. Chưa rõ dịch mã, IPC, render hay nguyên nhân khác
chi phối thời gian chờ. GPU host chạy được vẫn chưa chứng minh guest dùng Metal.

## 2. Đo cùng kịch bản trước và sau

1. Ghi commit, diff liên quan, đường dẫn và Build ID binary thực chạy, cấu hình
   CPU/GPU, cache thực tế, encoder từ `/api/status`, phiên bản trình duyệt,
   độ phân giải và số viewer. Cố định một viewer, nguồn điện và tải nền.
   Tách boot đầu có migration khỏi boot thường. Không xóa Data giữa các lượt.
2. Sau khi Home ổn định 60 giây, đo đứng yên 60 giây, 20 lần vuốt qua lại
   cùng quãng đường, 20 lần chạm có phản hồi đã biết, mở Settings và Files
   mỗi app 5 lần. Tách lần đầu và mở lại. Ghi mọi lần lỗi và timeout.
3. Đo từ sự kiện chạm tới thay đổi hình ảnh **đúng vùng phản hồi** bằng video
   có dấu thời điểm chạm và màn hình trên cùng trục thời gian. Ghi tần số lấy mẫu
   và sai số. Loại vùng đồng hồ và widget. Nếu chỉ có log server, để trống
   độ trễ hiển thị. HTTP 200, PID và số JPEG gửi đi không thay thế được số đo này.
4. Ghi khoảng cách giữa khung hình thay đổi trong lúc vuốt, thời gian nhận RGBA,
   encode, gửi MJPEG, CPU từng tiến trình, tổng PSS, swap-in/out và memory PSI
   mỗi giây. Tách thời gian chờ dữ liệu đầu vào khỏi thời gian đọc payload.
   Lưu JSONL dưới `build/performance/<run>/`, chỉ lưu số đo, không lưu nội dung màn hình.
5. Chạy ít nhất 3 lượt mỗi cấu hình, đảo thứ tự A/B, chỉ đổi một biến.
   Báo cáo trung vị và p95 từng lượt, kèm số mẫu. So sánh lại trong 30 phút
   với cấu hình tốt nhất. Nếu độ dao động lớn hơn mức cải thiện thì đo thêm.

### Ngưỡng nghiệm thu đề xuất, hiệu chỉnh sau lượt đo gốc

| Kịch bản | Mục tiêu |
| --- | --- |
| Vuốt liên tục | p95 khoảng cách khung hiển thị ≤ 33,3 ms, dưới 1% khoảng cách > 100 ms. Không tính màn hình đứng yên |
| Chạm | p95 tới phản hồi nhìn thấy ≤ 100 ms, không mất nhấn, nhả hay hủy |
| Mở app | Mỗi app 5/5 lần hiện cửa sổ và nhận thao tác, ghi thời gian từng lần. Không có watchdog |
| Chạy 30 phút | Không tăng jetsam, không có vòng lặp restart, không swap liên tục. Tổng PSS trung vị tăng tối đa 10% so với cùng tải |
| Chọn thay đổi hiệu năng | Giảm ít nhất 15% p95 chỉ số mục tiêu hoặc đạt ngưỡng trên. Không làm chỉ số tương tác khác xấu hơn 5% hay giảm chất lượng ảnh |

## 3. Thứ tự triển khai và điều kiện chuyển bước

| Mốc | Việc thực hiện | Quyết định sau đo |
| --- | --- | --- |
| P0a · Đường cơ sở | Dùng runtime hiện có, xác minh cache 16 MiB và encoder. Đo Home và hai app theo mục 2. Bổ sung 18 test còn thiếu vào bước 5 của build | Nếu có lỗi khởi động, lưu log rồi xử lý đúng thành phần trước khi so sánh tốc độ |
| P0b · Mở app | Đối chiếu Build ID của kernel có log termination. Thu timeline tạo tiến trình, IPC gửi/nhận, chờ ulock, cửa sổ đầu, thao tác đầu và reason của từng app | Nếu Home mượt nhưng app treo, lần theo yêu cầu chưa được trả lời và tiến trình phục vụ. Tạo test tái hiện đúng ngữ nghĩa trước khi sửa. Giữ nguyên watchdog |
| P1 · Viewer | Kiểm thử cài lại có và không có encoder trong runtime tạm. So Pillow với C++ cùng nguồn. Đo độ trễ từng bước của PanelBridge | Nếu đã dùng C++ và encode nhỏ, chuyển sang cache. Chỉ tách luồng encode nếu đo thấy nhận frame bị dồn. Giới hạn một frame chờ, giữ frame mới nhất, không bỏ input hoặc POWER, hủy frame cũ sau reconnect |
| P2 · QEMU | So `--translation-cache-mib` 16, 32, 64 trên phiên riêng, cùng renderer. Kiểm tra argv thực của tiến trình con, CPU, PSS và PSI | Chọn mức nhỏ nhất đạt mục tiêu. Dừng thử mức cao nếu xuất hiện áp lực RAM hoặc jetsam. Trở về 16 MiB nếu không đạt |
| P3 · GPU | Test ICD có file nhưng không có thiết bị. Tôn trọng cấu hình tường minh. Kiểm tra thiết bị và transfer thực, xác minh bundle arm64e trong rootfs, theo dõi tạo context và submit từ guest | Chỉ so CPU với Metal khi cùng cảnh hiển thị đúng. Nếu thiếu bundle, đánh dấu bị chặn riêng và tiếp tục đo nhánh CPU. Chỉ xét presenter Wayland nếu đo được chi phí lớn của đường truyền hình ảnh |
| P4 · Hồi quy | Chạy lại toàn ma trận, thử viewer chậm, reconnect, stop/start và chạy bền. So sánh với P0a | Khôi phục từng tùy chọn cũ khi hồi quy. Ghi kết quả vào handoff trước khi đổi mặc định |

## 4. Thiết kế phần đo dự kiến theo CodingPlan

Dùng công cụ hiện có trước. Chỉ thêm thành phần còn thiếu sau khi kiểm kê P0a.
Luồng phụ thuộc là CLI → ca sử dụng → hợp đồng đo. Adapter đọc Linux và panel
triển khai hợp đồng. CLI khởi tạo adapter và truyền qua constructor.

| Đường dẫn dự kiến | Thành phần và trách nhiệm |
| --- | --- |
| `tools/linux_x86/domain/value_objects/performance_sample.py` | `PerformanceSample` giữ run, scenario, source, monotonic_ns, metric, value và unit. Giá trị thiếu ghi riêng lý do, không gán 0 |
| `tools/linux_x86/domain/ports/performance_sample_source.py` | `PerformanceSampleSource` cung cấp mẫu cho khoảng đo đã định |
| `tools/linux_x86/application/use_cases/summarize_performance_run.py` | `SummarizePerformanceRun` nhận nguồn mẫu, nhóm theo lượt và kịch bản, tính p50, p95, tỷ lệ giật và số lỗi |
| `tools/linux_x86/infrastructure/adapters/linux_process_sample_source.py` | `LinuxProcessSampleSource` đọc procfs, kiểm tra PID và thời điểm khởi tạo, xử lý tiến trình thoát giữa lượt |
| `docker/idroid_web_panel/panel_bridge.py`, `docker/web-panel.py` | `PanelBridge` ghi thời lượng nội bộ khi bật đo, HTTP xuất thống kê giới hạn bộ nhớ, giữ tương thích các trường status cũ |
| `scripts/measure_linux_x86.py` | CLI ghép nguồn đo và xuất báo cáo theo lượt. Mặc định chỉ đọc, không tự boot hay stop |

Không trừ thời điểm từ hai đồng hồ khác nhau. Thử bật/tắt đo trên cùng tải để
định lượng chi phí. Nếu p95 lệch quá 5%, giảm tần suất và đo lại.

### Ma trận kiểm thử

- **Unit** — mẫu rỗng, đơn vị sai, p95 với dữ liệu biết trước, frame trùng,
  tách thời gian idle, timeout và lỗi mở app.
- **Integration** — procfs giả có PID đổi, thiếu quyền đọc, encoder cũ, client
  chậm, mất kết nối, nhiều ICD và chọn tay. Cô lập runtime và state trong thư mục tạm.
- **Hồi quy** — chạy đầy đủ các bộ trong [handoff](LINUX_X86_HANDOFF.md),
  thêm test mới và audit CodingPlan strict. Với mỗi bug, ghi nguyên nhân,
  phạm vi ảnh hưởng, test thất bại trước sửa và kết quả sau sửa.
- **Guest** — dùng mục 2. Chỉ sửa kernel sau khi có bằng chứng và đối chiếu
  hành vi XNU. Không dùng số liệu probe để đánh dấu guest đạt.

Sau mỗi mốc cập nhật handoff với phiên bản, cấu hình, lệnh, kết quả A/B,
quyết định giữ hoặc hoàn tác, giới hạn còn lại và mốc tiếp theo.
