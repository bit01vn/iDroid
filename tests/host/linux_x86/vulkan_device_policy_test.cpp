// SPDX-License-Identifier: GPL-3.0-or-later
#include "../../../tools/linux_x86/vulkan_device_policy.h"
#include <cstdio>
#include <cstring>

int main() {
  VkPhysicalDeviceProperties properties{};
  std::strcpy(properties.deviceName, "Microsoft Direct3D12 (NVIDIA GeForce GTX 1660 Ti)");
  properties.deviceType = VK_PHYSICAL_DEVICE_TYPE_CPU;
  if (idroid::linux_gpu::hardware_matches(properties, "GTX 1660 Ti")) return 1;
  properties.deviceType = VK_PHYSICAL_DEVICE_TYPE_DISCRETE_GPU;
  if (!idroid::linux_gpu::hardware_matches(properties, "GTX 1660 Ti")) return 2;
  if (idroid::linux_gpu::hardware_matches(properties, "RTX 5090")) return 3;
  std::puts("VULKAN_DEVICE_POLICY_OK");
}
