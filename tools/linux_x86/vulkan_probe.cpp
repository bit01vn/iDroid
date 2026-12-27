// SPDX-License-Identifier: GPL-3.0-or-later
#include "vulkan_device_policy.h"
#include <chrono>
#include <cstdio>
#include <cstring>
#include <vector>

class VulkanProbe {
 public:
  ~VulkanProbe() {
    if (device_) {
      vkDeviceWaitIdle(device_);
      if (fence_) vkDestroyFence(device_, fence_, nullptr);
      if (pool_) vkDestroyCommandPool(device_, pool_, nullptr);
      if (buffer_) vkDestroyBuffer(device_, buffer_, nullptr);
      if (memory_) vkFreeMemory(device_, memory_, nullptr);
      vkDestroyDevice(device_, nullptr);
    }
    if (instance_) vkDestroyInstance(instance_, nullptr);
  }

  int run(const char* requested, bool software_test) {
    VkApplicationInfo application{VK_STRUCTURE_TYPE_APPLICATION_INFO};
    application.pApplicationName = "iDroid Vulkan transfer probe";
    application.apiVersion = VK_API_VERSION_1_2;
    VkInstanceCreateInfo create{VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO};
    create.pApplicationInfo = &application;
    if (!check(vkCreateInstance(&create, nullptr, &instance_), "create instance")) return 1;
    uint32_t count = 0;
    if (!check(vkEnumeratePhysicalDevices(instance_, &count, nullptr), "enumerate devices")) return 1;
    std::vector<VkPhysicalDevice> devices(count);
    if (!check(vkEnumeratePhysicalDevices(instance_, &count, devices.data()), "read devices")) return 1;
    VkPhysicalDevice selected = VK_NULL_HANDLE;
    for (auto physical : devices) {
      VkPhysicalDeviceProperties properties{};
      vkGetPhysicalDeviceProperties(physical, &properties);
      std::printf("VULKAN_DEVICE name=%s type=%u api=%u.%u.%u vendor=%#x\n", properties.deviceName,
          properties.deviceType, VK_API_VERSION_MAJOR(properties.apiVersion),
          VK_API_VERSION_MINOR(properties.apiVersion), VK_API_VERSION_PATCH(properties.apiVersion),
          properties.vendorID);
      if (!selected && (software_test || idroid::linux_gpu::hardware_matches(properties, requested)))
        selected = physical;
    }
    if (!selected) {
      std::fprintf(stderr, "VULKAN_HARDWARE_NOT_AVAILABLE requested=%s\n", requested);
      return 2;
    }
    VkPhysicalDeviceProperties properties{};
    vkGetPhysicalDeviceProperties(selected, &properties);
    std::printf("SELECTED_DEVICE %s\n", properties.deviceName);
    std::printf("NATIVE_VULKAN_1_3 %s\n", properties.apiVersion >= VK_API_VERSION_1_3 ? "yes" : "no");
    uint32_t family_count = 0;
    vkGetPhysicalDeviceQueueFamilyProperties(selected, &family_count, nullptr);
    std::vector<VkQueueFamilyProperties> families(family_count);
    vkGetPhysicalDeviceQueueFamilyProperties(selected, &family_count, families.data());
    uint32_t family = family_count;
    for (uint32_t index = 0; index < family_count; ++index)
      if (families[index].queueCount && (families[index].queueFlags &
          (VK_QUEUE_TRANSFER_BIT | VK_QUEUE_GRAPHICS_BIT | VK_QUEUE_COMPUTE_BIT))) { family = index; break; }
    if (family == family_count) return 3;
    const float priority = 1;
    VkDeviceQueueCreateInfo queue_info{VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO};
    queue_info.queueFamilyIndex = family;
    queue_info.queueCount = 1;
    queue_info.pQueuePriorities = &priority;
    VkDeviceCreateInfo device_info{VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO};
    device_info.queueCreateInfoCount = 1;
    device_info.pQueueCreateInfos = &queue_info;
    if (!check(vkCreateDevice(selected, &device_info, nullptr, &device_), "create device")) return 3;
    VkQueue queue{};
    vkGetDeviceQueue(device_, family, 0, &queue);
    VkBufferCreateInfo buffer_info{VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO};
    buffer_info.size = 4096;
    buffer_info.usage = VK_BUFFER_USAGE_TRANSFER_DST_BIT;
    if (!check(vkCreateBuffer(device_, &buffer_info, nullptr, &buffer_), "create buffer")) return 3;
    VkMemoryRequirements requirements{};
    vkGetBufferMemoryRequirements(device_, buffer_, &requirements);
    VkPhysicalDeviceMemoryProperties memory_properties{};
    vkGetPhysicalDeviceMemoryProperties(selected, &memory_properties);
    uint32_t memory_type = memory_properties.memoryTypeCount;
    const auto required = VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT;
    for (uint32_t index = 0; index < memory_properties.memoryTypeCount; ++index)
      if ((requirements.memoryTypeBits & (1u << index)) &&
          (memory_properties.memoryTypes[index].propertyFlags & required) == required) { memory_type = index; break; }
    if (memory_type == memory_properties.memoryTypeCount) return 4;
    VkMemoryAllocateInfo allocation{VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO};
    allocation.allocationSize = requirements.size;
    allocation.memoryTypeIndex = memory_type;
    if (!check(vkAllocateMemory(device_, &allocation, nullptr, &memory_), "allocate memory") ||
        !check(vkBindBufferMemory(device_, buffer_, memory_, 0), "bind memory")) return 4;
    VkCommandPoolCreateInfo pool_info{VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO};
    pool_info.queueFamilyIndex = family;
    if (!check(vkCreateCommandPool(device_, &pool_info, nullptr, &pool_), "create pool")) return 4;
    VkCommandBufferAllocateInfo commands{VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO};
    commands.commandPool = pool_;
    commands.level = VK_COMMAND_BUFFER_LEVEL_PRIMARY;
    commands.commandBufferCount = 1;
    VkCommandBuffer command{};
    if (!check(vkAllocateCommandBuffers(device_, &commands, &command), "allocate command")) return 4;
    VkCommandBufferBeginInfo begin{VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};
    if (!check(vkBeginCommandBuffer(command, &begin), "begin command")) return 4;
    vkCmdFillBuffer(command, buffer_, 0, 4096, 0xa1b2c3d4);
    VkBufferMemoryBarrier barrier{VK_STRUCTURE_TYPE_BUFFER_MEMORY_BARRIER};
    barrier.srcAccessMask = VK_ACCESS_TRANSFER_WRITE_BIT;
    barrier.dstAccessMask = VK_ACCESS_HOST_READ_BIT;
    barrier.srcQueueFamilyIndex = barrier.dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
    barrier.buffer = buffer_;
    barrier.size = VK_WHOLE_SIZE;
    vkCmdPipelineBarrier(command, VK_PIPELINE_STAGE_TRANSFER_BIT, VK_PIPELINE_STAGE_HOST_BIT,
                         0, 0, nullptr, 1, &barrier, 0, nullptr);
    if (!check(vkEndCommandBuffer(command), "end command")) return 4;
    VkFenceCreateInfo fence_info{VK_STRUCTURE_TYPE_FENCE_CREATE_INFO};
    if (!check(vkCreateFence(device_, &fence_info, nullptr, &fence_), "create fence")) return 4;
    VkSubmitInfo submit{VK_STRUCTURE_TYPE_SUBMIT_INFO};
    submit.commandBufferCount = 1;
    submit.pCommandBuffers = &command;
    const auto started = std::chrono::steady_clock::now();
    if (!check(vkQueueSubmit(queue, 1, &submit, fence_), "submit transfer") ||
        !check(vkWaitForFences(device_, 1, &fence_, VK_TRUE, 2000000000ull), "wait transfer")) return 5;
    const auto elapsed = std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now()-started).count();
    void* mapped = nullptr;
    if (!check(vkMapMemory(device_, memory_, 0, 4096, 0, &mapped), "map result")) return 5;
    bool correct = true;
    for (unsigned index = 0; index < 1024; ++index)
      if (static_cast<const uint32_t*>(mapped)[index] != 0xa1b2c3d4) correct = false;
    vkUnmapMemory(device_, memory_);
    if (!correct) return 6;
    std::printf("%s bytes=4096 submit_and_wait_ms=%.3f\n",
                software_test ? "SOFTWARE_TRANSFER_TEST_OK" : "HARDWARE_TRANSFER_OK", elapsed);
    return 0;
  }

 private:
  bool check(VkResult result, const char* operation) {
    if (result == VK_SUCCESS) return true;
    std::fprintf(stderr, "VULKAN_ERROR operation=%s result=%d\n", operation, result);
    return false;
  }
  VkInstance instance_{};
  VkDevice device_{};
  VkBuffer buffer_{};
  VkDeviceMemory memory_{};
  VkCommandPool pool_{};
  VkFence fence_{};
};

int main(int argc, char** argv) {
  const bool software = argc == 2 && !std::strcmp(argv[1], "--software-test");
  if (argc > 2) return 64;
  VulkanProbe probe;
  return probe.run(argc == 2 && !software ? argv[1] : "GTX 1660 Ti", software);
}
