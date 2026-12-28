# Điều tra tính nhất quán cache line của WebKit JIT

[English](webkit-jit-cacheline.md) | **Tiếng Việt**

## Bằng chứng và nguyên nhân đang kiểm tra

WebContent assert trong JSC::JITCode::dfg(); process thay thế fault khi xử lý
exception JavaScript, stack có frame mã JIT. Đây không phải lỗi phân giải DNS.
Không bỏ assertion hay kiểm tra chứng chỉ để làm trang qua.

Commpage kernel báo Cache64 và cache line 64 byte. QEMU user-mode max hiện có
CTR_EL0=0x80038003, tức I/D line 32 byte. Helper IC IVAU chỉ vô hiệu hóa đúng
line mô phỏng. Kiểm thử tự viết dùng hai ánh xạ shared RW/RX, hàm ở RX+32 và
bước cache maintenance 64 byte trả mã cũ ngay vòng hai. Đối chứng làm mới RX
theo bước runtime qua. Đây là sai lệch substrate tái hiện được; vẫn cần đối
chiếu Safari thật trước khi chốt nó giải quyết crash Google.

Thử nghiệm trước làm mới chỉ qua alias RW cũng thất bại nhưng là giới hạn alias
khác. Không nhầm nó với regression dùng địa chỉ RX và bước 64 byte đang sửa.

## Thiết kế, ranh giới và kiểm thử

Chiều phụ thuộc: cache-maintenance firmware → ngữ nghĩa ARM IC IVAU → invalidation
bản dịch QEMU. Sửa hình học CPU ảo ở L0; không tắt tối ưu JavaScript hoặc thêm
điều kiện riêng cho Safari trong ikernel.

| File | Trách nhiệm |
| --- | --- |
| translated_jit_cacheline_test.c trong tests/host/linux_x86 | Regression mã sinh tự viết, alias file và mremap, đối chứng bước runtime |
| tools/linux_x86/patches/qemu-10.2-cacheline-64.patch | Khớp I/D cache line user-mode max với commpage hiện có |
| scripts/test-linux-x86-translation.sh | Build/chạy regression cùng bộ substrate |
| docs/plans/linux-x86-host-kernel.md | Thứ tự apply và hợp đồng CPU/cache |

Không thêm class/API xuyên tầng. Patch áp dụng sau dcz-64, chỉ đổi I/D geometry
user-mode max. Giữ lựa chọn jump cache và độ phân giải cho đối chiếu thật. Không
reset các file bẩn khác trong checkout QEMU.

RED: compile warnings-as-errors, thấy RX+32 chạy mã cũ trước sửa, đối chứng
runtime qua. GREEN: cả hai loại backing, nhiều offset/vòng sau rebuild. Hồi quy:
DC ZVA, indirect dispatch/invalidation, mremap alias, network smoke; chạy toàn bộ
translation suite và tách lỗi nền đã biết. Sau đó chạy guest thật, tải Google
lặp lại, đếm fault/assert WebContent mới và kiểm soát bằng trang đơn giản/mạng.
Ghi đúng phạm vi, không tuyên bố ổn định toàn bộ từ một lần thử.

Auditor CodingPlan chưa hỗ trợ .c/.patch, không tính scan 0 file là qua; dùng
compiler, chạy thật và kiểm patch. Binary, metadata cache và ảnh chỉ ở build/
bị ignore. Chỉ đọc tham khảo hành vi, không chép mã Apple:
[WebKit ARM64 cache maintenance](https://github.com/WebKit/WebKit/blob/main/Source/JavaScriptCore/assembler/ARM64Assembler.h),
[Darwin cache control](https://github.com/apple-oss-distributions/libplatform/blob/main/src/cachecontrol/arm64/cache.s).

## Kết quả quan sát

Regression bước cố định RED ở cả hai backing; hai đối chứng runtime qua. Sau
patch cả bốn qua với I=D=64. Smoke Mach-O/network và 123 test Python Linux qua;
còn ba lỗi translation nền không liên quan. Đã boot guest và đối chiếu hash
binary thực. Không thấy fault/assert/termination WebContent mới trong cửa sổ
Safari được quan sát, nhưng Google hiện CAPTCHA nên chưa nghiệm thu nội dung/
reload bình thường. Cần người dùng hoàn tất challenge; chưa chốt ổn định toàn site.
