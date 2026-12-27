# iDroid Linux `x86_64` Port — Progress & Handoff

## Kế hoạch cải thiện độ mượt

Xem [kế hoạch đo và tối ưu Linux x86](LINUX_X86_PERFORMANCE_PLAN.md).
Đã đo trên host tại `a7caa90f` cùng working tree hiện tại. Trung vị encode
C++ 4,283 ms, Pillow 16,292 ms. Probe mã lặp QEMU cho thấy cache 64 MiB có
lợi khi chạy lại cùng khối mã, tăng PSS khoảng 18,5 MiB so với 16 MiB trong
một tiến trình thử. Chưa có số đo tương tác guest. Phiên đang dừng, chưa đổi
cache mặc định, kernel, runtime hay rootfs.

**Mốc kế tiếp** — Kiểm tra đúng bản runtime và encoder đang nạp, đo Home
với cache 16 MiB rồi tái hiện riêng việc mở Settings và Files. Ghi số liệu
trước và sau mỗi thay đổi vào mục này.

## Review Linux x86 tại `a7caa90f` và các thay đổi chưa commit

- Tại thời điểm review, `./scripts/idroid-x86 status` báo **STOPPED**. Rootfs
  `~/idroid-ipad/root` tồn tại nhưng thiếu `System/Library/Extensions/reims-graphics.bundle`.
  Chưa xác minh Metal từ guest hay việc mở app trong lượt này.
- Khi triển khai, cập nhật mục này sau mỗi mốc với thay đổi, lệnh kiểm thử,
  kết quả và phần chưa xác minh. Ghi riêng kết quả trên host và trong guest.

### Phát hiện khi review (chưa sửa mã)

1. **P1 — Chọn sai driver có thể chặn GPU.** Với thư mục tạm chỉ chứa
   `asahi_icd.json` và `lvp_icd.json` từ máy này, [bộ chọn ICD](../../tools/linux_x86/application/use_cases/select_linux_vulkan_icd_use_case.py#L104)
   chọn Asahi theo tên và [session](../../tools/linux_x86/linux_session.py#L223)
   ép `VK_ICD_FILENAMES` về một file. Kiểm tra riêng từng file bằng
   `env -u DISPLAY -u WAYLAND_DISPLAY VK_ICD_FILENAMES="$file" vulkaninfo --summary`
   cho thấy Asahi trả `ERROR_INITIALIZATION_FAILED`, LVP thấy llvmpipe.
   Fallback M15 chỉ xét tên file. Cần test máy có nhiều ICD, xác minh thiết bị
   thực trước khi ép driver và giữ lựa chọn tường minh của người dùng.
2. **P2 — Viewer có thể thoát khi cài lại.** Trong thư mục tạm, stage với
   `libidroid-panel-encoder.so` giả chứa ba byte `old`, rồi stage lại khi
   nguồn đã bỏ thư viện. [PanelRuntime.stage](../../tools/linux_x86/panel_runtime.py#L32)
   trả `None` cho encoder nhưng vẫn giữ file đích. [LinuxSession](../../tools/linux_x86/linux_session.py#L248)
   truyền file này qua `--native-encoder`. Viewer thoát mã 1 với `file too short`.
   Cần test nâng cấp từ bản có encoder sang bản chỉ dùng Pillow.
3. **P2 — Thiếu 18 test trong lệnh build.** [Bước 5](../../scripts/build-linux-x86.sh#L42)
   liệt kê thủ công, bỏ qua 15 test lifecycle và 3 test panel runtime.
   Nên chạy đủ hai suite này trong build.

### Kiểm chứng trên host

- `PYTHONPATH=. python3 -m unittest $(find tests/host/linux_x86 -name 'test_*.py' | sort)` qua 46/46.
- `ctest --test-dir build/linux-x86_64/platform-tests --output-on-failure` qua 14/14 trên binary có sẵn.
- `python3 -m unittest scripts/test_{web_panel,web_panel_bridge,frame_encoder,native_panel_encoder,panel_receive}.py`
  qua 23/23 khi chạy ngoài sandbox do socket bị chặn trong sandbox.
  Hai test Node `test_web_panel_browser.js` và `test_web_panel_recovery.js` đều qua.
- CodingPlan `audit_solid_and_completeness.py --target tools/linux_x86 --strict --fail-on-warn`
  kiểm tra 29 file, 0 lỗi, 0 cảnh báo. Chưa build lại hoặc boot guest.
- Trước khi commit, kiểm tra `git diff --ignore-space-at-eol --stat` và
  `git status --short`. Nhiều file chỉ khác cuối dòng. Package
  `docker/idroid_web_panel/` và các module ICD mới vẫn chưa được Git theo dõi.

### Ghi nhận từ các phiên trước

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
- **Kết quả boot trước đây:** iPadOS `27.2.1` (`iPad14,1` / `24B156`) đã boot sạch **0 fault, 0 jetsam thrash** tới **Home Screen đầy đủ** (`1488×2266`, Clock/News/Weather widgets, FaceTime, Files, Reminders, Maps, Settings, Safari, Dock đầy đủ), RAM vật lý thực tế (Total PSS) **3.68 GiB** đúng ngân sách 4 GiB của iPad mini 6 thật (giảm từ `11.33 GiB` + `3.8 GiB` swap).

---

## 1. Các mốc triển khai (M15 chưa commit)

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
| **M14** | `2137ceb9` | Dọn toàn bộ tiến trình con `setsid()` gắn với `--scratch` của session trong `LinuxSession._terminate_scratch_processes()` ([linux_session.py](../../tools/linux_x86/linux_session.py)), bỏ gọi trùng `stage_native_runtime 0` trong `_session-run` ([idroid-x86](../../scripts/idroid-x86)), và thêm test [test_stop_terminates_setsid_descendants](../../tests/host/linux_x86/integration/test_session_lifecycle.py) | Fix dứt điểm `launchd` crash `BUG IN CLIENT OF LIBPLATFORM: asl fd already initialized` (`0x18c3a4268`) do `logd` mồ côi giữ `/var/run/syslog` sống qua các lần restart: `12/12` `test_session_lifecycle.py` PASS; live boot 25s `0` crash và `session stop` dọn sạch `0` process / `0` socket `syslog` |
| **M15** | *(uncommitted)* | Thay hardcode `lvp_icd.json` trong [linux_session.py](../../tools/linux_x86/linux_session.py) bằng tầng chọn Vulkan ICD chuẩn SOLID (`VulkanIcdSelectionResult`, `VulkanIcdManifestCatalogPort`, `SelectLinuxVulkanIcdUseCase`, `FilesystemVulkanIcdManifestCatalogAdapter`) nối qua [linux_x86_micro_vm_container.py](../../tools/linux_x86/composition/linux_x86_micro_vm_container.py): tôn trọng `VK_ICD_FILENAMES` nếu set tay → ưu tiên `nvidia_icd.json` → hardware ICD khác → tự fallback `lvp_icd.json`. Sửa stub thiếu `ExecValidationService` trong [test_gpu_host_pidfd.py](../../tests/host/test_gpu_host_pidfd.py). Rebuild toàn bộ Linux `x86_64` + `arm64` + `gpu-host` + `vulkan-probe` + `exec-validation-helper` trên Ubuntu 24.04 native `ext4` (`/home/bit01/Documents/iDroid`) | `14/14` C++20 `platform-tests`, `46/46` `tests/host/linux_x86` Python tests, `12/12` `tests/host/test_gpu_*.py`, `./scripts/idroid-x86 smoke` (`IDROID_HOST_KERNEL_MACHO_OK pid=100`), và E2E `gpu-host` với `nvidia_icd.json` đều PASS. Sau reboot Ubuntu 24.04: NVIDIA GTX 1660 Ti (`595.112.07`, Vulkan `1.4.329`, `HARDWARE_TRANSFER_OK 0.129 ms`); `idroid-x86 install-runtime` OK; `idroid-x86 init` giải nén IPSW `iPad14,1` (`24B156`) vào `/home/bit01/idroid-ipad/root` trong **42s**; `session start --gpu` chạy live (`ikernel PID 6747`, `gpu-host PID 6745` đang giữ `77 MiB` VRAM trên GTX 1660 Ti qua `/usr/share/vulkan/icd.d/nvidia_icd.json`, `web-panel` `connected: true`, `encoder=cpp`). **Ghi chú:** vẫn cần `reims-graphics.bundle` (`arm64e`) trong `/home/bit01/idroid-ipad/root/System/Library/Extensions/` để guest Metal driver kết nối tới `gpu-host` |
| **M16** | *(uncommitted)* | Fix lỗi thiếu CPU wallpaper/app fallback cho `iPad14,1` (`padCacheUUID = a9b5c49dec3a39079f126fb734da05a1`): (1) Trong [tools/fwprep/cache.go](../../tools/fwprep/cache.go), bật `padCPU: true` cho `+[PUIImageOnDiskFormat defaultFormat]` (`0x1B409055C`, dùng PNG thay ASTC để tránh nền wallpaper đen), 4 patch `QuartzCore` RGBA8 (`0x1843BA9B8`, `0x1843BA9D4`, `0x1846BCAD0`, `0x1846BCAEC`), và 4 patch `WeatherUI` (`0x204EF2CE0`, `0x204EB8A9C`, `0x2051E8F9C`, `0x2051E9018`), đồng thời xuất `idroid-cpu-apps` cho cả `padCacheUUID`; (2) Trong [kernel/loader.cpp](../../kernel/loader.cpp), đổi `needs_cpu_apps()` từ `identity::phone()` sang `identity::ios()`; (3) Thêm regression test `TestPadCPUOverlayIncludesWallpaperAndAppFallbacks` trong [tools/fwprep/cache_test.go](../../tools/fwprep/cache_test.go) | `TestPadCPUOverlayIncludesWallpaperAndAppFallbacks` RED → GREEN; `build-linux-x86.sh` (`14/14` C++20 + `28/28` Python + `fwprep` + `ikernel`) PASS; `fwprep job -root /home/bit01/idroid-ipad/root` xuất đủ `idroid-cpu` (6 words) và `idroid-cpu-apps` (7 words); live boot `ikernel` xác nhận áp dụng đủ cả `idroid-cpu`, `idroid-always` và `idroid-cpu-apps` |
| **M17** | *(uncommitted)* | Fix lỗi `./scripts/idroid-x86 show-full-ui` gọi `tools/panel.py 127.0.0.1 27042` sai tham số (in docstring và thoát mã 1) trong [scripts/idroid-x86](../../scripts/idroid-x86): `cmd_show_ui()` luôn in `http://127.0.0.1:<web.port>` và tự mở trình duyệt qua `xdg-open` khi có `DISPLAY`/`WAYLAND_DISPLAY`; thêm regression test `test_show_full_ui_opens_web_url_instead_of_invalid_panel_args` trong [test_session_lifecycle.py](../../tests/host/linux_x86/integration/test_session_lifecycle.py) | `16/16` `test_session_lifecycle.py` PASS (RED → GREEN) |
| **M18** | `233d7fda` | Triển khai [LINUX_X86_PERFORMANCE_PLAN.md](LINUX_X86_PERFORMANCE_PLAN.md) (P0a + P2 + Mục 4 CodingPlan): (1) Chạy benchmark P0a (`test_native_panel_encoder.py --benchmark`: Pillow `23.415 ms` vs C++ `4.698 ms`; `probe_translation_cache.py`: `16 MiB` ~`397 ms` / `41.9 MiB PSS`, `32 MiB` ~`422 ms` / `59.4 MiB PSS`, `64 MiB` lượt 2–3 giảm còn `9.4–10.0 ms` / `54.8 MiB PSS`); (2) Bổ sung `test_panel_runtime.py`, `test_session_lifecycle.py` và 3 bộ test đo hiệu năng mới vào bước 5 của [build-linux-x86.sh](../../scripts/build-linux-x86.sh); (3) Xây dựng module đo chuẩn SOLID (`PerformanceSample`, `PerformanceSampleSource`, `SummarizePerformanceRun`, `LinuxProcessSampleSource`) + `PanelBridge.metrics_snapshot()` (`GET /api/metrics`, giữ nguyên `/api/status`) + CLI [measure_linux_x86.py](../../scripts/measure_linux_x86.py) xuất `build/performance/<run>/{samples.jsonl,summary.json}`; (4) Đo A/B P2 trên `iPad14,1` (`16 MiB` vs `64 MiB`, `20` lần vuốt) | `build-linux-x86.sh`: `14/14` C++20 + `54/54` Python tests PASS; `test_web_panel_bridge.py` + `test_web_panel.py`: `15/15` PASS. **So sánh A/B P2 (`build/performance/`):** ở **`16 MiB`**, sau `150s` chỉ lên được `1` frame (chưa tới Home trong cửa sổ đo, `total_pss_mib=9,359 MiB`, `139` tiến trình); ở **`64 MiB`**, lên Home và xuất `24` frame trong `20s` vuốt (`frame_interval_ms` `p50=32.24 ms`, `p95=3511.83 ms`, `panel_encode_ms` `p50=8.86 ms`, `panel_recv_ms` `p50=6.48 ms`, `total_pss_mib=15,547 MiB`, `swap=0.00 MiB`, `PSI=0.00%`). **Quyết định:** Dùng `--translation-cache-mib 64` trên máy 31 GiB RAM (giữ mặc định `16 MiB` trong script cho máy RAM thấp); giới hạn còn lại là CPU rendering `backboardd` khi chưa có `reims-graphics.bundle` (`arm64e`) để chạy GPU NVIDIA |
| **M19** | `ba3a56c4` | **P0b RCA & Fix SwiftUI `AttributeGraph` crash (`mremap(old_size=0)` trong QEMU 10.2.0):** Phát hiện `target_mremap()` trong `linux-user/mmap.c` của QEMU 10.2.0 từ chối `old_size == 0` bằng `ENOMEM`, làm `vm::share_at()` của `ikernel` thất bại và ép `mach_vm_remap(..., copy=FALSE)` rơi về copy — gây crash `AttributeGraph precondition failure: attribute failed to set an initial value` trên `Preferences` và các SwiftUI Widget. Thêm patch thứ 4 [qemu-10.2-mremap-zero-alias.patch](../../tools/linux_x86/patches/qemu-10.2-mremap-zero-alias.patch), regression test [translated_mremap_zero_alias_test.c](../../tests/host/linux_x86/translated_mremap_zero_alias_test.c) vào [test-linux-x86-translation.sh](../../scripts/test-linux-x86-translation.sh), rebuild và stage `qemu-aarch64` | `translated_mremap_zero_alias_test.c` chuyển **RED** (`errno=12`) → **GREEN** (`TRANSLATED_MREMAP_ZERO_ALIAS_OK`); `idroid-x86 smoke` PASS; trên live boot iPadOS `27.2.1` (`64 MiB`): **Files** mở cửa sổ hoàn chỉnh (`Recents / Shared / Browse`) và phản hồi chạm; lỗi `AttributeGraph` giảm về **`0`** toàn hệ thống. **Giới hạn còn lại:** `Preferences` (Settings) không còn crash `AttributeGraph`, nhưng cold-launch SwiftUI trên QEMU CPU vẫn chạm ngưỡng watchdog `20s` (`0x8badf00d`) |
| **M20** | `9ab63453` | Thêm cờ `--battery-ac` vào [kernel/main.cpp](../../kernel/main.cpp) và `battery::default_ac_charging_report()` trong [kernel/battery.h](../../kernel/battery.h) / [kernel/battery.cpp](../../kernel/battery.cpp) (100%, `kStatusCharging`, `plugged=1`, `present=1`, `4200 mV`, `500 mA`, `5000 mAh`), truyền `--battery-ac` trong [scripts/idroid-x86](../../scripts/idroid-x86) để giả lập Linux luôn hiển thị pin **100% và đang sạc** (không ảnh hưởng Android khi dùng `--battery-socket`); thêm unit test `test_default_ac_charging_report` trong [tests/host/batterytest.cpp](../../tests/host/batterytest.cpp) | `batterytest` chạy dưới `qemu-aarch64` **PASS**; `build-linux-x86.sh` (`14/14` C++20 + `54/54` Python) PASS; live `ikernel.log` xác nhận `ikernel: battery: 100%, external power, status 2, 4200 mV, 500 mA, 5000 mAh, 1 cycles` |
| **M21** | `d2abcac4` | Nghiệm thu **P1 (Viewer)**, **P4 (45-min soak)** và chốt **P0b RCA (`Preferences` 2-sample stack)** trên phiên `64 MiB` (`ikernel PID 94700`, `build/performance/p4-soak-45m/`) | **Soak 45 phút PASS:** `33,348` frames, **`AttributeGraph=0`**, **`guest_fault=0`**, `total_pss_mib=12,334.66 MiB` (`107` proc, giảm so với `15.5 GiB` lúc boot), `swap=0.00 MiB`, `PSI=0.00%`; **P1 Viewer:** `panel_encode_ms` `p50=4.69 ms / p95=5.37 ms`, `panel_recv_ms` `p50=3.02 ms / p95=3.54 ms` (`n=256`, không nghẽn viewer); Home hiển thị pin xanh **`100`** đang sạc và widget **Calendar** hoàn chỉnh. **P0b `Preferences`:** 2 mẫu stack cách nhau 4s xác nhận không deadlock/lặp vô hạn (chuyển từ Mach IPC sang SwiftUI/UIKit), nhưng cold-launch SwiftUI trên QEMU TCG vượt ngưỡng watchdog 20s (`0x8badf00d`). **P3 GPU guest:** đang chờ `reims-graphics.bundle` (`arm64e`, build trên macOS/Xcode) để đưa vào `/System/Library/Extensions/` |
| **M22** | `3e7eaa78` | Tối ưu build `qemu-aarch64` cho CPU Intel Core i5-13500 (`--disable-debug-info --disable-qom-cast-debug --disable-stack-protector --extra-cflags="-O3 -march=native"`), đo lại `probe_translation_cache.py` và kiểm chứng mở `Preferences` | Binary giảm từ `36 MB` → **`8.5 MB`**; `probe_translation_cache.py --cache-mib 64`: Pass 1 giảm `472.6 ms` → **`368.9 ms` (-22%)**, Pass 2 giảm `10.0 ms` → **`5.3 ms` (-47%)**, Pass 3 giảm `9.4 ms` → **`6.7 ms` (-29%)**. `Preferences` vẫn chạm watchdog 20s (`0x8badf00d`) khi chạy thuần QEMU TCG CPU (không sửa/tắt watchdog theo kế hoạch); cần `reims-graphics.bundle` (`arm64e`) để offload render sang GPU NVIDIA GTX 1660 Ti |
| **M23** | *(this commit)* | Thêm virtual overlay `--gpu-bundle DIR` trong [kernel/path.h](../../kernel/path.h), [kernel/path.cpp](../../kernel/path.cpp) và [kernel/main.cpp](../../kernel/main.cpp) để ánh xạ `/System/Library/Extensions/reims-graphics.bundle` ra thư mục host bên ngoài mà **không sửa đổi rootfs iOS/iPadOS**; tự động phát hiện `IDROID_GPU_BUNDLE` → `~/.local/share/idroid-x86/runtime/reims-graphics.bundle` → `build/gpu/bundle/reims-graphics.bundle` và truyền `--gpu-bundle` trong [scripts/idroid-x86](../../scripts/idroid-x86); thêm unit test trong [tests/host/pathtest.cpp](../../tests/host/pathtest.cpp) và integration test trong [tests/host/linux_x86/integration/test_session_lifecycle.py](../../tests/host/linux_x86/integration/test_session_lifecycle.py) | `pathtest` dưới `qemu-aarch64` **PASS** (`ok virtual gpu bundle resolve/strip_root`, `ok virtual gpu bundle sibling boundary`, `pathtest: all ok`); `build-linux-x86.sh` (`14/14` C++20 + `55/55` Python, gồm `test_gpu_bundle_directory_is_forwarded_to_ikernel_without_modifying_root`) **PASS**; `idroid-x86 install-runtime` & `idroid-x86 smoke` (`IDROID_HOST_KERNEL_MACHO_OK pid=100`) **PASS** |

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
# Ubuntu native dùng /home/bit01/Documents/iDroid. Trên WSL dùng đường dẫn sau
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

### Ưu tiên 1 — Xác minh mở app và wallpaper

- Theo [chẩn đoán watchdog](app-watchdog-diagnosis.md), kiểm tra lại Settings và
  Files với kernel có log namespace/code. Đối chiếu stack và IPC trước khi
  watchdog kết thúc tiến trình. Xác nhận cửa sổ nhận touch và hiển thị nội dung.
- Trong working tree, `needs_cpu_apps()` đã dùng `identity::ios()` và
  `saveCPUOverlay()` đã ghi `cpuAppsFile` cho iPad. Kiểm tra overlay thực tế
  trong rootfs và kết quả render wallpaper. Nguyên nhân nền đen vẫn chưa được xác nhận.
- M13 và M14 đã xử lý dọn scratch và tiến trình con. Khi kiểm thử reboot,
  kiểm tra trạng thái migration được giữ lại.

### Ưu tiên 2 — Xác minh Metal trong guest

- M10, M11 và M15 đã có kết quả phía host. Kiểm tra việc đóng gói
  `reims-graphics.bundle` cho arm64e và xác nhận guest tạo context, gửi lệnh
  tới `gpu-host` và hiển thị frame. Theo dõi riêng lỗi chọn ICD ở trên.
- Presenter Wayland dùng DMA-BUF vẫn là bước sau theo [hợp đồng GPU](../contracts/gpu.md).
