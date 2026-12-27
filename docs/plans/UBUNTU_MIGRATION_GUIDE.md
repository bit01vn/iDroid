# Hướng dẫn chuyển iDroid (`port/linux-x86`) sang Ubuntu 24.04 LTS

Tài liệu này dùng để copy toàn bộ project `iDroid` + file IPSW từ ổ Windows sang Ubuntu 24.04 LTS (native `ext4`), kích hoạt GPU NVIDIA Vulkan 1.3+, và chạy iPadOS `27.2.1` (`iPad14,1`).

---

## 1. Chuẩn bị trên Windows (trước khi cài / boot Ubuntu)

Mở **PowerShell (Run as Administrator)** và chạy 2 lệnh sau để bật lại pagefile và tắt Fast Startup (tránh Ubuntu bị khóa không mount được ổ `C:`):

```powershell
wmic computersystem set AutomaticManagedPagefile=True
reg add "HKLM\SYSTEM\CurrentControlSet\Control\Session Manager\Power" /v HiberbootEnabled /t REG_DWORD /d 0 /f
```

Khi cài **Ubuntu 24.04 LTS Desktop**:
- Chọn **Manual installation**.
- Tạo **1 phân vùng `ext4`** duy nhất mount vào **`/`** trên vùng Unallocated đã shrink (`~141 GB`).
- Trỏ bootloader vào phân vùng **EFI** có sẵn của Windows (**không** tick format EFI).

---

## 2. Cài Driver NVIDIA & Toolchain trên Ubuntu 24.04

Mở Terminal trên Ubuntu và chạy:

```sh
sudo apt update
sudo ubuntu-drivers install
sudo apt install -y git build-essential cmake ninja-build meson pkg-config \
  clang lld g++-aarch64-linux-gnu golang-go rustc cargo \
  python3 python3-pip vulkan-tools libvulkan-dev \
  libglib2.0-dev libpixman-1-dev libslirp-dev flex bison curl
sudo reboot
```

Sau khi reboot, kiểm tra driver NVIDIA + Vulkan (GTX 1660 Ti cần báo `apiVersion >= 1.3.x`):

```sh
nvidia-smi
vulkaninfo --summary | grep -E "apiVersion|deviceName"
```

---

## 3. Copy Project & IPSW từ ổ Windows sang `ext4`

1. Mở ứng dụng **Files** trên Ubuntu → bấm vào phân vùng **Windows (`C:`)** ở thanh bên trái để hệ thống tự mount vào `/media/$USER/...`.
2. Copy toàn bộ repo `iDroid` (bao gồm thư mục `build/` đã build sẵn `qemu-aarch64`, `ikernel`, `fwprep`, `gpu-host`, `libreims_vgpu.so`) và file IPSW sang thư mục `ext4` của Linux:

```sh
mkdir -p ~/Projects ~/Downloads

# Tìm đường dẫn mount thực tế của ổ C:
WIN_ROOT="$(dirname "$(find /media/"$USER" -maxdepth 4 -path '*/Users/bit01/Documents/Projects/iDroid/.git' 2>/dev/null | head -n1)")"
echo "Found repo at: $WIN_ROOT"

cp -a "$WIN_ROOT" ~/Projects/iDroid
cp "/media/$USER"/*/Users/bit01/Downloads/iPad_Fall_2021_27.2.1_24B156_Restore.ipsw ~/Downloads/
```

> **Lưu ý bắt buộc:** `~/Projects/iDroid` và `~/idroid-ipad/root` **phải nằm trên phân vùng `ext4` của Ubuntu**, không chạy trực tiếp từ phân vùng NTFS của Windows.

---

## 4. Kiểm tra branch & Cài đặt Runtime

```sh
cd ~/Projects/iDroid
git status
git checkout port/linux-x86

# Cấp lại quyền thực thi cho scripts & binaries sau khi copy từ NTFS
chmod +x scripts/*
chmod +x build/host-kernel-tools/qemu-user-build/qemu-aarch64 \
         build/linux-arm64/ikernel \
         build/native-exec-validation/exec-validation-helper \
         build/linux-x86_64/fwprep \
         build/linux-gpu/host/bin/gpu-host \
         build/linux-gpu/host/bin/reims-vgpu-compile

# Stage toàn bộ runtime vào ~/.local/share/idroid-x86/runtime/bin
./scripts/idroid-x86 install-runtime

# Smoke test nhanh (arm64e Mach-O trên host x86_64)
./scripts/idroid-x86 smoke
```

Nếu cần rebuild lại từ source (khi sửa code C++/Go):

```sh
./scripts/build-linux-x86.sh
mkdir -p build/native-exec-validation
g++ -std=c++20 -O2 -static -Wall -Wextra -Werror -Ikernel \
  tools/exec_validation_server.cpp -o build/native-exec-validation/exec-validation-helper
./scripts/build-linux-gpu-host.sh
./scripts/idroid-x86 install-runtime
```

---

## 5. Khởi tạo rootfs iPadOS `27.2.1` & Chạy

```sh
cd ~/Projects/iDroid

# Giải nén & chuẩn bị rootfs (~1–2 phút, chỉ làm 1 lần)
./scripts/idroid-x86 init \
  --ipsw ~/Downloads/iPad_Fall_2021_27.2.1_24B156_Restore.ipsw \
  --root ~/idroid-ipad/root \
  --device iPad14,1

# Khởi động iPadOS
./scripts/idroid-x86 session start --root ~/idroid-ipad/root --panel-port 27042 --web-port 8080 --translation-cache-mib 64
```

Kiểm tra trạng thái & mở giao diện:
- **Trình duyệt:** `http://127.0.0.1:8080`
- **Native UI (X11/Wayland):** `./scripts/idroid-x86 show-full-ui`
- **Kiểm tra trạng thái/log:**
  ```sh
  ./scripts/idroid-x86 status
  curl -s http://127.0.0.1:8080/api/status; echo
  tail -f /tmp/idroid-x86-session/ikernel.log
  ```
- **Tắt sạch toàn bộ session:**
  ```sh
  ./scripts/idroid-x86 session stop
  ```

---

## 6. Ghi chú GPU Vulkan (`--gpu`)

- Trên Ubuntu native với driver NVIDIA, GTX 1660 Ti sẽ hỗ trợ Vulkan 1.3/1.4 thật.
- Để test `gpu-host` trực tiếp với GPU NVIDIA (thay vì `llvmpipe`):
  ```sh
  VK_ICD_FILENAMES=/usr/share/vulkan/icd.d/nvidia_icd.json \
    ~/.local/share/idroid-x86/runtime/bin/gpu-host -v --surface-ram 128 /tmp/test-gpu.sock
  ```
- Để guest iPadOS dùng GPU (`./scripts/idroid-x86 session start --gpu ...`), cần có `reims-graphics.bundle` (`arm64e`) trong `/System/Library/Extensions/` của `~/idroid-ipad/root` (xem thêm [LINUX_X86_HANDOFF.md](LINUX_X86_HANDOFF.md)).
