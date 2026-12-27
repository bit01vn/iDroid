# Linux Vulkan backend work

Goal is Metal commands through reims-vgpu and metal2vulkan onto GTX 1660 Ti.
Baseline WSL exposes GTX through nvidia-smi but Vulkan enumerates only llvmpipe.
CUDA visibility is not proof that a Vulkan application can select that GPU.

The initial implementation has three independently checked boundaries:

1. Build Mesa Dozen in a private ext4 prefix and explicitly select its ICD.
2. A C++ probe selects the requested non-CPU adapter, submits a Vulkan transfer,
   waits for completion and verifies mapped results. Report actual Vulkan API
   and mandatory metal2vulkan extension presence. Software runs are explicit
   tests and cannot pass the hardware selection check.
3. Build pinned reims-vgpu-c with the patched sibling metal2vulkan on Linux
   x86_64, and validate device creation against the real driver before attempting
   an iDroid presenter or guest launch.

Files for the probe are tools/linux_x86/vulkan_probe.cpp and
vulkan_device_policy.h, built by scripts/build-linux-vulkan-probe.sh. A small
host test verifies CPU devices are never selected for the production check.
GPU source-lock parsing must accept the Windows checkout's CRLF endings.

No global Vulkan ICD, firmware image, Windows driver or running guest is
replaced. Vulkan test throughput is not an iPadOS performance measurement.
If driver capability/device creation fails, record that blocker and do not
claim Metal acceleration or application readiness.
