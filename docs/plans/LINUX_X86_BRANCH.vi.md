# Đồng bộ branch Linux

[English](LINUX_X86_BRANCH.md) | **Tiếng Việt**

Cập nhật hai bản ngôn ngữ cùng nhau khi thay đổi quy trình hoặc kết quả kiểm chứng.

## Vai trò của các branch

`linux` là branch phát triển Linux của `https://github.com/bit01vn/iDroid.git`
(remote `fork`). `origin` vẫn trỏ tới `https://github.com/tiann/iDroid`.
Branch mặc định upstream là `main`; không có `master` để merge.
Local `main` đã fast-forward tới `e3aeb396eed1347de1facd94cec3c09043c2ce0e`.
Checkpoint Linux là `port/linux-x86` tại `5f41acb8`.

Đợt đồng bộ merge 23 commit upstream vào lịch sử 43 commit Linux bằng merge
commit, không rebase Linux hoặc publish thay đổi lên `main`.
Commit merge `a2d7e95c` đã push thành công lên `fork/linux`; local `linux` track
`fork/linux`. Công việc này không push hoặc thay đổi `main` của fork.

## Giải quyết conflict và tương thích

- Giữ syscall dispatch và register adapters Linux cùng cơ chế inject launchdhook
  và hủy pthread upstream. Khi trạng thái hủy atomic yêu cầu, không restart syscall.
- Đặt toàn bộ native-window/AHB setup Android trong GPU-host dưới `__ANDROID__`.
  Giữ shared pool và shared-memory RPC mới upstream.
- Chấp nhận xóa package client/header installer cũ và host test theo đợt hợp nhất
  daemon upstream; phía Linux chỉ đổi cuối dòng ở các file này.
- Áp dụng patch Metal upstream trước patch restricted dual-source Linux. Runtime
  cache version là **2719**, tiếp sau upstream 2718, tránh dùng lại shader cache
  chưa có hành vi dịch Linux. Series xuất ra có 103 patch. Cả hai GPU series đã
  áp dụng/kiểm tra ở clone mới trong thư mục ignored; giữ nguyên `work/src/`,
  kể cả các thay đổi vendor chưa commit có sẵn.
- Khôi phục byte upstream cho 1390 file chỉ khác CRLF/LF; dùng LF upstream ở
  33 file dùng chung có thay đổi thực. Dọn nhiễu cuối dòng nhưng giữ hành vi
  Linux và file mode.

Hai fixture lỗi trước sửa: thứ tự executable host-wrapper thiếu năm test Linux
đã tồn tại; cache test từ chối CPU app overlay iPad đã được hỗ trợ. Bản sửa đầu
bổ sung executable mà giữ kiểm tra nghiêm thứ tự/exit/marker. Bản sau kiểm tra
chính xác overlay iPad, app-cache hỏng, xóa overlay cũ và phục hồi.

## Kiểm chứng tại checkpoint merge (`a2d7e95c`)

- Cross-build kernel ARM64 thành công ở `build/sync-main/kernel`.
- Binary mới chạy `scripts/idroid-x86 smoke`: `IDROID_HOST_KERNEL_MACHO_OK`.
- 14/14 platform tests native và test hủy pthread mới qua.
- 121 test Python và hai script viewer Node qua.
- Toàn bộ fwprep Go tests, `go vet` và host build qua.
- Metal2Vulkan runtime floor: 58 test qua với series đã merge/cache 2719.
- Cả hai kiểm tra nhất quán GPU source-series qua sau export cuối.
- GPU-host Linux syntax qua Clang với header đã merge.
- CodingPlan strict audit qua cho hai file fixture đã sửa.

Kết quả và giới hạn ở mục này thuộc checkpoint merge. Các bản sửa tiếp theo,
binary đã deploy và kiểm thử live nằm ở [handoff mới nhất](LINUX_X86_HANDOFF.vi.md).

GCC với `-Werror` báo `class-memaccess` tại khởi tạo header mới
`kernel/gpu_shm_rpc.h`; default GPU-host build bằng g++ chưa được xác minh xanh.
Fixture hủy pthread cũng cần Clang với bộ cờ cảnh báo này vì kết quả `write`
fortified bị bỏ qua. Đây là kiểm tra compiler, không phải bằng chứng guest lỗi.
Chưa build/deploy toàn bộ Rust GPU library/GPU-host mới, Android APK hoặc daemon
iOS. Host không có iOS SDK. Ba lỗi surface-suite đã ghi trước đó vẫn nằm ngoài
kết quả floor tests trên.

Không restart guest đang chạy hoặc deploy binary đã merge vào guest. Các số đo
Home/đóng app trước đây thuộc runtime trước merge, không chứng minh độ mượt hoặc
Settings watchdog sau merge. Raw log, firmware và build outputs vẫn ignored dưới
`build/sync-main/`.

## Quy trình đồng bộ tiếp theo

```sh
git switch main
git fetch origin
git merge --ff-only origin/main
git switch linux
git merge --no-ff main
# Xu ly conflict, build/test, cap nhat hai ban LINUX_X86_HANDOFF.
# Moi commit can git commit -s.
git push fork linux:linux
```

Sau lần publish đầu, `linux` track `fork/linux`. Fetch/merge upstream `main`
tường minh; không cấu hình pull Linux từ `main`, không force-push branch nào.
Thay đổi GPU patch phải theo `gpu/README.md`: commit trên source branch `idroid`
cô lập, autosquash fixup, rồi export qua `scripts/gpu-sources.sh save`.
