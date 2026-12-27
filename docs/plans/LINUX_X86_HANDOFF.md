# iDroid Linux `x86_64` Port — Progress & Handoff

> Chẩn đoán tiếp theo xác nhận **Preferences bị watchdog**: RunningBoard gọi
> `terminate_with_payload(370, 0xa, 0x8badf00d, 0)`. Stack cho thấy luồng chính
> chờ ulock/libdispatch trong khởi tạo UIKit và luồng khác chờ IPC
> BoardServices/UIKitServices. Chưa xác định nguyên nhân khiến yêu cầu không
> hoàn tất; chưa có bản sửa mở app được xác minh. Đã sửa C++ để log thường giữ
> namespace/code thay vì chỉ “signal 9”, test native/ARM64 và build kernel qua,
> nhưng chưa áp dụng kernel vào phiên đang chạy. Xem
> [app-watchdog-diagnosis.md](app-watchdog-diagnosis.md). Mọi cấu hình log tạm đã
> được khôi phục và viewer 8081 đang hiển thị Home.

> Kiểm tra tiếp nối trên phiên chạy lúc 06:55–07:02 UTC cho thấy thông tin
> “0 fault / mở app bình thường” bên dưới chưa đủ để kết luận trạng thái hiện tại.
> Viewer mới xác nhận ban đầu là logo Apple, sau đó Home xuất hiện. Settings và
> Files đều tạo tiến trình nhưng không hiện cửa sổ rồi bị RunningBoard kết thúc
> bằng signal 9. Chưa xác định nguyên nhân render/watchdog/cache.
>
> Đã sửa đóng gói viewer ext4 (package Python, HTML, C++ library), thay file nguyên
> tử và lỗi tùy chọn cache bị lệnh cuối ép về 16 MiB. Viewer phụ 8081, PID 54113,
> đang chạy từ ext4 và báo `encoder=cpp`. Mặc định cache vẫn 16 MiB. Xem
> [panel-runtime-packaging.md](panel-runtime-packaging.md) cho test, ảnh và sự cố
> test staging đã được khôi phục. Phiên guest không khởi động lại trong lượt này.

- **Branch:** `port/linux-x86` (tách từ `main`)
- **Kiến trúc hiện tại:** Chạy trực tiếp `ikernel` (`arm64`) trên **host Linux `x86_64` kernel (Ubuntu 24.04 WSL 2)** thông qua patched `qemu-aarch64` (user-mode, **không cần ARM64 VM**) + Pre-thread native `x86_64` `exec-validation-helper`, đi kèm CLI kiểu Waydroid ([idroid-x86](../../scripts/idroid-x86)). Toàn bộ runtime binaries được tự động stage sang **WSL native ext4** (`~/.local/share/idroid-x86/runtime/bin`) để tránh hoàn toàn độ trễ 9P/DrvFs của `/mnt/c`.
- **Chuẩn code:** `CodingPlan` Clean Architecture + SOLID (`audit_solid_and_completeness.py --strict --fail-on-warn`: 0 errors, 0 warnings), mọi commit có DCO `Signed-off-by:`.
- **Trạng thái live mới nhất:** iPadOS `27.2.1` (`iPad14,1` / `24B156`) đã boot sạch **0 fault, 0 jetsam thrash** tới **Home Screen đầy đủ** (`1488×2266`, Clock/News/Weather widgets, FaceTime, Files, Reminders, Maps, Settings, Safari, Dock đầy đủ), RAM vật lý thực tế (Total PSS) **3.68 GiB** đúng ngân sách 4 GiB của iPad mini 6 thật (giảm từ `11.33 GiB` + `3.8 GiB` swap).

---

## 1. Các mốc đã hoàn thành & commit sạch (`git log main..HEAD`)

| Mốc | Commit | Nội dung chính | Trạng thái kiểm chứng |
| --- | --- | --- | --- |
| **M1** | `c5e3f59d` | L0/L1 Platform Seam chuẩn SOLID (`kernel/platform/**`, 18 files) + 14 C++20 host tests (`tests/host/platform/**`) | 14/14 C++20 `ctest` PASS (Clang 23 Win + GCC 13.3 Linux), SOLID audit 0 err / 0 warn |
| **M2** | `e4ba9029` | `LinuxArm64UcontextAdapter`, `tools/linux_x86/**` orchestrator (13 Python tests), và [build-linux-x86.sh](../../scripts/build-linux-x86.sh) | 13/13 Python `unittest` PASS, `aarch64-linux-gnu-g++` check PASS |
| **M3** | `9229d1d7` | Nối platform seam vào `kernel/trap.cpp` & `kernel/commpage.h`; thêm cờ target CPU (`-ldar`, `-nopauth`, `-nolse2`, `-softpacga`) và `-ikernel none` vào `tools/fwprep` | Linux `x86_64` + Linux `arm64` + Android NDK 30 `arm64-v8a` `[57/57]` + Go tests PASS |
| **M4** | `f51a1fd8` | Inclusive `--syscall-user-dispatch` ([qemu-10.2-inclusive-syscall-dispatch.patch](../../tools/linux_x86/patches/qemu-10.2-inclusive-syscall-dispatch.patch)) + Pre-thread `exec-validation-service` (`kernel/exec_validation_*`, `tools/exec_validation_server.cpp`) | [test-exec-validation-service.sh](../../scripts/test-exec-validation-service.sh) PASS (native + translated + proc validator RED/GREEN) |
| **M5** | `9342678b` | CLI kiểu Waydroid [idroid-x86](../../scripts/idroid-x86) + clean-room `arm64e` Mach-O smoke test (`SyntheticMachoFixtureWriterAdapter`, 17 Python tests) | Live `./scripts/idroid-x86 smoke` PASS (`IDROID_HOST_KERNEL_MACHO_OK pid=100`, `exit 0`) |
| **M6** | `fabc1af6` | Thêm [idroid-x86-ikernel](../../scripts/idroid-x86-ikernel) + `idroid-x86 init --ipsw`; fix QEMU 10.2.0 `plugins/core.c:292` bằng `--disable-plugins` và `-cpu max,pauth=off` | Cài IPSW `iPad14,1` (`24B156`) trong `1m16s` (chạy `/sbin/newfs_apfs` thật trong `1.225s`); boot `launchd` → `fsck` → 20+ daemons |
| **M7** | `87198869` | Fix 2 root causes chặn boot GUI bằng 2 patch QEMU 10.2.0 ([qemu-10.2-process-vm-rw.patch](../../tools/linux_x86/patches/qemu-10.2-process-vm-rw.patch) + [qemu-10.2-dcz-64.patch](../../tools/linux_x86/patches/qemu-10.2-dcz-64.patch)) + 2 regression tests (`translated_process_vm_rw_test.c`, `translated_dcz_blocksize_test.c`) | **ZERO FAULTS** toàn hệ thống iPadOS 27.2.1; `backboardd` mở `127.0.0.1:27042` và đẩy live Home Screen **1488×2266** (1,463+ frames) lên `http://127.0.0.1:8080` |
| **M8** | `ec1fcc50` | Đồng bộ `_COMM_PAGE_MEMORY_SIZE` (`0x038`) về `4 GiB` thật (`identity::physical_memory_bytes()`), thêm `device_memory::effective_pressure_kb`, và siết `-tb-size 16` (16 MiB TCG JIT cache/tiến trình) | `DEVICE_MEMORY_PROFILE_OK` + `smoke` PASS; RAM thực tế giảm từ **11.33 GiB** xuống **3.15–3.68 GiB** (swap `75 MiB`) |
| **M9** | `ae8b2f4b` | Tự động stage toàn bộ runtime binaries (`qemu-aarch64`, `ikernel`, `exec-validation-helper`, `fwprep`, `web-panel.py`) sang WSL native ext4 (`~/.local/share/idroid-x86/runtime/bin`, lệnh `idroid-x86 install-runtime`); fix jetsam level-0 thrashing trong `kernel/proc.cpp` (scale áp lực 4 GiB theo tỷ lệ host availability thay vì cộng gộp overhead JIT QEMU làm `avail_kb = 0` và giết `containermanagerd_system` / chặn mở app) | 100% tiến trình chạy từ `/home/bit01/.local/share/idroid-x86/runtime/bin`; **0 fault, 0 jetsam thrash**, Total PSS **3.68 GiB** (78 tiến trình), host WSL còn `11 GiB` available |
| **M10** | `fbceaa57` | Port & build host GPU stack cho Linux `x86_64`: `libreims_vgpu.so` (188M, fix sysroot `EGL` + `libdecor-0` cho `sdl3-sys`), `reims-vgpu-compile` (14M), và [gpu-host](../../gpu/host/gpu-host.cpp) (6.2M, tách `#ifdef __ANDROID__` khỏi [display_out.hpp](../../gpu/host/display_out.hpp)) qua [build-linux-gpu-host.sh](../../scripts/build-linux-gpu-host.sh) | `reims-device-direct` (`REIMS_CREATE status=0`) và `gpu-host -v --surface-ram 128` (`wire 3, region 1024 MiB, listening`) PASS trên `llvmpipe` (Vulkan 1.4.318) |
| **M11** | `3bd6cb1e` | Nối `--gpu` và `--surface-ram` vào [linux_session.py](../../tools/linux_x86/linux_session.py) + [idroid-x86](../../scripts/idroid-x86) (tự động launch/dừng `gpu-host`, chờ `gpu.sock`, truyền `--gpu` vào `ikernel`) | Session `--gpu` chạy live (`ikernel PID 378`, `gpu-host PID 376`, `encoder=cpp`, `connected: true`, `0` fault). **Ghi chú:** vẫn cần `reims-graphics.bundle` (`arm64e`) trong `/System/Library/Extensions/` của rootfs để guest Metal driver mở context tới `gpu-host` |
| **M12** | `eeb59ce7` | Hạ trần `ondemand_pct` của `shed_levels()` từ `30%` xuống tối đa `18%` trong [proc.cpp](../../kernel/proc.cpp) + regression test trong [procmemorypressuretest.cpp](../../tests/host/procmemorypressuretest.cpp) | `procmemorypressuretest` PASS (`ondemand_pct=18 budget=0` ở `28%` RAM trống trên máy 4 GiB), hết vòng lặp jetsam giết widget/`MercuryPosterExtension` |
| **M13** | `4fbfe072` | Dọn `scratch/.ikernel-shm` trong `stop()` và trước `start()` của [linux_session.py](../../tools/linux_x86/linux_session.py) | Tránh giữ `.ikernel-shm` cũ giữa các lần `session stop`/`start`; boot live `ikernel PID 6496` |
| **M14** | *(this commit)* | Dọn toàn bộ tiến trình con `setsid()` gắn với `--scratch` của session trong `LinuxSession._terminate_scratch_processes()` ([linux_session.py](../../tools/linux_x86/linux_session.py)), bỏ gọi trùng `stage_native_runtime 0` trong `_session-run` ([idroid-x86](../../scripts/idroid-x86)), và thêm test [test_stop_terminates_setsid_descendants](../../tests/host/linux_x86/integration/test_session_lifecycle.py) | Fix dứt điểm `launchd` crash `BUG IN CLIENT OF LIBPLATFORM: asl fd already initialized` (`0x18c3a4268`) do `logd` mồ côi giữ `/var/run/syslog` sống qua các lần restart: `12/12` `test_session_lifecycle.py` PASS; live boot 25s `0` crash và `session stop` dọn sạch `0` process / `0` socket `syslog` |

---

## 2. Chi tiết 3 Patch QEMU 10.2.0 & Cờ Build/Runtime Bắt Buộc

Mọi patch áp dụng từ root của checkout QEMU `v10.2.0` (`698104725efad4b29079d857dfdebbd804e34c99`):

1. **[qemu-10.2-inclusive-syscall-dispatch.patch](../../tools/linux_x86/patches/qemu-10.2-inclusive-syscall-dispatch.patch)**
   - Thêm `PR_SYS_DISPATCH_INCLUSIVE_ON` (`2`) vào `PR_SET_SYSCALL_USER_DISPATCH` để chỉ `svc #0x80` trong `[kGuestLo, guest_hi)` đi qua `SIGSYS` vào `ikernel`.
2. **[qemu-10.2-process-vm-rw.patch](../../tools/linux_x86/patches/qemu-10.2-process-vm-rw.patch)**
   - Implement `TARGET_NR_process_vm_readv` & `TARGET_NR_process_vm_writev` trong `linux-user/syscall.c` (QEMU 10.2.0 gốc trả `-ENOSYS`, khiến `memobj::make_entry` zero-fill firehose buffer và gây crash `libdispatch` trên 19 daemon).
3. **[qemu-10.2-dcz-64.patch](../../tools/linux_x86/patches/qemu-10.2-dcz-64.patch)**
   - Đổi `cpu->dcz_blocksize = 7` (512B) → `4` (64B) trong `aarch64_max_tcg_initfn` (`target/arm/tcg/cpu64.c`) để khớp `dc zva` 64B của `arm64e` `dyld`/`bzero >= 32 KiB` (tránh ghi đè stack gây `SIGSEGV` trên `SpringBoard` + 8 daemon).
4. **Cờ build & runtime bắt buộc:**
   - `--target-list=aarch64-linux-user --disable-plugins` (tránh assert `plugins/core.c:292` sau `fork()`).
   - `-cpu max,pauth=off -tb-size 16` (khớp `fwprep -nopauth`, giữ SME `tpidr2_el0` cho `pthread_exit`, và giới hạn TCG JIT cache 16 MiB/tiến trình).

---

## 3. Môi trường & Artifacts trên WSL 2 (`Ubuntu-24.04 x86_64`)

- **Native Linux ext4 runtime (được `scripts/idroid-x86` tự động sync & thực thi):**
  `~/.local/share/idroid-x86/runtime/bin/{qemu-aarch64,ikernel,exec-validation-helper,fwprep,web-panel.py}`
- **Build outputs trong repo:**
  - `build/host-kernel-tools/qemu-user-build/qemu-aarch64`
  - `build/linux-arm64/ikernel`
  - `build/native-exec-validation/exec-validation-helper`
  - `build/linux-x86_64/fwprep`
- **Rootfs iPadOS 27.2.1 (`iPad14,1` / `24B156`) trên ext4 native của WSL 2:**
  - Root: `/home/bit01/idroid-ipad/root`
  - Disk APFS (`NXSB`): `/home/bit01/idroid-ipad/disks/disk0s1` (128G sparse)
  - IPSW nguồn trên Windows: `C:\Users\bit01\Downloads\iPad_Fall_2021_27.2.1_24B156_Restore.ipsw`

### Lệnh chạy nhanh & kiểm thử (trong `wsl -d Ubuntu-24.04`)

```sh
cd /mnt/c/Users/bit01/Documents/Projects/iDroid

# Đồng bộ binaries mới build sang WSL native ext4 (~/.local/share/idroid-x86/runtime/bin)
./scripts/idroid-x86 install-runtime

# Build & chạy unit tests (C++20 + Python + Go) + substrate tests + live Mach-O smoke
./scripts/build-linux-x86.sh
sh scripts/test-linux-x86-translation.sh ~/.local/share/idroid-x86/runtime/bin/qemu-aarch64
./scripts/idroid-x86 smoke

# Khởi động / kiểm tra / dừng session iPadOS live
./scripts/idroid-x86 session start --root /home/bit01/idroid-ipad/root --panel-port 27042 --web-port 8080
./scripts/idroid-x86 status
curl -s http://127.0.0.1:8080/api/status
# Web UI (từ trình duyệt Windows): http://127.0.0.1:8080
# Native GUI (WSLg): ./scripts/idroid-x86 show-full-ui
./scripts/idroid-x86 session stop
```

---

## 4. Vấn đề đã nhận diện & Việc cần làm tiếp theo

### Ưu tiên 1: Nền Wallpaper đen & Mở App hệ thống (Settings, Files, Safari...)
- **Nguyên nhân nền đen (wallpaper chưa hiện):** Hiện chạy CPU software renderer (chưa có Metal GPU). Trên `iPhone14,7`, `fwprep` tạo `idroid-cpu-apps` để vá `NeutrinoCore` (`-[NUDevice_iOS _newRendererWithOptions:error:]` → `NUSoftwareRenderer`) và `CoreImage` (`CI::SWContext`), nhưng `idroid-cpu-apps` mới có địa chỉ của `iPhone14,7` và `kernel/loader.cpp:118` (`needs_cpu_apps()`) hiện đang chỉ bật cho `identity::phone()`, chưa bật cho `iPad14,1`.
  - **Hướng xử lý:** (a) bổ sung địa chỉ `iPad14,1` cho `NeutrinoCore` / `CoreImage` vào `tools/fwprep/cache.go` + mở `needs_cpu_apps()` cho `identity::ios()`, **hoặc** (b) port GPU pipeline (`gpu-host` + `metal2vulkan`, Ưu tiên 2) để render bằng Vulkan thật (hết hoàn toàn nền đen + tăng tốc UI & app).
- **Mở app hệ thống & kiểm tra touch input:** Sau khi sửa jetsam level-0 thrashing ở M9 (trước đó `containermanagerd_system` và các app mới mở bị jetsam giết ngay lập tức), cần test tap trực tiếp vào Settings / Files / Safari trên `http://127.0.0.1:8080` và kiểm tra tọa độ touch (`web-panel.py` vs `1488×2266` / `idroid-x86` log) xem app đã mở được hay còn thiếu quyền/Metal.
- **Boot bền vững không `--scratch`:** Dọn sạch `.ikernel-shm` trong `session stop` để lưu trạng thái migration & MobileGestalt giữa các lần reboot (không phải migrate 49 app lại từ đầu mỗi lần restart).

### Ưu tiên 2: Port GPU Pipeline (`gpu-host` + `reims-vgpu` + `metal2vulkan`) sang Linux `x86_64`
- Tách Android NDK (`AHardwareBuffer`, `ANativeWindow`, `NdkImageReader`) khỏi [display_out.hpp](../../gpu/host/display_out.hpp) và `gpu/host/frame_hint.hpp` theo [gpu.md](../contracts/gpu.md) (Clause G5 / G11).
- **Giai đoạn 1 (Clause G5):** build `libreims_vgpu.so` + `gpu-host` target `x86_64-unknown-linux-gnu` với Shared Surface RAM (đẩy frame qua `panel_link` vào `web-panel.py` / `panel.py`).
- **Giai đoạn 2 (Clause G11 — kiểu Waydroid):** thêm Linux Desktop Presenter dùng `VK_EXT_external_memory_dma_buf` + Wayland `zwp_linux_dmabuf_v1`.
