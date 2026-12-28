# Kế thừa mạng Linux và bố trí viewer

[English](linux-network-inheritance.md) | **Tiếng Việt**

## Phạm vi đã chốt

Guest tự dùng kết nối đang hoạt động của Linux; quản lý Ethernet/Wi-Fi trong
Linux. Không tự ngắt Ethernet, sửa route, scan/join mạng hay thêm bộ chọn Wi-Fi
trong guest. Giữ độ phân giải. Yêu cầu bổ sung: chuyển phím chức năng và Location
sang cạnh màn hình vì phần dưới bị khuất. Mỗi feature có commit Signed-off-by và
cập nhật handoff hai ngôn ngữ.

Host hiện dùng Ethernet, Wi-Fi chưa kết nối; DNS host hoạt động. Socket guest đã
dùng Linux. Root thiếu helper DNS iDroid và chưa có file network-v4 bên cạnh
root. Đây là phần tích hợp còn thiếu, chưa chứng minh là nguyên nhân duy nhất
Maps báo offline. Phải kiểm tra DNS/HTTPS trong guest riêng với mạng host.

## Feature 1: thanh điều khiển bên cạnh

page.html chỉ đổi presentation, giữ ID, handler và hợp đồng input. Grid hai cột
cao bằng viewport, guest fit nguyên ảnh, cột phải cuộn độc lập. Breakpoint hẹp
vẫn truy cập được nút. Kiểm tra ba script browser hiện có, đo hình học viewport
rộng/hẹp trong browser thật và xem ảnh. Không viết test chỉ lặp lại chuỗi CSS.

## Feature 2: tự kế thừa Internet Ethernet/Wi-Fi

Chiều phụ thuộc: composition/CLI → NetworkService → port NetworkSource,
NetworkSnapshotSink và value object NetworkSnapshot. Adapter Linux đọc hệ điều
hành/ghi file; domain/application không import D-Bus hay driver command. Giữ
package phẳng tương thích staging hiện tại.

| File trong idroid_web_panel | Class/trách nhiệm |
| --- | --- |
| network_snapshot.py | NetworkSnapshot bất biến: route IPv4, loại mạng, resolver |
| network_source.py | Port NetworkSource |
| network_snapshot_sink.py | Port NetworkSnapshotSink |
| linux_network_source.py | LinuxNetworkSource: route/source thực và chính sách resolver Linux |
| network_snapshot_publisher.py | NetworkSnapshotPublisher: POSIX lease, ghi atomic route/DNS/status |
| network_service.py | NetworkService: refresh hữu hạn, phân biệt lỗi đọc và offline |
| file_network_status_reader.py | FileNetworkStatusReader: đọc status có giới hạn và kiểm tra tuổi |

docker/host-network.py ghép adapter, xử lý thoát; PanelRuntime stage entrypoint;
LinuxSession quản lý vòng đời provider cùng kernel/viewer. web-panel.py/page.html
chỉ đọc trạng thái mạng qua API loopback.

Dùng lại network-v4: record 16 byte network order gồm IP, mask, gateway, flags.
Phải khớp source thực: bit 0 default, bit 2 transport known, bit 1 Wi-Fi, bit 4
wired, bits 8–31 host ifindex. Không gọi VPN/unknown là Ethernet hoặc Wi-Fi,
không tự đoán gateway. Có route chưa đồng nghĩa đã kiểm tra Internet.

Dùng network-dns và POSIX lock độc quyền network-dns.lock, không dùng flock vì
kernel kiểm bằng F_GETLK. Giữ chính sách /etc/resolv.conf, kể cả stub loopback
systemd-resolved; không hardcode DNS public hoặc lấy DNS card vật lý để vượt
resolver VPN. Không ghi lại snapshot trùng, khi mất route công bố snapshot rỗng.
Không xóa pathname lock đang có thể được process khác giữ. Publisher thứ hai
phải thất bại trước khi sửa dữ liệu.

Provider thuộc session, hoạt động cả khi không mở viewer, dừng theo rollback/
stop và giữ kiểm tra quyền sở hữu process. Status chỉ đọc, chỉ loopback, không
SSID/password và không gọi route host là Internet guest đã được xác nhận. Guest
vẫn dùng en0 ảo, không phải passthrough card Wi-Fi. Chỉ cài helper DNS của iDroid
từ APK local được phép dùng; đăng ký qua fwprep, không commit binary/firmware.

Ma trận test: Ethernet/Wi-Fi/VPN/direct/offline; sai source; dữ liệu lỗi/timeout;
byte order/flags; DNS stub và không fallback; bỏ snapshot trùng; atomic; lock
giữa process và release khi crash; cleanup; status cũ; HTTP từ xa bị chặn;
staging; startup/rollback/no-viewer. Đo thật trong khoảng người dùng tạm ngừng:
DNS libc và HTTPS guest độc lập, xác nhận underlay thực; ghi rõ nếu chưa thử
chuyển Wi-Fi vật lý.

## Vận hành và trạng thái đã kiểm tra

Session Linux mặc định chạy provider riêng, kể cả khi web-port=0. Cần cài helper
DNS của iDroid và đăng ký bằng fwprep; install-runtime chỉ stage công cụ host,
không tự cài binary guest. Không cần NAT, quyền root hay thay route để dùng
socket host. Khi Linux đổi mạng, provider cập nhật theo chu kỳ hai giây.

```sh
./scripts/idroid-x86 install-runtime
./scripts/idroid-x86 session start --root /path/to/root --gpu --host-location
# Kiểm tra Internet thật, dùng root/scratch tổng hợp riêng, không dừng guest:
python3 scripts/test-linux-network-guest.py
```

Probe cần aarch64-linux-gnu-as/objcopy và các binary host đã build; chủ động kết
nối example.com, không chạy mặc định trong unit suite. Nó chỉ xác nhận bridge
resolver/TCP443, không TLS hoặc libc. Tắt provider cho debug bằng
--no-host-network; khi publisher dừng/crash, DNS publication cũ không còn lease
hợp lệ và không được dùng làm DNS dự phòng. Khởi động lại session để cấp lại.

Boot hiện tại: Ethernet và trang example.com trong Safari đã kiểm tra. Wi-Fi
vật lý chưa thử; vẫn quản lý bằng Linux. WebKit còn crash với Google; chưa
chốt Maps, DNS libc riêng hoặc IPv6-only đã qua. Không gọi status route là
Internet đã xác minh. Sidebar không lộ SSID/password và không sửa mạng host.
