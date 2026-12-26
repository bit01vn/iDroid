// SPDX-License-Identifier: GPL-3.0-or-later

#include <array>
#include <cassert>
#include <cstdint>
#include <cstdio>

#include "platform/application/use_cases/copy_guest_memory_use_case.hpp"
#include "platform/domain/policies/software_tagged_pointer_masking_policy.hpp"
#include "platform/domain/value_objects/guest_memory_range.hpp"
#include "platform/infrastructure/adapters/direct_guest_memory_access_adapter.hpp"

using idroid::platform::application::CopyGuestMemoryUseCase;
using idroid::platform::domain::GuestMemoryRange;
using idroid::platform::domain::SoftwareTaggedPointerMaskingPolicy;
using idroid::platform::infrastructure::DirectGuestMemoryAccessAdapter;

namespace {

void shouldStripTopByteTagAndCopyBytesWithinGuestRange() {
  std::array<std::uint8_t, 64> backing{};
  DirectGuestMemoryAccessAdapter memoryAdapter(0x180000000ull, backing.data(), backing.size());
  const SoftwareTaggedPointerMaskingPolicy maskingPolicy;
  const CopyGuestMemoryUseCase useCase(
      GuestMemoryRange::forIosDefault(), maskingPolicy, memoryAdapter);

  const std::uint64_t taggedAddress = 0xB400000180000010ull;
  const std::uint64_t expectedValue = 0x1122334455667788ull;
  assert(useCase.copyOut(taggedAddress, &expectedValue, sizeof(expectedValue)));

  std::uint64_t readBack = 0;
  assert(useCase.copyIn(&readBack, taggedAddress, sizeof(readBack)));
  assert(readBack == expectedValue);
}

void shouldRejectOutOfRangeOrOverflowingGuestAddresses() {
  std::array<std::uint8_t, 64> backing{};
  DirectGuestMemoryAccessAdapter memoryAdapter(0x180000000ull, backing.data(), backing.size());
  const SoftwareTaggedPointerMaskingPolicy maskingPolicy;
  const CopyGuestMemoryUseCase useCase(
      GuestMemoryRange::forIosDefault(), maskingPolicy, memoryAdapter);

  std::uint64_t sink = 0;
  assert(!useCase.copyIn(&sink, 0x00001000ull, sizeof(sink)));
  assert(!useCase.copyIn(&sink, 0x1800000000ull, sizeof(sink)));
  assert(!useCase.copyIn(&sink, 0x180000000ull, static_cast<std::size_t>(UINT64_MAX)));
  assert(!useCase.copyIn(nullptr, 0x180000000ull, sizeof(sink)));
  assert(!useCase.copyOut(0x180000000ull, nullptr, sizeof(sink)));
}

void shouldAllowZeroLengthCopyInsideValidGuestRange() {
  std::array<std::uint8_t, 64> backing{};
  DirectGuestMemoryAccessAdapter memoryAdapter(0x180000000ull, backing.data(), backing.size());
  const SoftwareTaggedPointerMaskingPolicy maskingPolicy;
  const CopyGuestMemoryUseCase useCase(
      GuestMemoryRange::forIosDefault(), maskingPolicy, memoryAdapter);

  assert(useCase.copyIn(nullptr, 0x180000000ull, 0));
  assert(useCase.copyOut(0x180000000ull, nullptr, 0));
  assert(!useCase.copyIn(nullptr, 0x1000ull, 0));
}

}  // namespace

int main() {
  shouldStripTopByteTagAndCopyBytesWithinGuestRange();
  shouldRejectOutOfRangeOrOverflowingGuestAddresses();
  shouldAllowZeroLengthCopyInsideValidGuestRange();
  std::puts("copy_guest_memory_use_case_test: PASS");
  return 0;
}
