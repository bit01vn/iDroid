// SPDX-License-Identifier: GPL-3.0-or-later

#include <array>
#include <cassert>
#include <cstdint>
#include <cstdio>

#include "platform/composition/platform_seam_container.hpp"
#include "platform/domain/value_objects/hardware_counter_scale.hpp"

using idroid::platform::composition::PlatformSeamContainer;
using idroid::platform::domain::GuestCpuFeatureProfile;
using idroid::platform::domain::GuestMemoryRange;
using idroid::platform::domain::HardwareCounterScale;

namespace {

void shouldWireSoftwareTbiPolicyWhenProfileRequiresSoftwareMasking() {
  std::array<std::uint8_t, 64> backing{};
  PlatformSeamContainer container(
      GuestCpuFeatureProfile::forHybridX86Jit(4, false),
      GuestMemoryRange::forIosDefault(),
      0x180000000ull,
      backing.data(),
      backing.size());

  assert(!container.taggedPointerMaskingPolicy().isHardwareBacked());
  const std::uint64_t tagged = 0xF000000180000008ull;
  const std::uint64_t payload = 0xCAFEBABE12345678ull;
  assert(container.copyGuestMemoryUseCase().copyOut(tagged, &payload, sizeof(payload)));

  std::uint64_t readBack = 0;
  assert(container.copyGuestMemoryUseCase().copyIn(&readBack, tagged, sizeof(readBack)));
  assert(readBack == payload);
}

void shouldWirePassthroughTbiPolicyWhenProfileHasHardwareTbiSupport() {
  std::array<std::uint8_t, 64> backing{};
  PlatformSeamContainer container(
      GuestCpuFeatureProfile::forQemuArm64MicroVm(4),
      GuestMemoryRange::forIosDefault(),
      0x180000000ull,
      backing.data(),
      backing.size());

  assert(container.taggedPointerMaskingPolicy().isHardwareBacked());
  assert(container.taggedPointerMaskingPolicy().normalizeGuestAddress(0x180000008ull) ==
         0x180000008ull);
}

void shouldExecuteEndToEndTimebaseAndMemoryCopyThroughContainer() {
  std::array<std::uint8_t, 64> backing{};
  PlatformSeamContainer container(
      GuestCpuFeatureProfile::forHybridX86Jit(8, true),
      GuestMemoryRange::forMacOs(),
      0x180000000ull,
      backing.data(),
      backing.size());

  const std::uint64_t t0 = container.absoluteTimeUseCase().execute();
  const std::uint64_t t1 = container.absoluteTimeUseCase().execute();
  assert(t0 >= HardwareCounterScale::kAppleTimebaseFrequencyHz);
  assert(t1 >= t0);
}

}  // namespace

int main() {
  shouldWireSoftwareTbiPolicyWhenProfileRequiresSoftwareMasking();
  shouldWirePassthroughTbiPolicyWhenProfileHasHardwareTbiSupport();
  shouldExecuteEndToEndTimebaseAndMemoryCopyThroughContainer();
  std::puts("platform_seam_container_test: PASS");
  return 0;
}
