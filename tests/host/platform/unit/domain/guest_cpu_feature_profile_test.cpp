// SPDX-License-Identifier: GPL-3.0-or-later

#include <cassert>
#include <cstdint>
#include <cstdio>

#include "platform/domain/value_objects/guest_cpu_feature_profile.hpp"

using idroid::platform::domain::GuestCpuFeatureProfile;

namespace {

void shouldSelectSoftwareTbiMaskingWhenHybridX86HostLacksHardwareLamOrUai() {
  const GuestCpuFeatureProfile profile = GuestCpuFeatureProfile::forHybridX86Jit(8, false);
  assert(profile.cpuCount() == 8u);
  assert(profile.requiresSoftwareTaggedPointerMasking());
  assert(profile.requiresFwprepNoPauthRewrite());
  assert(profile.requiresFwprepLdarRewrite());
  assert(profile.requiresFwprepNoLse2Rewrite());
}

void shouldSelectHardwarePassthroughWhenHybridX86HostSupportsLamOrUai() {
  const GuestCpuFeatureProfile profile = GuestCpuFeatureProfile::forHybridX86Jit(4, true);
  assert(!profile.requiresSoftwareTaggedPointerMasking());
  assert(profile.taggedPointerHardwareMode() ==
         GuestCpuFeatureProfile::TaggedPointerHardwareMode::kHardwareIntelLamOrAmdUai);
}

void shouldComputeAccurateDarwinCpuCapabilities64Bitmask() {
  const GuestCpuFeatureProfile qemuProfile = GuestCpuFeatureProfile::forQemuArm64MicroVm(6);
  const std::uint64_t capabilities = qemuProfile.computeDarwinCapabilities64();
  assert(((capabilities >> 16) & 0xFFull) == 6ull);
  assert((capabilities & 0x02000000ull) != 0ull);       // LSE
  assert((capabilities & 0x1000000000000ull) != 0ull);  // LRCPC
  assert((capabilities & 0x8000000000000ull) == 0ull);  // PACA off (fwprep -nopauth)

  const GuestCpuFeatureProfile singleCore = GuestCpuFeatureProfile::forQemuArm64MicroVm(0);
  assert(singleCore.cpuCount() == 1u);
  assert((singleCore.computeDarwinCapabilities64() & 0x8000ull) != 0ull);
}

}  // namespace

int main() {
  shouldSelectSoftwareTbiMaskingWhenHybridX86HostLacksHardwareLamOrUai();
  shouldSelectHardwarePassthroughWhenHybridX86HostSupportsLamOrUai();
  shouldComputeAccurateDarwinCpuCapabilities64Bitmask();
  std::puts("guest_cpu_feature_profile_test: PASS");
  return 0;
}
