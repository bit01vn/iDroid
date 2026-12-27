// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include <string_view>
#include <vulkan/vulkan.h>

namespace idroid::linux_gpu {
inline bool hardware_matches(const VkPhysicalDeviceProperties& properties, std::string_view name) {
  return properties.deviceType != VK_PHYSICAL_DEVICE_TYPE_CPU &&
      properties.deviceType != VK_PHYSICAL_DEVICE_TYPE_OTHER &&
      std::string_view(properties.deviceName).find(name) != std::string_view::npos;
}
}  // namespace idroid::linux_gpu
