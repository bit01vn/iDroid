# iDroid Linux `x86_64` Port — Progress & Handoff

- **Branch:** `port/linux-x86` (tách từ `main`)
- **Kiến trúc hiện tại:** Chạy trực tiếp `ikernel` (`arm64`) trên **host Linux `x86_64` kernel (Ubuntu 24.04 WSL 2)** thông qua patched `qemu-aarch64` (user-mode, **không cần ARM64 VM**) + Pre-thread native `x86_64` `exec-validation-helper`, đi kèm CLI kiểu Waydroid ([idroid-x86](../../scripts/idroid-x86)).
- **Chuẩn code:** `CodingPlan` Clean Architecture + SOLID (`audit_solid_and_completeness.py --strict --fail-on-warn`: 0 errors, 0 warnings), mọi commit có DCO `Signed-off-by:`.
- **Trạng thái live mới nhất:** iPadOS `27.2.1` (`iPad14,1` / `24B156`) đã boot sạch **0 fault** trên WSL 2 `x86_64`; `launchd`, `backboardd`, `SpringBoard`, `lsd`, `installd` và 50+ daemon chạy ổn định; `backboardd` mở panel link `127.0.0.1:27042` và xuất khung hình live **1488×2266** (Retina iPad mini 6, Apple boot logo) qua `http://127.0.0.1:8080`.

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
| **M7** | `87198869` | Fix triệt để 2 root causes chặn boot GUI bằng 2 patch QEMU 10.2.0 ([qemu-10.2-process-vm-rw.patch](../../tools/linux_x86/patches/qemu-10.2-process-vm-rw.patch) + [qemu-10.2-dcz-64.patch](../../tools/linux_x86/patches/qemu-10.2-dcz-64.patch)) + 2 regression tests ([translated_process_vm_rw_test.c](../../tests/host/linux_x86/translated_process_vm_rw_test.c), [translated_dcz_blocksize_test.c](../../tests/host/linux_x86/translated_dcz_blocksize_test.c)) | **ZERO FAULTS** toàn hệ thống iPadOS 27.2.1; `TRANSLATED_PROCESS_VM_RW_OK` + `TRANSLATED_DCZ_BLOCKSIZE_OK bytes=64` + `smoke` PASS; `backboardd` mở `127.0.0.1:27042` và đẩy khung hình live **1488×2266** lên `http://127.0.0.1:8080` |

---

## 2. Chi tiết 3 Patch QEMU 10.2.0 & Cờ Build/Runtime Bắt Buộc

Mọi patch áp dụng từ root của checkout QEMU `v10.2.0` (`698104725efad4b29079d857dfdebbd804e34c99`):

1. **[qemu-10.2-inclusive-syscall-dispatch.patch](../../tools/linux_x86/patches/qemu-10.2-inclusive-syscall-dispatch.patch)**
   - Thêm `PR_SYS_DISPATCH_INCLUSIVE_ON` (`2`) vào `PR_SET_SYSCALL_USER_DISPATCH` để chỉ các `svc #0x80` nằm trong vùng địa chỉ guest `[kGuestLo, guest_hi)` mới chuyển qua `SIGSYS` vào `ikernel`, giữ nguyên Linux syscall của `ikernel`.
2. **[qemu-10.2-process-vm-rw.patch](../../tools/linux_x86/patches/qemu-10.2-process-vm-rw.patch)**
   - Implement `TARGET_NR_process_vm_readv` & `TARGET_NR_process_vm_writev` trong `linux-user/syscall.c` (QEMU 10.2.0 gốc trả `-ENOSYS`).
   - **Root cause đã xử lý:** `ikernel` dùng `process_vm_readv` tại 9 vị trí (`memobj.cpp`, `mig.cpp`, `bsd_sysctl.cpp`, `isa_compat.cpp`, `signals.cpp`). Khi trả `-ENOSYS`, `memobj::make_entry` (`mach_make_memory_entry_64`) điền toàn `0` vào backing file rồi `mmap(MAP_FIXED)` đè lên firehose buffer 256 KiB của `libsystem_trace`, khiến `logd_port` và `os_unfair_lock` đều thành `0` → 19 daemon crash đồng loạt tại `libdispatch.dylib +0x3916c` (`BUG IN CLIENT OF LIBDISPATCH: lock not owned by current thread`).
3. **[qemu-10.2-dcz-64.patch](../../tools/linux_x86/patches/qemu-10.2-dcz-64.patch)**
   - Đổi `cpu->dcz_blocksize = 7` (512 byte) thành `cpu->dcz_blocksize = 4` (64 byte) trong `aarch64_max_tcg_initfn` (`target/arm/tcg/cpu64.c`).
   - **Root cause đã xử lý:** Apple `arm64e` `dyld` và `libsystem_platform` hardcode bước nhảy `dc zva` 64 byte cho `bzero >= 32 KiB`. Với blocksize 512 byte của `-cpu max` gốc, `dc zva` xóa lố tới 448 byte stack phía sau buffer, xóa sạch `EphemeralAllocator*` trên stack → `SpringBoard`, `iconservicesagent`, `remindd`, `UserEventAgent`, `biomed`, `mobileassetd`, `identityservicesd`, `usernotificationsd`, `profiled` đều dính `SIGSEGV` (`fault 0x20` / `0x10`) trong `dyld`.
4. **Cờ build & runtime bắt buộc của `qemu-aarch64`:**
   - Configure với `--target-list=aarch64-linux-user --disable-plugins` (hoặc `meson configure -Dplugins=false`): tránh assert `plugins/core.c:292` (`qemu_plugin_vcpu_init__async`) khi tiến trình con sau `fork()` tạo pthread mới (`reaper`).
   - Chạy với `-cpu max,pauth=off`: khớp `fwprep -nopauth` (vì QEMU linux-user không hỗ trợ `PR_PAC_SET_ENABLED_KEYS`), đồng thời giữ SME `tpidr2_el0` hoạt động để glibc static `__longjmp`/`__libc_arm_za_disable` trong `pthread_exit` (`bsdthread_terminate`) không bị `host fault signal 4` như khi chọn `-cpu neoverse-n2` hoặc `-cpu neoverse-v1`.

---

## 3. Môi trường & Artifacts sẵn có trên WSL 2 (`Ubuntu-24.04 x86_64`)

- **Patched `qemu-aarch64`:** `build/host-kernel-tools/qemu-user-build/qemu-aarch64`
- **Static `ikernel` (`arm64` Linux):** `build/linux-arm64/ikernel`
- **Native `x86_64` `exec-validation-helper`:** `build/native-exec-validation/exec-validation-helper`
- **Native `x86_64` `fwprep` (Go + cgo LZFSE/zlib):** `build/linux-x86_64/fwprep`
- **Rootfs iPadOS 27.2.1 (`iPad14,1` / `24B156`) trên ext4 native của WSL 2** *(bắt buộc nằm trên ext4 native, không đặt trên `/mnt/c` DrvFs)*:
  - Root: `/home/bit01/idroid-ipad/root`
  - Disk APFS (`NXSB`): `/home/bit01/idroid-ipad/disks/disk0s1` (128G sparse)
  - IPSW nguồn trên Windows: `C:\Users\bit01\Downloads\iPad_Fall_2021_27.2.1_24B156_Restore.ipsw`

### Lệnh chạy nhanh & kiểm thử (trong `wsl -d Ubuntu-24.04`)

```sh
cd /mnt/c/Users/bit01/Documents/Projects/iDroid

# Build toàn bộ host/target binaries & chạy unit tests (C++20 + Python + Go)
./scripts/build-linux-x86.sh

# Chạy substrate tests (bao gồm process_vm_readv/writev & 64B DC ZVA) + live Mach-O smoke
sh scripts/test-linux-x86-translation.sh build/host-kernel-tools/qemu-user-build/qemu-aarch64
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

## 4. Việc cần làm tiếp theo (Ưu tiên từ cao xuống thấp)

### Ưu tiên 1: Hoàn tất trải nghiệm Boot tới Home Screen & độ ổn định Session
1. **Xác minh Home Screen & tương tác Touch/Key:**
   - Theo dõi lần boot đầu tiên hoàn tất di trú 49 system apps (`lsd` / `installd`) để `SpringBoard` đẩy frame Home Screen / Lock Screen lên `http://127.0.0.1:8080`, kiểm tra `/api/touch`, `/api/swipe`, `/api/key`.
2. **Chế độ boot bền vững không `--scratch`:**
   - Hiện `scripts/idroid-x86 session start` dùng `--scratch /tmp/idroid-x86-session/scratch` để tránh xung đột `.ikernel-shm` cũ; cần thêm cờ/cơ chế dọn sạch `.ikernel-shm` cũ khi `session stop` để hỗ trợ boot trực tiếp không `--scratch` (lưu bền vững trạng thái migration & MobileGestalt cache giữa các lần reboot).
3. **Tự động hóa test CLI & cài IPA:**
   - Thêm test cho `scripts/idroid-x86` và hoàn thiện lệnh `idroid-x86 app install <file.ipa>` (tích hợp `idroid-installd`).

### Ưu tiên 2: Port GPU Pipeline (`gpu-host` + `reims-vgpu` + `metal2vulkan`) sang Linux `x86_64`
- Tách Android NDK (`AHardwareBuffer`, `ANativeWindow`, `NdkImageReader`) khỏi [display_out.hpp](../../gpu/host/display_out.hpp) và `gpu/host/frame_hint.hpp` theo [gpu.md](../contracts/gpu.md) (Clause G5 / G11).
- **Giai đoạn 1 (Clause G5):** build `libreims_vgpu.so` + `gpu-host` target `x86_64-unknown-linux-gnu` với Shared Surface RAM (đẩy frame qua `panel_link` vào `web-panel.py` / `panel.py`).
- **Giai đoạn 2 (Clause G11 — kiểu Waydroid):** thêm Linux Desktop Presenter dùng `VK_EXT_external_memory_dma_buf` + Wayland `zwp_linux_dmabuf_v1` để render tăng tốc phần cứng không copy.
