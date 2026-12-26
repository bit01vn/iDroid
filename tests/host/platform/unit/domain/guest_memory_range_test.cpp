// SPDX-License-Identifier: GPL-3.0-or-later

#include <cassert>
#include <cstdint>
#include <cstdio>

#include "platform/domain/value_objects/guest_memory_range.hpp"

using idroid::platform::domain::GuestMemoryRange;

namespace {

void shouldValidateDefaultIosAndMacOsAddressRanges() {
  const GuestMemoryRange iosRange = GuestMemoryRange::forIosDefault();
  assert(iosRange.lowerBound() == 0x100000000ull);
  assert(iosRange.upperBound() == 0x1800000000ull);
  assert(iosRange.containsAddress(0x180000000ull));
  assert(!iosRange.containsAddress(0x0FFFFC000ull));
  assert(!iosRange.containsAddress(0x1800000000ull));

  const GuestMemoryRange macRange = GuestMemoryRange::forMacOs();
  assert(macRange.upperBound() == 0x3000000000ull);
  assert(macRange.containsRange(0x2000000000ull, 0x4000ull));

  assert(!GuestMemoryRange::createChecked(0x100000001ull, 0x200000000ull).has_value());
  assert(!GuestMemoryRange::createChecked(0x200000000ull, 0x200000000ull).has_value());
  assert(GuestMemoryRange::createChecked(0x100000000ull, 0x200000000ull).has_value());
}

void shouldRejectOverflowingRangesNearUint64Max() {
  const GuestMemoryRange iosRange = GuestMemoryRange::forIosDefault();
  assert(!iosRange.containsRange(0x180000000ull, UINT64_MAX));
  assert(!iosRange.containsRange(UINT64_MAX - 0x10ull, 0x100ull));
  assert(iosRange.containsRange(0x180000000ull, 0ull));
  assert(!iosRange.containsRange(iosRange.upperBound(), 0ull));
}

void shouldRoundAddressesTo16KiBGuestPageBoundaries() {
  assert(GuestMemoryRange::roundDownToGuestPage(0x180003FFFull) == 0x180000000ull);
  assert(GuestMemoryRange::roundUpToGuestPage(0x180000001ull) == 0x180004000ull);
  assert(GuestMemoryRange::roundUpToGuestPage(0x180004000ull) == 0x180004000ull);
}

}  // namespace

int main() {
  shouldValidateDefaultIosAndMacOsAddressRanges();
  shouldRejectOverflowingRangesNearUint64Max();
  shouldRoundAddressesTo16KiBGuestPageBoundaries();
  std::puts("guest_memory_range_test: PASS");
  return 0;
}
