// SPDX-License-Identifier: GPL-3.0-or-later

#include <array>
#include <cassert>
#include <cstdint>
#include <cstdio>

#include "platform/infrastructure/adapters/direct_guest_memory_access_adapter.hpp"

using idroid::platform::infrastructure::DirectGuestMemoryAccessAdapter;

namespace {

void shouldReadAndWriteMappedGuestRegionAccurately() {
  std::array<std::uint8_t, 32> backing{};
  DirectGuestMemoryAccessAdapter adapter(0x180000000ull, backing.data(), backing.size());

  const std::uint32_t word = 0xDEADBEEFu;
  assert(adapter.writeGuestBytes(0x180000004ull, &word, sizeof(word)));

  std::uint32_t readBack = 0;
  assert(adapter.readGuestBytes(0x180000004ull, &readBack, sizeof(readBack)));
  assert(readBack == word);
}

void shouldRejectAccessOutsideBackedWindow() {
  std::array<std::uint8_t, 32> backing{};
  DirectGuestMemoryAccessAdapter adapter(0x180000000ull, backing.data(), backing.size());

  std::uint32_t word = 0;
  assert(!adapter.readGuestBytes(0x17FFFFFFCull, &word, sizeof(word)));
  assert(!adapter.readGuestBytes(0x18000001Eull, &word, sizeof(word)));
  assert(!adapter.writeGuestBytes(0x180000020ull, &word, sizeof(word)));
}

}  // namespace

int main() {
  shouldReadAndWriteMappedGuestRegionAccurately();
  shouldRejectAccessOutsideBackedWindow();
  std::puts("direct_guest_memory_access_adapter_test: PASS");
  return 0;
}
