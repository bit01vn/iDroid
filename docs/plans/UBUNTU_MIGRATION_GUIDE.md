# Moving iDroid (`port/linux-x86`) to Ubuntu 24.04 LTS

Copy the project and IPSW from Windows to native ext4, enable NVIDIA Vulkan 1.3+ and run iPadOS 27.2.1 on the iPad14,1 profile.

---

## 1. Prepare Windows before installing or booting Ubuntu

Run these commands in an elevated PowerShell to restore automatic pagefile management and disable Fast Startup so Windows releases the C: volume.

```powershell
wmic computersystem set AutomaticManagedPagefile=True
reg add "HKLM\SYSTEM\CurrentControlSet\Control\Session Manager\Power" /v HiberbootEnabled /t REG_DWORD /d 0 /f
```

During Ubuntu 24.04 LTS Desktop installation, follow these steps for the original dual-boot layout.
- Choose **Manual installation**.
- Create one **ext4** partition mounted at **/** in the previously freed space (about 141 GB).
- Reuse the existing Windows EFI partition for the bootloader. **Leave formatting disabled.**

---

## 2. Install the NVIDIA driver and toolchain

Run the following in an Ubuntu terminal.

```sh
sudo apt update
sudo ubuntu-drivers install
sudo apt install -y git build-essential cmake ninja-build meson pkg-config \
  clang lld g++-aarch64-linux-gnu golang-go rustc cargo \
  python3 python3-pip vulkan-tools libvulkan-dev \
  libglib2.0-dev libpixman-1-dev libslirp-dev flex bison curl
sudo reboot
```

After reboot, check the NVIDIA driver and verify that the GTX 1660 Ti reports Vulkan `apiVersion` ≥1.3.

```sh
nvidia-smi
vulkaninfo --summary | grep -E "apiVersion|deviceName"
```

---

## 3. Copy the project and IPSW to ext4

1. In Ubuntu Files, select the Windows volume in the sidebar to mount it under `/media/$USER/`.
2. Copy the complete repository including `build/` with the prebuilt `qemu-aarch64`, `ikernel`, `fwprep`, `gpu-host` and `libreims_vgpu.so`. Copy the IPSW separately. Adjust the Windows username and verify the detected path before copying.

```sh
mkdir -p ~/Projects ~/Downloads

# Locate the repository on the mounted Windows volume
WIN_ROOT="$(dirname "$(find /media/"$USER" -maxdepth 4 -path '*/Users/bit01/Documents/Projects/iDroid/.git' 2>/dev/null | head -n1)")"
echo "Found repo at: $WIN_ROOT"

cp -a "$WIN_ROOT" ~/Projects/iDroid
cp "/media/$USER"/*/Users/bit01/Downloads/iPad_Fall_2021_27.2.1_24B156_Restore.ipsw ~/Downloads/
```

> Keep both `~/Projects/iDroid` and `~/idroid-ipad/root` on Ubuntu ext4. Avoid running directly from Windows NTFS.

---

## 4. Check the branch and install the runtime

```sh
cd ~/Projects/iDroid
git status
git checkout port/linux-x86

# Restore executable permissions after copying from NTFS
chmod +x scripts/*
chmod +x build/host-kernel-tools/qemu-user-build/qemu-aarch64 \
         build/linux-arm64/ikernel \
         build/native-exec-validation/exec-validation-helper \
         build/linux-x86_64/fwprep \
         build/linux-gpu/host/bin/gpu-host \
         build/linux-gpu/host/bin/reims-vgpu-compile

# Stage the runtime in ~/.local/share/idroid-x86/runtime/bin
./scripts/idroid-x86 install-runtime

# Smoke test an arm64e Mach-O on x86_64
./scripts/idroid-x86 smoke
```

To rebuild from source after C++ or Go changes, run the following.

```sh
./scripts/build-linux-x86.sh
mkdir -p build/native-exec-validation
g++ -std=c++20 -O2 -static -Wall -Wextra -Werror -Ikernel \
  tools/exec_validation_server.cpp -o build/native-exec-validation/exec-validation-helper
./scripts/build-linux-gpu-host.sh
./scripts/idroid-x86 install-runtime
```

---

## 5. Initialize and run the iPadOS 27.2.1 rootfs

```sh
cd ~/Projects/iDroid

# Extract and prepare the rootfs once (roughly 1–2 minutes)
./scripts/idroid-x86 init \
  --ipsw ~/Downloads/iPad_Fall_2021_27.2.1_24B156_Restore.ipsw \
  --root ~/idroid-ipad/root \
  --device iPad14,1

# Start iPadOS
./scripts/idroid-x86 session start --root ~/idroid-ipad/root --panel-port 27042 --web-port 8080 --translation-cache-mib 64
```

Check status and open the viewer.
- **Browser** — `http://127.0.0.1:8080`
- **Native UI (X11/Wayland):** `./scripts/idroid-x86 show-full-ui`
- **Status and logs**
  ```sh
  ./scripts/idroid-x86 status
  curl -s http://127.0.0.1:8080/api/status; echo
  tail -f /tmp/idroid-x86-session/ikernel.log
  ```
- **Clean session shutdown**
  ```sh
  ./scripts/idroid-x86 session stop
  ```

---

## 6. Vulkan GPU notes (`--gpu`)

- Check Vulkan 1.3/1.4 support on the GTX 1660 Ti with the native Ubuntu NVIDIA driver.
- Test `gpu-host` directly on NVIDIA and verify that the selected device is not `llvmpipe`.
  ```sh
  VK_ICD_FILENAMES=/usr/share/vulkan/icd.d/nvidia_icd.json \
    ~/.local/share/idroid-x86/runtime/bin/gpu-host -v --surface-ram 128 /tmp/test-gpu.sock
  ```
- Guest GPU sessions (`./scripts/idroid-x86 session start --gpu ...`) require an arm64e `reims-graphics.bundle` visible in `/System/Library/Extensions/` under `~/idroid-ipad/root`. See the [handoff](LINUX_X86_HANDOFF.md).
