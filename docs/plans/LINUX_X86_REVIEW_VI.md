<!-- SPDX-License-Identifier: GPL-3.0-or-later -->

# Review iDroid Linux x86_64 và hướng đi sau F1.5

Phạm vi là nhánh `linux_amd64`, HEAD `d28139a0`. Đây là đánh giá kỹ thuật tại một commit, kèm đề xuất cho vòng thử nghiệm kế tiếp. Số liệu boot lấy từ các phiên đã ghi. Phần kiểm tra lại tại mục 5 chạy trên host, không khởi động lại iPadOS.

**Quyết định đề xuất** — Giữ private QEMU Y làm đối chứng và đường thực thi mặc định cho thí nghiệm Boot60. Tiếp tục C5 ở mức nghiên cứu. Sửa ba lỗi dịch đã tái hiện, đo độ phủ F1.6 trên guest, rồi mới quyết định chi phí tích hợp F2. Chưa có bằng chứng cho thấy C5 sẽ đưa Home A xuống 60 giây.

## 1. Đọc các tài liệu theo mục đích

| Câu hỏi | Nguồn cần đọc | Cách diễn giải |
|---|---|---|
| Trạng thái mới nhất là gì? | [Handoff, đầu file](LINUX_X86_HANDOFF.md#L1), [Phase F, mục 9.1](LINUX_X86_PHASE_F_BACKEND_FEASIBILITY.md#L122) | Ưu tiên checkpoint F1.1–F1.6. Dòng “bắt đầu từ S00” đã cũ. F1.6 còn thiếu dữ liệu. |
| Tại sao chọn user-mode? | [Layers](../layers.md), [host kernel](linux-x86-host-kernel.md), [substrate](../contracts/substrate.md), [syscall/IPC](LINUX_X86_SYSCALL_IPC_PROFILE.md) | Phần kiểm kê ban đầu trong host-kernel mô tả thời điểm trước khi có các bản vá. [MicroVM](LINUX_X86_MICROVM_ARCHITECTURE_PLAN.md) và [platform seam](LINUX_X86_PLATFORM_SEAM_ARCHITECTURE_PLAN.md) là các hướng kiến trúc khác. |
| Đo boot thế nào? | [Boot60](LINUX_X86_BOOT_60S.md), [kết quả từng lượt](LINUX_X86_BOOT_60S_PROFILE_RESULTS.md), [Phase E](LINUX_X86_PHASE_E_ARCHITECTURE.md) | Đối chiếu khóa thời gian trong JSON. [30s](LINUX_X86_BOOT_30S.md) là đề xuất cũ. [90s](LINUX_X86_BOOT_90S.md) lưu lịch sử đánh giá tương tác. |
| Có nên chia sẻ bản dịch giữa tiến trình? | [Shared translation](LINUX_X86_SHARED_TRANSLATION_ARCHITECTURE.md), [QEMU shared cache](qemu-shared-translation-cache.md), [handoff Z3](LINUX_X86_HANDOFF.md#L88) | Đọc kết quả thực nghiệm mới trước khi tái sử dụng thiết kế cũ. |
| Home hiện ra có đồng nghĩa ứng dụng mượt? | [Smoothness](linux-x86-smoothness.md), [P3](linux-x86-p3-protocol.md), [viewer](viewer-response-recovery.md), [GPU](../contracts/gpu.md), [host links](../contracts/links.md) | Tách thời gian khởi động, độ trễ thao tác, mở ứng dụng, tốc độ xuất hình và độ ổn định dài hạn. |

[Đồng bộ nhánh](LINUX_X86_BRANCH.md) nhắc tới `linux` và [hướng dẫn Ubuntu](UBUNTU_MIGRATION_GUIDE.md) nhắc tới `port/linux-x86`. Hai tên này thuộc các mốc trước. Với kết quả ở đây, nên đối chiếu cả commit lẫn hash binary QEMU.

## 2. Hệ thống đang chạy như thế nào?

1. [fwprep](../architecture.md#firmware-preparation-toolsfwprep) chuẩn bị firmware, shared cache, registry và Data. Trong phép đo Y, iPad đã qua migration. Overlay thử nghiệm chuyển registry từ pad-12 sang pad-13, giữ nguồn gốc để so sánh. Chi phí cài đặt lần đầu nằm ngoài phép đo.
2. [Launcher](../../scripts/idroid-x86) và [quản lý phiên](../../tools/linux_x86/linux_session.py) điều phối runtime, thư mục phiên và tiến trình host. Trên Android arm64, CPU chạy mã ARM trực tiếp. Trên Ubuntu x86_64, QEMU linux-user dịch cả ikernel arm64 lẫn phần user space của iPadOS sang x86_64. Host vẫn quản lý tiến trình Linux, bộ nhớ và lịch CPU.
3. Khi guest gọi `svc #0x80`, [bản vá dispatch](../../tools/linux_x86/patches/qemu-10.2-inclusive-syscall-dispatch.patch) xét vùng PC guest, chuyển qua SIGSYS tới [ikernel](../../kernel/signals.cpp). ikernel cung cấp hành vi BSD, Mach, IPC và IOKit. Các tiến trình dùng fork/COW và vùng nhớ chung cho trạng thái liên tiến trình. Lỗi khôi phục PC, thanh ghi hoặc ánh xạ có thể ảnh hưởng nhiều daemon.
4. Metal đi qua bundle guest, IOKit, reims-vgpu và metal2vulkan tới Vulkan của host. Panel nhận hình, encode, chuyển tới viewer và nhận input ngược lại. Frame đầu có thể chỉ là logo. Browser còn cần nhận, giải mã và hiển thị. Mỗi mốc cần đồng hồ và bằng chứng riêng.
5. C5 giữ QEMU TCG làm tầng 1 cho mã lạnh và trường hợp chưa hỗ trợ. Tầng 2 dự kiến ghép nhiều khối mã thường chạy nối tiếp, giảm số lần quay về QEMU tra cứu điểm đến. Lifter mới hiện chỉ được gọi trong tests và benchmark. Chưa có bộ chọn trace nóng hoặc đường thực thi này trong phiên Y.

## 3. Đích hiệu năng và khoảng cách thực tế

Đối chứng S00 gồm ba cặp cold/warm trên Ubuntu native, i5-13500, NVIDIA Vulkan, MemoryMax 16 GiB, CPUQuota 1600%, QEMU 10.2 private bản tối ưu cho host, TB foreground/background 384/80 MiB, surface 128 MiB. Quota là ngân sách CPU tương đương 16 CPU logic. Cold tạo overlay mới. Warm boot lại trên overlay của chính cặp đó. Cache host không bị xóa. Không dùng snapshot hay resume.

Đã đối chiếu sáu dòng trong `build/boot60/s00-summary.json` với [bảng kết quả](LINUX_X86_BOOT_60S_PROFILE_RESULTS.md). Đơn vị giây.

| Mốc | Cold median | Warm median | Ý nghĩa |
|---|---:|---:|---|
| F | 19,235 | 19,032 | Encode xong frame đầu |
| A | 83,349 | 73,121 | Observer xác nhận Home trang đầu |
| B | 91,915 | 76,689 | Xác nhận trang kế sau thao tác |
| U | 91,986 | 77,150 | Cận trên thời gian sẵn sàng theo observer |
| F → A | 64,218 | 54,177 | Median chênh lệch tính theo từng lượt |
| A → B | 8,566 | 3,854 | Gồm cả thời gian của quy trình quan sát và thao tác |

- **KPI 1** — Cả sáu lượt A dưới 90 giây. Cold còn thiếu 23,349 giây, tương đương 28,0% thời gian hiện tại. Warm còn thiếu 13,121 giây, tương đương 17,9%. Mốc tiếp theo là 80, 75, 70, 65 rồi 60 giây. Riêng F → A cold đã vượt 60 giây.
- **KPI 2** — A → B hướng tới 3 giây nếu khả thi. Cold Y02 mất 14,002 giây. Nên ghi riêng A → gửi input, input → frame đổi, frame đổi → B ổn định. Cải thiện sau A không giảm KPI 1.
- **KPI 3** — Theo dõi B, U và browser qua mỗi thay đổi. Cold U cao nhất 100,973 giây trên ba lượt. Mẫu này quá nhỏ để kết luận p95. [B02 cold](LINUX_X86_HANDOFF.md#L195) ghi browser A 87,808 giây, click 93,539 giây, B 96,964 giây, trong đó chờ người thao tác 5,731 giây. Đo bitmap giải mã chưa chứng minh thời điểm compositor trình bày lên màn hình.
- **Dịch vụ đầy đủ** — F01 cold/warm A là 87,362/73,355 giây. Hai bridge còn sống trước khi dừng. Để nghiệm thu trải nghiệm cần kiểm tra âm thanh thực, mạng thực, thao tác viewer, mở Settings/Files và theo dõi watchdog sau boot. Không gộp F01 vào S00.

## 4. Thời gian nằm ở đâu?

**Trước F.** [Phase E](LINUX_X86_PHASE_E_ARCHITECTURE.md) ghi E06 chạy launchd ở 0,700 giây, fsck tốn 0,209 giây, tạo SpringBoard ở 7,129 giây, backboardd ở 7,362 giây và encode ở 19,413 giây. Riêng Y07 kết nối panel ở 11,746 giây, phát hiện pipeline GPU khoảng 13,20 giây, encode ở 20,595 giây. Ước lượng pipeline dùng mtime và log UTC. Khoảng 7,40 giây đến F có cả công việc guest. Cần timestamp monotonic ngay tại nguồn trước khi quy phần này cho GPU.

**Từ F đến A.** P03 cold ghi luồng chính SpringBoard chạy CPU 37,88 giây, chờ được lập lịch 6,68 giây, còn 15,45 giây chưa phân loại trong phần có mẫu. Nhiều lần chờ ngắn, chỉ một major fault trong E03. Chưa thể quy toàn bộ phần dư cho IPC. D04 lấy mẫu CPU riêng cho thấy 62,62% trong QEMU C, 32,51% trong mã JIT và 4,87% ở phần khác. Riêng helper_lookup_tb_ptr chiếm 16,73%. Đây là tỷ lệ mẫu trên một luồng. Không nhân trực tiếp với thời gian boot để cam kết số giây tiết kiệm.

**Áp lực toàn hệ thống.** Y07 cold ghi 969,42 CPU-giây và 81,65 giây throttling cộng dồn trong cửa sổ F → A. Hai số này có thể vượt thời gian thực vì nhiều luồng chạy hoặc bị giới hạn cùng lúc. SpringBoard dùng khoảng 87,98 CPU-giây trên nhiều luồng, chronod 52,79, identityservicesd 49,79 và trustd 42,44. Tăng tốc daemon có thể giảm tranh chấp nhưng cần đo lại runqueue và A. Không cộng lợi ích toàn cgroup vào lợi ích luồng chính nếu chúng trùng nhau.

**Các thử nghiệm giúp loại trừ hướng kém hiệu quả**

| Thử nghiệm | Bằng chứng | Quyết định đề xuất |
|---|---|---|
| Async shared TB + Patch 22 | Frame đầu 58,93/72,20 giây cold/warm, Home vượt 180 giây. Chi phí tra cứu, ánh xạ và hạn chế nối khối vẫn lớn. | Giữ private Y. Chỉ mở lại khi có giả thuyết mới đo được. |
| Z1, Z2, Z3, PageFlagsCache | Không qua ngưỡng hoặc hồi quy. PageFlagsCache giảm cold U 1,11 giây nhưng tăng warm U 0,36 giây. | Lưu làm đối chứng lịch sử. |
| E02-JIT | Chèn lookup tại GOTO_PTR tăng cold A 2,33 giây. | Tránh suy luận một hàm nóng tự động là điểm tối ưu tốt. |
| E_WIDGETS_01, E_BG_01 | Cold A tăng 8,51 và 2,20 giây. Widget thử nghiệm còn giảm A → B trong khi A trễ hơn. | Đánh giá từng KPI riêng. Hạn chế dồn thêm việc lên E-core. |
| Syscall, asd | F02 ghi 4,906 CPU-giây cho thân syscall của nhiều luồng SpringBoard tại checkpoint. Y07 có 11 abort asd và 8,12 CPU-giây trên 8 PID đã ghi nhận. | Điều tra độ ổn định riêng. Chưa có căn cứ hứa giảm 23 giây từ hai phần này. |

Các kết quả sàng lọc một cặp đủ để quyết định chưa triển khai. Chúng chưa xác lập nguyên nhân duy nhất hoặc giới hạn lý thuyết của QEMU.

## 5. Kiểm tra lại mã tại HEAD

Đã chạy 57 test Python khớp `test_*boot60*.py`, 18 test collector C01, unit test C của lifter và một bài differential có 11 fixture. Tất cả qua với cấu hình bên dưới. Lần chạy mặc định của hai chương trình dùng sanitizer gặp lỗi môi trường ở bước LeakSanitizer. Khi chạy lại đã tắt kiểm tra rò bộ nhớ, vẫn bật AddressSanitizer và UBSan. Không xác nhận được leak trong lần review này.

Các lệnh chạy lại từ thư mục gốc, với QEMU Y đã build sẵn.

```bash
out=$(mktemp -d)
python3 -m unittest discover -s scripts -p 'test_*boot60*.py'
python3 scripts/test_collect_cgroup_process_cpu.py
gcc -Wall -Wextra -Werror -fsanitize=undefined,address \
  tests/host/linux_x86/test_a64_trace_lifter.c \
  tests/host/linux_x86/a64_trace_lifter.c -o "$out/unit"
ASAN_OPTIONS=detect_leaks=0 "$out/unit"
ASAN_OPTIONS=detect_leaks=0 python3 tests/host/linux_x86/test_a64_diff_qemu.py
python3 scripts/bench_tier2_f1.py --iters 5 --out-dir "$out" --json-out "$out/result.json"
```

[Benchmark F1.3](../../scripts/bench_tier2_f1.py) chạy xen kẽ 5 lượt, một process, -O2, QEMU SHA-256 `fc15fabd587d2c9a62f6048c7683cc5187a2c05fdb089add73a8d9238477f080`. Median tính bằng giây, hệ số so với QEMU.

| Bài đo | Native x86 | QEMU Y | JIT viết tay | Lifter tự động |
|---|---:|---:|---:|---:|
| int_direct | 0,060875 | 0,088670 | 0,063734 (1,39×) | 0,076683 (1,16×) |
| calls | 0,035793 | 0,582862 | 0,037231 (15,66×) | 0,077468 (7,52×) |
| indirect | 0,020679 | 0,398358 | 0,029518 (13,50×) | Chưa có bài throughput tự động |

[Lifter PoC](../../tests/host/linux_x86/a64_trace_lifter_poc.c) dùng các mảng lệnh cố định, stack thử nghiệm và số vòng lặp rất lớn. Hai trace sinh tổng cộng 1.488 byte với median 20,24 µs cho cả thao tác biên dịch và đổi quyền trang. Con số 7,52× gần 7,44× trong handoff. Cần đo lại sau khi thêm kiểm tra đích RET, xử lý lỗi và đồng bộ trạng thái. [JIT viết tay](../../tests/host/linux_x86/tier2_trace_poc.c) cho thấy tiềm năng của riêng fixture. Tỷ lệ này chưa tính chi phí nhận diện đoạn nóng và thoát về QEMU trên guest.

### Ba lỗi tái hiện ngoài 11 fixture

Mức ưu tiên cao đối với F2. Cả ba trả về `TRACE_OK` tại HEAD. Phạm vi ảnh hưởng đã xác định là PoC. Không có cơ sở quy lỗi boot Y cho các lỗi này. Đã dùng probe tạm gọi hàm `lift_a64_trace` và chạy chuỗi lệnh tương ứng trên QEMU Y để đối chiếu hành vi.

| Lỗi | Đầu vào tái hiện với PC đầu 0x1000 | Kết quả thực tế và kỳ vọng | Cách sửa đề xuất |
|---|---|---|---|
| [BLR X30](../../tests/host/linux_x86/a64_trace_lifter.c#L420) ghi LR quá sớm | x30=0x3000, chạy `blr x30` | PC=0x1004, LR=0x1004. Đích phải là 0x3000 và LR mới là 0x1004. | Đọc đích vào thanh ghi tạm trước khi ghi LR. Thêm test so sánh PC và LR ở thời điểm thoát. |
| [MOV đọc XZR](../../tests/host/linux_x86/a64_trace_lifter.c#L296) thành SP | SP=0x4000, chạy `mov x0,xzr`, `ret` | x0=0x4000, kỳ vọng 0. | Phân loại toán hạng 31 theo từng dạng lệnh. Đọc XZR trả 0, ghi XZR bỏ kết quả. Giữ SP ở dạng cho phép. Kiểm tra cả CMP, CBZ, ALU, load/store. |
| [RET sau BL](../../tests/host/linux_x86/a64_trace_lifter.c#L559) dùng địa chỉ tĩnh | x0=0x2000, lần lượt `bl 0x100c`, `mov x0,#1`, `ret`, `add x30,x0,#4`, `ret` | Callee đặt LR=0x2004. PoC vẫn chạy tiếp tại 0x1004, làm x0=1. Phải chuyển tới 0x2004 với x0=0x2000. | So LR thật với đích dự đoán tại runtime. Khi khác, lưu PC và thoát về dispatcher. Nếu chưa có cơ chế này thì từ chối trace không thể chứng minh an toàn. |

**Giới hạn kiểm thử.** [Differential](../../tests/host/linux_x86/test_a64_diff_qemu.py#L68) so x0–x15, x18–x28, độ lệch SP và một phần hash stack. Ba trường hợp bỏ qua hash vì LR của oracle khác sentinel. Mười mẫu khớp, một mẫu được từ chối đúng. [Harness](../../tests/host/linux_x86/diff_lifter_host.c#L83) suy ra một số lần return từ exit_reason tĩnh và PC cũ. [GuestState](../../tests/host/linux_x86/a64_trace_lifter.h#L15) chỉ có Z thay cho NZCV đầy đủ. Cần bổ sung quan sát PC, x29, x30, trạng thái cờ được hỗ trợ và lý do thoát thực tế trên từng đường chạy. Với mã chưa hỗ trợ, lựa chọn an toàn là trả về tầng 1 trước khi làm thay đổi trạng thái guest.

## 6. F1.6 cần trả lời câu hỏi gì?

Mục tiêu là xác định bao nhiêu **giây thực trên đường quyết định thời điểm Home A** có thể tăng tốc. Tỷ lệ opcode được nhận diện, số block nóng và tổng CPU-giây là các chỉ báo trung gian.

Dùng mô hình đơn giản của [Phase F](LINUX_X86_PHASE_F_BACKEND_FEASIBILITY.md#L69) với mốc lập kế hoạch 85 giây cold. Gọi E là số giây đủ điều kiện, S là hệ số tăng tốc trên phần đó, H là chi phí bổ sung theo thời gian thực.

```text
A_mới = A_gốc − E × (1 − 1/S) + H
E_cần = (A_gốc − mục_tiêu + H) / (1 − 1/S)
```

| Mục tiêu | E cần khi S=3×, H=1 s | E cần khi S=7×, H=1 s |
|---|---:|---:|
| 80 s | 9,00 s | 7,00 s |
| 75 s | 16,50 s | 12,83 s |
| 70 s | 24,00 s | 18,67 s |
| 65 s | 31,50 s | 24,50 s |
| 60 s | 39,00 s | 30,33 s |

Nếu dùng median S00 thay cho 85 giây, ở 7× và H=1 giây cần khoảng 28,41 giây cold và 16,47 giây warm. Nếu chỉ tìm được 15 giây trên mốc 85 giây thì ngay cả 7× cũng chỉ dự báo 73,14 giây. So với khoảng 37,88 giây CPU luồng chính P03 cold, 30,33 giây tương đương khoảng 80% nếu chỉ dựa vào luồng này. Đây là phép kiểm tra tính khả thi giữa các lượt, chưa phải tỷ lệ đã đo.

### Thiết kế phép đo đề xuất

1. **Cố định đối chứng.** Giữ hash Y, cấu hình TB, quota, RAM, registry, GPU, dịch vụ và nguồn Data. Đánh dấu riêng binary có profiler. Ghi cả trạng thái CPU host, shader cache và các thời điểm monotonic. Không thay đổi launcher mặc định.
2. **Đo chi phí của chính profiler.** Thêm bộ đếm mặc định tắt ở QEMU nghiên cứu. Chạy xen kẽ Y, bản có instrumentation tắt và bản bật. Bắt đầu với ba cặp cold/warm mỗi cấu hình. Nếu độ lệch A vượt ngưỡng sàng lọc 3%, điều tra tải nền, giảm tần suất và lặp lại. Ghi từng lượt, không loại kết quả chậm tùy ý.
3. **Tách cửa sổ và tiến trình.** Tách t0 → F, F → A, A → B. Bắt đầu từ luồng chính SpringBoard, rồi các luồng khác, backboardd, chronod, identityservicesd, trustd và widget. Nhận diện bằng PID, thời điểm sinh tiến trình và TID. Phân biệt thời gian guest, ikernel, helper QEMU, dịch mã, chờ CPU và phần chưa xác định.
4. **Đếm động thay vì chỉ đếm lúc biên dịch.** Ghi số lần thực thi block, cạnh giữa block, tần suất BL/RET/BR/BLR, số đích khác nhau, tỷ lệ trúng top-1/2/4, mức khớp LR thật, số lần dùng lại sau ngưỡng nóng và số lần invalidation. Đo cả tỷ lệ mất mẫu. Kiểm tra bộ đếm có bỏ sót block nối trực tiếp hay không.
5. **Ước lượng độ phủ bảo thủ.** Chạy nhận diện tập lệnh được hỗ trợ ở chế độ chỉ đo. Tách lệnh bị từ chối, lệnh chưa kiểm chứng, điểm không thể khôi phục trạng thái và trace bị cắt sớm. Báo cáo tỷ trọng theo thời gian CPU lấy mẫu bên cạnh số lệnh. Chỉ tính lượt tái sử dụng sau khi đã trả chi phí biên dịch. Lưu thống kê tổng hợp, tránh đưa mã firmware hoặc dữ liệu trích xuất vào git.
6. **Đo chi phí và đối chiếu.** Dùng phân bố đích thực để làm fixture tổng hợp cho inline cache. Đo riêng hit, miss, quay về QEMU, compile, bộ nhớ mã và invalidation. Với nhiều nhóm trace, tính tổng tiết kiệm từng nhóm không chồng lấn. Không gán 7,52× cho cả indirect, SIMD và ALU. Nêu khoảng thấp, trung tâm, cao và phần chưa đủ dữ liệu.
7. **Ra quyết định.** Nếu ngay cả kịch bản lạc quan cũng không qua được 80 giây, dừng mở rộng C5 ở phạm vi hiện tại. Nếu chỉ đủ 80–75 giây, ghi đúng mục tiêu trung gian và xác định phần thiếu. Chỉ cân nhắc thử nghiệm live khi đã qua kiểm tra đúng đắn, có số đo tự động cho cả calls và indirect, và có dự báo sau chi phí đủ đáng thử.

## 7. Thứ tự công việc đề xuất

| Mức | Hạng mục | Điều kiện hoàn thành |
|---|---|---|
| P0 | Thêm regression cho ba lỗi trên, sửa hoặc từ chối lệnh chưa an toàn | Tái hiện đỏ trước sửa, chạy lại xanh với QEMU oracle, kiểm tra sanitizer và đo lại F1.3 |
| P0 | Tách kết quả KPI trong reporter | Có kết quả riêng cho A, A → B, U, browser và health. Test ngưỡng 60 giây, +1 ns, thiếu A/B, A qua nhưng U trượt và health không xác định |
| P1 | F1.6 chỉ đo, không thực thi mã Tier-2 trong guest | Có độ phủ động, sai số đo, phân bố đích và bảng E/S/H cho cold/warm |
| P1 | Hoàn thiện benchmark indirect tự động | So QEMU Y cùng đầu vào, kết quả và số vòng lặp. Đo monomorphic, bimorphic, nhiều đích và nhánh trượt cache. Kiểm tra ngưỡng 3× riêng cho calls và indirect |
| P2 | Thiết kế hợp đồng F2, giữ tắt mặc định | Có bản đồ PC host → guest, khôi phục CPUARMState và NZCV, tín hiệu, fault, SIGSYS, invalidation mọi trang liên quan, fork/COW, W^X, giới hạn RAM và đường về Tier-1 |
| P2 | F3 và trải nghiệm phiên | Điều tra asd, bổ sung mốc GPU monotonic, so sánh watchdog, jetsam, OOM, mạng, âm thanh, Settings/Files, thao tác và soak sau B |

### Những điểm cần đồng bộ trong tài liệu và công cụ

- [Handoff](LINUX_X86_HANDOFF.md#L3) vẫn hướng tới bắt đầu S00. [Phase F mục 12–13](LINUX_X86_PHASE_F_BACKEND_FEASIBILITY.md#L151) còn mô tả F1 như việc sắp làm. Nên ghi riêng trạng thái PoC viết tay, lifter tự động, độ phủ guest và tích hợp runtime. Mốc PASS chỉ nên gắn với fixture đã chạy.
- [Boot60 mục 1](LINUX_X86_BOOT_60S.md#L10) và [report_boot60.py](../../scripts/report_boot60.py#L96) dùng U để chấm 60 giây. Giữ phép đo này để bảo toàn lịch sử. Nếu A=59 giây và U=65 giây thì KPI 1 đạt về thời gian, toàn phiên vẫn trượt. Kết quả sức khỏe phải được trình bày độc lập.
- [Phase F mục 4](LINUX_X86_PHASE_F_BACKEND_FEASIBILITY.md#L44) ghi F → A của Y07 là 64,02 giây, trong khi 85,604 − 20,595 = 65,009 giây. Nếu 64,02 là thời lượng mẫu được phủ, cần ghi cả hai mẫu số và độ phủ. Tương tự, 97,85 CPU-giây chia cho toàn bộ 14 giây là 6,99 CPU, khác 7,5 trong tài liệu. Chưa đủ cơ sở kết luận bộ đếm sai.
- Nên lưu cùng mỗi báo cáo commit, hash binary, tham số, mốc thời gian, số mẫu hợp lệ và lý do loại mẫu. Các đường dẫn /tmp trong handoff không bảo đảm còn tồn tại trên máy khác.

**Kết luận** — Bản port đã có bằng chứng boot và chuyển trang trên cấu hình tham chiếu. Rủi ro kỹ thuật lớn nhất của C5 là dịch đúng khi rời đường chạy dự đoán. Rủi ro hiệu năng lớn nhất là chỉ một phần nhỏ thời gian thực được hưởng lợi. Việc tiếp theo có giá trị nhất là đo hai rủi ro này trước khi thay đổi runtime.
