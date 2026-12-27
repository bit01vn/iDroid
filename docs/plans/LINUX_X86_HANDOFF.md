# iDroid Linux `x86_64` Port — Progress & Handoff

- **Branch:** `port/linux-x86` (tách từ `main`)
- **Kiến trúc hiện tại:** Chạy trực tiếp `ikernel` (`arm64`) trên **host Linux `x86_64` kernel (Ubuntu 24.04 WSL 2)** thông qua patched `qemu-aarch64` (user-mode, **không cần ARM64 VM**) + Pre-thread native `x86_64` `exec-validation-helper`, đi kèm CLI kiểu Waydroid ([idroid-x86](../../scripts/idroid-x86)).
- **Chuẩn code:** `CodingPlan` Clean Architecture + SOLID (`audit_solid_and_completeness.py --strict --fail-on-warn`: 0 errors, 0 warnings), mọi commit có DCO `Signed-off-by:`.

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
| **M7** | *(pending commit)* | Fix 2 root causes chặn boot GUI bằng 2 patch QEMU 10.2.0: [qemu-10.2-process-vm-rw.patch](../../tools/linux_x86/patches/qemu-10.2-process-vm-rw.patch) (`TARGET_NR_process_vm_readv`/`writev`, sửa crash đồng loạt `libdispatch` trên 19 daemon do `memobj::make_entry` zero-fill firehose buffer) và [qemu-10.2-dcz-64.patch](../../tools/linux_x86/patches/qemu-10.2-dcz-64.patch) (`dcz_blocksize = 4` = 64B trên `-cpu max`, sửa `dyld` `bzero >= 32 KiB` ghi đè stack trên `SpringBoard` + 8 daemon) + 2 regression tests (`translated_process_vm_rw_test.c`, `translated_dcz_blocksize_test.c`) | **ZERO FAULTS** toàn hệ thống iPadOS 27.2.1; `launchd`, `backboardd`, `SpringBoard`, `lsd`, `installd` và 50+ daemon sống ổn định; `backboardd` mở `127.0.0.1:27042` và đẩy khung hình live **1488×2266** (Apple boot logo) lên `http://127.0.0.1:8080` |

---

## 2. Môi trường & Artifacts sẵn có trên WSL 2 (`Ubuntu-24.04 x86_64`)

- **Patched `qemu-aarch64` (QEMU 10.2.0 + inclusive syscall-user-dispatch + `process_vm_readv/writev` + 64B `DC ZVA` + `-Dplugins=false`):**
  `build/host-kernel-tools/qemu-user-build/qemu-aarch64`
- **Static `ikernel` (`arm64` Linux):**
  `build/linux-arm64/ikernel`
- **Native `x86_64` `exec-validation-helper`:**
  `build/native-exec-validation/exec-validation-helper`
- **Native `x86_64` `fwprep` (Go 1.26 + cgo LZFSE/zlib):**
  `build/linux-x86_64/fwprep`
- **Rootfs iPadOS 27.2.1 (`iPad14,1` / `24B156`) đã cài sẵn trên ext4 native của WSL 2:**
  - Root: `/home/bit01/idroid-ipad/root`
  - Disk APFS (`NXSB`): `/home/bit01/idroid-ipad/disks/disk0s1` (128G sparse / 4.2M thực tế)
  - IPSW nguồn trên Windows: `C:\Users\bit01\Downloads\iPad_Fall_2021_27.2.1_24B156_Restore.ipsw`

### Lệnh chạy nhanh (trong terminal `wsl -d Ubuntu-24.04`)

```sh
cd /mnt/c/Users/bit01/Documents/Projects/iDroid
./scripts/idroid-x86 smoke
./scripts/idroid-x86 session start --root /home/bit01/idroid-ipad/root --panel-port 27042 --web-port 8080
./scripts/idroid-x86 status
# Web UI: http://127.0.0.1:8080 | Native GUI (WSLg): ./scripts/idroid-x86 show-full-ui
./scripts/idroid-x86 session stop
```

---

## 3. Việc cần làm tiếp theo (Ưu tiên từ cao xuống thấp)

### Ưu tiên 1: Xác minh `SpringBoard` tới Home Screen sau khi hoàn tất first-boot migration (`lsd` / `installd`) & tối ưu boot không `--scratch`
- Chờ `lsd`/`installd` hoàn tất di trú 49 system apps của lần boot đầu tiên và xác minh màn hình khóa / Home Screen trên `http://127.0.0.1:8080` + touch/key input qua `/api/touch`, `/api/swipe`.
- Kiểm tra boot `launchd` không `--scratch` (để lưu bền vững trạng thái migration trên Data volume giữa các lần `session stop`/`start`) và dọn shm sạch khi `session stop`.
- Đưa `scripts/idroid-x86` vào test tự động + hoàn thiện `idroid-x86 app install <file.ipa>` (gói `idroid-installd`).

### Ưu tiên 2: Port GPU Pipeline (`gpu-host` + `reims-vgpu` + `metal2vulkan`) sang Linux `x86_64`
- Tách Android NDK (`AHardwareBuffer`, `ANativeWindow`, `NdkImageReader`) khỏi [display_out.hpp](../../gpu/host/display_out.hpp) và `gpu/host/frame_hint.hpp` theo [gpu.md](../contracts/gpu.md) (Clause G5 / G11).
- Giai đoạn 1 (Clause G5): build `libreims_vgpu.so` + `gpu-host` target `x86_64-unknown-linux-gnu` với Shared Surface RAM (`panel_link` đẩy frame).
- Giai đoạn 2 (Clause G11 — kiểu Waydroid): thêm Linux Desktop Presenter dùng `VK_EXT_external_memory_dma_buf` + Wayland `zwp_linux_dmabuf_v1`.
