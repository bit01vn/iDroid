# Độ mượt ứng dụng trên Linux x86_64

Đề xuất ngày 2026-12-29, dựa trên HEAD `76aab695` và các ghi chú cục bộ
trong [handoff](LINUX_X86_HANDOFF.md) và [nhật ký](LINUX_X86_HANDOFF.vi.md).
Phạm vi đầu tiên là iPad14,1 trên Ubuntu x86_64, GPU bật, màn hình 60 Hz.
Đo riêng cửa sổ Linux và web localhost. Tách WSL, máy khác và tần số khác
thành bộ kết quả riêng. Chưa có kết quả nghiệm thu.

## Đích trải nghiệm

Mốc dưới đây là ngân sách đề xuất để ra quyết định. Muốn kết luận gần native,
đo thêm iPad thật cùng đời, bản OS, nội dung, tần số và đường vuốt bằng cùng
camera ngoài. Ghi rõ khác biệt thiết bị nhập. Yêu cầu đạt cả ngân sách và
p95 phản hồi, mở app không chậm hơn đối chứng quá 20% cho từng kịch bản.
Nếu thiếu đối chứng, chỉ báo mức đạt ngân sách.

| Tác vụ | Điểm đầu và cuối | Mục tiêu |
| --- | --- | --- |
| Chạm, kéo Home hoặc cuộn | Tiếp xúc đến chuyển động đúng vùng đầu tiên trên màn hình | p50 ≤50 ms, p95 ≤100 ms |
| Chuyển động liên tục | Khoảng giữa hai hình khác nhau thực sự hiển thị khi đang kéo | p95 ≤20 ms, p99 ≤33,4 ms, không khoảng nào >100 ms |
| Chuyển lại app còn sống | Chạm đến nội dung đúng và thao tác kiểm tra có phản hồi | p95 ≤500 ms |
| Mở tiến trình mới sau khi máy đã ổn định | Cùng phép đo, xác nhận tiến trình mới | p95 ≤1.500 ms |
| Độ tin cậy | Toàn bộ lượt đã phát đầu vào | 100% đúng đích, không mất touch-up, crash, watchdog hay treo |

Dùng camera ≥240 fps thấy cả tiếp xúc và màn hình, lưu số frame và sai số
lấy mẫu. Đo nhịp 60 Hz bằng timestamp trình chiếu nếu có, đối chiếu video
với dung sai một frame camera. Với web, thời điểm decode và requestAnimationFrame
chỉ dùng chẩn đoán. Tách thời gian chờ của công cụ kiểm tra tương tác.
Không tính đoạn đứng yên vào nhịp cuộn. Ghi cả số frame lặp và số lần lỡ
chu kỳ để tránh trường hợp bỏ frame mà thống kê vẫn đẹp.

## Bằng chứng quyết định thứ tự

- Bốn swipe đầu ghi nhận HID queue trong 0,119–1,343 ms nhưng JPEG đổi sau
  232,6–1.308 ms. Trace swap đã đầy trước thao tác. Chưa thể phân bổ khoảng trễ.
- Hai phiên 64/128 MiB có p95 JPEG 1.314/559,7 ms, widget khác trạng thái,
  không thấy capacity flush trong 20 swipe mỗi phiên. Không chọn cache từ đó.
- SpringBoard main dùng 4,84 giây CPU trong cửa sổ 6,685 giây có cả nghỉ.
  Chưa tách JIT, guest và host. Settings từng mở lại với PID mới.
- Prehit 7/7 entry tổng hợp chưa chứng minh tiết kiệm RAM hay cải thiện UI.
  Hai biến thể shared-clone và private-files còn lỗi theo handoff. Xác nhận
  lại trên đúng binary trước khi so sánh. Không bật shared TB mặc định.

## P1 — Làm cho mỗi lượt đo có thể kiểm chứng

1. Mở rộng [benchmark](../../scripts/benchmark_linux_x86_ipad.py) và tái sử dụng
   logic [swipe](../../scripts/measure_panel_swipes.py). Chụp mẫu cục bộ cho
   Home A/B, Settings General, Files Recents và app switcher. Khóa độ phân giải,
   ngôn ngữ, vị trí icon và dữ liệu. Che giờ, widget động, con trỏ.
2. Hiệu chỉnh ngưỡng bằng bộ ảnh độc lập có màn hình sai, ảnh đen và chuyển
   cảnh. Yêu cầu hai frame mới liên tiếp đúng đích, có khoảng cách đủ lớn
   với lựa chọn thứ hai. Trường hợp mơ hồ ghi unknown. Lưu timestamp frame
   đầu và thời điểm xác nhận riêng. Với UI tĩnh chỉ phát một frame, kiểm tra
   lại bằng thao tác có kết quả biết trước. Không đếm hai lần đọc cùng ảnh.
3. Bắt đầu thu trước input, giữ thu song song khi HTTP chặn. Dùng deadline
   monotonic toàn lượt 8 giây, giới hạn từng I/O theo thời gian còn lại.
   Lỗi Home, thiếu ảnh, sai đích hoặc timeout phải ghi kết quả rồi phục hồi
   mốc đầu. Dừng phiên nếu không phục hồi được. Không tự thay lượt lỗi.
4. Ghi PID và starttime trước/sau, kiểm tra đúng executable. Phân lớp resume,
   tiến trình mới, không rõ. Tách lần đầu sau boot khỏi mở lại. Không ép kill
   để tạo mẫu resume. Dùng cuộn một đoạn cố định rồi trả về để thử tương tác.
5. Test bằng dữ liệu tự tạo cho PID tái sử dụng, frame cũ, HTTP chậm, đích sai,
   mất kết nối, timeout và ảnh động ngoài vùng. Qua P1 khi mọi lỗi có nhãn,
   không có nhận sai trong bộ âm và kiểm tra tay khớp 10 lượt mỗi cảnh.

## P2 — Xác định khâu gây trễ

- Kiểm tra đường đi thực tế của từng viewer. Trong `kernel/iokit.cpp`, thay
  giới hạn log cố định bằng cửa sổ chẩn đoán có giới hạn, bật theo yêu cầu
  sau boot, có số mẫu rơi, tự đóng và mặc định tắt. Dùng bộ đệm hữu hạn,
  tránh I/O đồng bộ trên đường render. Test sau hơn 4.096 swap, mở lại cửa
  sổ, tràn bộ đệm và nhiều producer.
- Ghi các mốc có sẵn và đánh dấu mốc thiếu theo từng đường đi. Input nguồn →
  HID queued → swap queued → present return → nhận frame → encode → gửi →
  decode → trình chiếu. Present return chỉ xác nhận lời gọi đã trả về.
  Dùng ID sự kiện và frame nếu có, ghi quan hệ một-nhiều. Nếu chỉ ghép được
  theo thời gian, báo khoảng ước lượng và loại ghép mơ hồ khỏi phân tích nhân quả.
- Dùng nanosecond monotonic cùng miền trên host. Đồng bộ viewer bằng nhiều
  cặp ping trước/sau, báo sai số và drift. Nếu sai số >2 ms, chỉ tính delta
  trong từng miền. Không trừ trực tiếp timestamp camera, browser và kernel.
- Mỗi bản ghi có run, trial, scene, viewer, process generation, event, frame,
  clock, timestamp, outcome và lý do thiếu. Lưu JSONL thô, cấu hình và báo cáo
  trong `build/performance/`. Kiểm thử timestamp đảo, frame gộp và mất mẫu.
- Chạy 20 swipe mỗi đường với trace bật/tắt. Yêu cầu ≥95% lượt ghép được
  cho đoạn cần phân tích, không tràn và chênh p50/p95 do trace ≤5%. Nếu vượt,
  giảm lượng trace, đo lại. Chỉ dùng phiên tắt trace để chốt hiệu năng.
  Xếp hạng theo thời gian từng đoạn trên chính các lượt chậm nhất, không
  cộng các p95. Nếu thiếu quyền perf, dùng schedstat và bộ đếm TCG theo cửa
  sổ, giữ nguyên sysctl và ghi rõ phần CPU chưa phân loại.

## P3 — Lập đường cơ sở có thể lặp lại

1. Ghi SHA và diff, hash binary thực chạy, CPU, governor, nhiệt, GPU/driver,
   renderer, kích thước TB, affinity, ASLR bật, panel, độ phân giải, chất lượng
   ảnh, refresh, browser và số viewer. Giữ một viewer. Chờ migration xong,
   widget giống nhau và CPU ổn định 30 giây. Ghi thời gian chờ, loại phiên
   không đạt trước khi phát input.
2. Chạy riêng từng chuỗi với cùng tọa độ chuẩn hóa và thời lượng kéo 600 ms.
   Home A ↔ B, Home → Settings → cuộn → Home, Home → Files → cuộn → Home,
   Settings ↔ Files qua switcher. Thêm Safari cuộn trang tĩnh cục bộ sau khi
   nhóm đầu ổn định. Tách mạng Internet, CAPTCHA và video khỏi phép đo UI.
3. Mỗi cấu hình sàng lọc 20 lượt mỗi kịch bản. Nghiệm thu dùng ít nhất 5 cặp
   boot độc lập A/B xen kẽ AB và BA, ≥100 lượt mỗi lớp và viewer mỗi cấu hình,
   ≥1.000 khoảng hình cho p99. Nếu thiếu mẫu báo chưa đủ. Ghi thứ tự, seed,
   thời gian nghỉ và mọi lần khởi động lại.
4. Báo nearest-rank p50/p95/p99, n, tỷ lệ lỗi và timeout riêng, kết quả từng
   boot và khoảng tin cậy 95% bằng bootstrap theo cặp boot. Không gộp lớp.
   Đo PSS toàn cây gồm gpu-host và viewer, tách mapping JIT, file, shared,
   anonymous khi idle, tải và sau nghỉ. Ghi CPU, swap-in/out và áp lực bộ nhớ.
   Không suy ra RAM từ dung lượng file pool.

## P4 — Chọn đúng một thử nghiệm cho mỗi vòng

| Dấu hiệu từ P2 | Thử nghiệm nhỏ nhất | Điều kiện loại |
| --- | --- | --- |
| Chậm trước HID | Đo hàng đợi HTTP và nhịp gửi move, thử gộp move tồn đọng cùng contact | Sai thứ tự down/up, mất đa chạm hoặc thay quỹ đạo |
| HID → swap dài, runnable wait cao | So affinity hiện tại với scheduler mặc định, giữ nguyên cache | Audio giật, tiến trình nền thiếu CPU hoặc chỉ lợi trên một boot |
| HID → swap dài, CPU bận | Đếm lookup, dịch mới và flush theo lý do trên SpringBoard và app, chỉ đổi một tham số khi có tương quan | Giảm số lần dịch nhưng p95 không giảm hoặc tăng PSS quá ngưỡng |
| Swap → hiển thị dài trên cả hai viewer | Tách chờ fence, GPU RPC, copy và nhịp present, thử giới hạn frame chờ | Tearing, sai màu, mất frame cuối hoặc sai thứ tự fence |
| Chỉ web chậm | Đo riêng chuyển màu, resize, JPEG, socket và decode. Thử giữ frame mới nhất chưa encode cho client chậm | Sai pixel, giảm chất lượng, tăng trễ client nhanh hoặc rò thread |
| Chỉ mở mới chậm | Đo page fault, I/O và dịch mã từ exec đến frame đầu, A/B readahead nếu I/O chiếm ưu thế | Tăng áp lực RAM hoặc làm chậm resume |

Nhánh [shared TB](qemu-shared-translation-cache.md) chỉ mở khi đo thấy dịch
lặp giữa tiến trình nằm trên đường gây trễ. Trước live phải kiểm tra CPU model
khác nhau không dùng nhầm, signal/unwind đúng PC, SMC, fork, nhiều luồng,
flush, store hỏng và fallback private. So với binary private cùng nguồn,
giữ ASLR. Phân tích riêng ba lỗi substrate đã biết. Dừng nhánh nếu sai kết
quả hoặc không chứng minh được tính an toàn. Không chặn cải tiến viewer độc lập.

## Phân trách nhiệm theo SOLID

- **S** — Runner điều phối, bộ nhận diện cảnh chỉ phân loại, bộ thu trace chỉ
  ghi, bộ tổng hợp đọc dữ liệu offline. Không đưa thống kê vào ikernel.
- **O** — Thêm workload qua mô tả cảnh, thao tác và xác nhận. Thêm nguồn
  frame qua adapter ở công cụ đo, giữ nguyên thuật toán thống kê.
- **L** — Chạy cùng bộ test hợp đồng trên nguồn giả, web và viewer native.
  Nguồn thiếu timestamp hiển thị phải trả trạng thái thiếu, không thay bằng JPEG.
- **I** — Tách các giao diện nhỏ phát input, đọc frame, đọc danh tính tiến
  trình và đồng hồ. Phép tính percentile không phụ thuộc socket hoặc GPU.
- **D** — Truyền các hàm cần thiết vào runner ở CLI. Test dùng đồng hồ giả và
  replay. Chỉ tách module khi có trách nhiệm riêng, tận dụng encoder hiện có.

Tuân thủ [phân lớp](../layers.md), [links](../contracts/links.md) và
[GPU](../contracts/gpu.md). Viewer không đọc arena. Ưu tiên log hiện có.
Nếu cần đổi wire format, tách đề xuất tương thích và test host cũ trước.
Giữ ngữ nghĩa XNU và đường Android. Thay đổi GPU upstream theo quy trình
[GPU](../../gpu/README.md).

## P5 — Nghiệm thu, hoàn tác và bàn giao

- Chạy hai test P1 bên dưới trước mỗi vòng. Khi sửa panel chạy thêm
  `scripts/test_web_panel.py`, `scripts/test_web_panel_bridge.py` và
  `scripts/test_native_panel_encoder.py` bằng Python. Khi sửa translator chạy
  `sh scripts/test-linux-x86-translation.sh PATH_TO_QEMU` trên cả A và B,
  đính kèm danh sách khác biệt. Chạy thêm suite precache và shared RX cho
  nhánh tương ứng. Không bỏ qua lỗi mới.
- Chốt chỉ số chính trước A/B. Giữ thay đổi nếu p95 chính giảm ≥10%,
  khoảng tin cậy mức giảm nằm trên 0, p95 tác vụ khác và PSS không tăng quá
  5%, không có lỗi chức năng. Nếu nhiễu còn lớn, thêm cặp boot. Phân biệt
  một cải tiến cục bộ với đạt toàn bộ mục tiêu trải nghiệm.
- Chạy hỗn hợp 30 phút với audio, đổi app, cuộn, idle và kết nối lại viewer.
  Kiểm tra thread, FD, PSS sau nghỉ, lỗi hình và âm thanh. Khi có hồi quy,
  tắt thử nghiệm, khôi phục binary và cấu hình A theo hash, chạy lại smoke
  và 10 lượt tái hiện. Giữ dữ liệu để điều tra.
- Mỗi P1, P2, P3 và từng thử nghiệm P4 là một thay đổi có thể review riêng.
  Cập nhật cả hai handoff sau mỗi mốc, lần đo live, blocker hoặc rollback.
  Ghi ngày, SHA được đo, lệnh, môi trường, n, kết quả, đường dẫn báo cáo,
  giới hạn, quyết định và bước tiếp theo. Commit bằng `git commit -s`.
  Chỉ lưu mã và dữ liệu tổng hợp tự tạo trong Git. Giữ ảnh, trace, firmware
  và binary ngoài Git.

```sh
python3 scripts/test_measure_panel_swipes.py
python3 scripts/test_benchmark_linux_x86_ipad.py
```
