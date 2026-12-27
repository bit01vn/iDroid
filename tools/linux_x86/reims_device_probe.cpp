// SPDX-License-Identifier: GPL-3.0-or-later
#include <cstdio>
#include <dlfcn.h>
#include <reims_vgpu.h>

int main(int argc, char** argv) {
  if (argc != 2) {
    std::fprintf(stderr, "usage: reims-device-probe /absolute/path/libreims_vgpu.so\n");
    return 64;
  }
  void* library = dlopen(argv[1], RTLD_NOW | RTLD_LOCAL);
  if (!library) {
    std::fprintf(stderr, "REIMS_LIBRARY_LOAD_FAILED %s\n", dlerror());
    return 1;
  }
  auto create = reinterpret_cast<decltype(&rvg_graphics_device_create)>(dlsym(library, "rvg_graphics_device_create"));
  auto release = reinterpret_cast<decltype(&rvg_graphics_device_release)>(dlsym(library, "rvg_graphics_device_release"));
  auto message = reinterpret_cast<decltype(&rvg_status_message)>(dlsym(library, "rvg_status_message"));
  if (!create || !release || !message) {
    std::fprintf(stderr, "REIMS_ABI_MISSING\n");
    return 1;
  }
  RvgGraphicsDeviceConfig configuration{};
  configuration.struct_size = sizeof configuration;
  configuration.guest_arch = RVG_GUEST_ARCH_ARM64;
  configuration.headless_mode_width = 1488;
  configuration.headless_mode_height = 2266;
  RvgGraphicsDevice* device = nullptr;
  const auto status = create(&configuration, &device);
  std::printf("REIMS_CREATE status=%u message=%s\n", status, message(status));
  if (status != RVG_OK || !device) return 2;
  release(device);
  // Keep the library resident through process exit; release may finish work
  // on its own threads after returning, as specified by the C API.
  std::puts("REIMS_DEVICE_CREATE_OK");
  return 0;
}
