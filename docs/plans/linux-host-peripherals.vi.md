# Kế hoạch ngoại vi Linux và dịch ARM sang x86

[English](linux-host-peripherals.md) | **Tiếng Việt**

## Yêu cầu đã chốt

Giữ nguyên độ phân giải guest. Kết nối riêng bàn phím, chuột, camera và mic đã
gắn với máy Linux; Bluetooth là đường kết nối khác. Vị trí mặc định lấy từ dịch
vụ Linux và có chế độ nhập tọa độ thủ công bên ngoài guest. Yêu cầu này thay thế
lựa chọn chỉ nhập thủ công trước đó. Chỉ chia sẻ vị trí, camera và mic sau khi
bấm kết nối; có nút dừng rõ ràng. Không lưu tọa độ hay ghi vào log request.

## Hiện trạng và giới hạn

Máy có NetworkManager, BlueZ, GeoClue; Ethernet đang kết nối, Wi-Fi chưa kết nối,
có controller Bluetooth. GeoClue báo accuracy khả dụng bằng 0, chưa phải một bản
định vị. PipeWire có nguồn âm thanh; chưa thấy camera `/dev/videoN`. Đây là kết
quả kiểm kê host, chưa xác nhận ngoại vi hoạt động trong guest.

Tái sử dụng hợp đồng có sẵn: HID qua panel, Wi-Fi qua IDWF/IDWS, location qua
IDLC trên battery link. Battery link cần bản tin IDBT đầu tiên; giữ chính sách
pin AC desktop hiện tại và không gọi đó là số đo pin host. CoreLocation còn cần
daemon idroid-location có entitlement và được fwprep đăng ký. Gửi socket thành
công chưa chứng minh ứng dụng đã nhận vị trí.

Bluetooth và endpoint mic hiện có điều kiện chỉ dành cho iPhone; cần bằng chứng
firmware trước khi mở cho iPad. fwprep camera đã hỗ trợ profile iPad J310. Phải
đối chiếu provider với protocol trước khi cài runtime; không commit firmware.

## Thiết kế trước triển khai

Chiều phụ thuộc: HTTP/browser composition → application service → domain ports
và value object. Adapter Linux D-Bus/Unix socket thực thi port. Domain/application
không import SDK hệ điều hành. Mỗi file có một class chính.

| File trong docker/idroid_web_panel | Class / trách nhiệm |
| --- | --- |
| location_fix.py | LocationFix: tọa độ, accuracy, thời gian hợp lệ |
| location_source.py | LocationSource: cổng đọc vị trí |
| location_sink.py | LocationSink: cổng gửi vị trí |
| location_service.py | LocationService: trạng thái và đổi nguồn |
| geoclue_location_source.py | GeoClueLocationSource: kết nối D-Bus duy trì |
| battery_location_sink.py | BatteryLocationSink: IDBT/IDLC |
| page.html | Chọn Linux/thủ công, nhập tọa độ, dừng |

web-panel.py là composition root và ranh giới HTTP; LinuxSession quản lý vòng đời;
scripts/idroid-x86 ghép tham số socket. Giữ package phẳng để tương thích staging
atomic hiện có. HID/media/radio có service và port riêng khi triển khai tiếp.

Hợp đồng: WGS84 vĩ độ [-90,90], kinh độ [-180,180], accuracy hữu hạn dương theo
mét; timestamp CLOCK_BOOTTIME ns dương int64. Từ chối bool, NaN và vô cực. Vị trí
Linux giữ tuổi phép đo, không làm mới timestamp khi đọc lại cache; từ chối quá
30 giây hoặc lệch tương lai trên 5 giây. Thủ công chỉ đóng dấu thời gian lúc áp
dụng và có nhãn riêng. Không tự dùng dịch vụ định vị IP ngoài hệ thống.

Trạng thái: tắt → Linux chờ/quyền bị từ chối/chưa có fix/đang chia sẻ, hoặc tắt →
thủ công. Đổi nguồn tăng generation để bỏ kết quả D-Bus về muộn sau khi dừng.
I/O có timeout, retry hữu hạn từng lần. Dừng không gửi thêm vị trí; fix cũ trong
guest vẫn tồn tại và tăng tuổi vì protocol chưa có bản tin xóa vị trí.

API host cần bật rõ ràng, chỉ dùng listener và Host loopback hợp lệ, kiểm tra
JSON cùng origin. Docker remote không tự có quyền cảm biến. Tôn trọng quyền
GeoClue, không sửa allowlist hoặc mượn danh ứng dụng khác.

## Thứ tự và kiểm thử

1. Location: domain, adapter GeoClue/IDLC, điều khiển ngoài guest, nối session.
   Test biên tọa độ/thời gian, bool/NaN, đổi nguồn trong lúc đọc, dừng, mất dịch
   vụ, đúng bản tin 40/48 byte, reconnect, socket cùng UID, HTTP từ xa bị chặn,
   import từ runtime đã staging.
2. Bàn phím/chuột: HID vật lý, focus, nhả phím khi blur, detach/reconnect, quyền
   sở hữu input, con trỏ và bánh xe. Giữ Home/Wake, chuyển phím ít dùng vào More.
3. Wi-Fi/Bluetooth: kiểm kê và quản lý Linux riêng biệt; nối trạng thái/scan
   Wi-Fi. Không gọi Ethernet là Wi-Fi, không báo guest đã join/pair nếu chưa có.
4. Camera/mic: bật/tắt rõ ràng, buffer hữu hạn, test protocol bằng dữ liệu tự tạo,
   kiểm tra plugin/device. Chưa thể đo camera thật khi không có phần cứng;
   xác minh hỗ trợ mic iPad trước.
5. Thống nhất khoảng không thao tác trước restart/input tự động. Xác nhận quyền
   CoreLocation, đổi nguồn và từng ngoại vi độc lập; ghi rõ phần chưa kiểm tra.

## Nghiên cứu ARM → x86

Khả thi, nhưng QEMU hiện đã làm dịch động ARM64 sang x86. Thay bộ dịch còn phải
giữ syscall/signal/thread Linux, không chỉ đổi lệnh CPU.
[Tài liệu QEMU](https://www.qemu.org/docs/master/user/main.html).

| Dự án | Đánh giá |
| --- | --- |
| [Dynarmic snapshot](https://github.com/Gamer64ytb/dynarmic) | JIT ARMv8 có backend x86-64; ứng viên thử nghiệm CPU, cần audit dependency/license và ISA. Fork này chưa chứng minh upstream còn bảo trì. |
| [Arm2x86](https://github.com/gbfdhenr/Arm2x86) | Đúng chiều theo README; chưa xác minh build, độ đúng, tốc độ và license thực tế. |
| [Unicorn](https://github.com/unicorn-engine/unicorn) | Framework CPU, chưa thay toàn bộ Linux substrate; cần audit license từng phần. |
| [Box64](https://github.com/ptitSeb/box64), [FEX](https://github.com/FEX-Emu/FEX) | Chiều ngược x86 sang ARM, chỉ tham khảo thiết kế. |

Nếu thử DBT mới, đặt sau L0 và giữ QEMU đối chứng. Phải qua SIMD/FP, atomic và
memory ordering, counter, con trỏ tag, không gian địa chỉ lớn, fork/clone/exec,
signal, invalidation code và shared memory; sau đó mới đo app/animation/RAM cùng
điều kiện. Chưa thay runtime và chưa tuyên bố nhanh hơn; không nhập mã bên ngoài.
Adapter vị trí theo
[API GeoClue](https://www.freedesktop.org/software/geoclue/docs/gdbus-org.freedesktop.GeoClue2.Client.html).

## Vận hành location đã triển khai

Viewer mặc định vẫn tắt chia sẻ. Cài GeoClue và python3-dbus; desktop identity
riêng nằm tại `tools/linux_x86/idroid-linux.desktop`. Cần cài identity này vào
`~/.local/share/applications/` và có helper iDroid location được fwprep đăng ký
trong root trước khi xác nhận ứng dụng nhận vị trí. Khởi động session với:

```sh
./scripts/idroid-x86 session start --root /path/to/root --gpu --host-location
```

Mở mục Location bên dưới màn hình, chọn Linux system hoặc Manual coordinates,
rồi Connect location. Stop sharing ngừng cập nhật, không xóa fix đã mô phỏng
trong guest. Nút không thay đổi quyền riêng tư toàn cục Linux. Trong lần deploy
hiện tại, người dùng đã xác nhận bật Location Services; adapter hoạt động nhưng
Linux chưa có fix. Các test thủ công dùng tọa độ tự tạo trong môi trường độc lập.
