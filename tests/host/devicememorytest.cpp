// SPDX-License-Identifier: GPL-3.0-or-later
#include "../../kernel/device_memory.h"
#include <cstdio>

int main() {
  using idroid::device_memory::physical_bytes;
  using idroid::device_memory::occupancy_pages;
  using idroid::device_memory::effective_pressure_kb;
  constexpr uint64_t gib = 1ull << 30;
  constexpr long gib_kb = 1024L * 1024L;

  const auto p_under = effective_pressure_kb(16 * gib_kb, 12 * gib_kb, 4 * gib, 1 * gib_kb);
  const auto p_tight = effective_pressure_kb(16 * gib_kb, 12 * gib_kb, 4 * gib, 3900L * 1024L);
  const auto p_over = effective_pressure_kb(16 * gib_kb, 12 * gib_kb, 4 * gib, 5 * gib_kb);
  const auto p_host_tighter = effective_pressure_kb(16 * gib_kb, 256L * 1024L, 4 * gib, 1 * gib_kb);
  const auto p_uncapped = effective_pressure_kb(8 * gib_kb, 5 * gib_kb, 8 * gib, 2 * gib_kb);
  const auto p_no_guest_sample = effective_pressure_kb(16 * gib_kb, 12 * gib_kb, 4 * gib, -1);

  const bool passed = physical_bytes("iPad14,1", 16 * gib) == 4 * gib &&
      physical_bytes("iPad14,2", 16 * gib) == 4 * gib &&
      physical_bytes("iPad14,1", 2 * gib) == 4 * gib &&
      physical_bytes("iPad14,10", 16 * gib) == 16 * gib &&
      physical_bytes("iPhone14,7", 6 * gib) == 6 * gib &&
      physical_bytes("", 8 * gib) == 8 * gib &&
      occupancy_pages(100, 16 * gib, 4 * gib) == 25 &&
      occupancy_pages(100, 2 * gib, 4 * gib) == 200 &&
      occupancy_pages(100, 0, 4 * gib) == 100 &&
      occupancy_pages(100, 4 * gib, 4 * gib) == 100 &&
      occupancy_pages(UINT32_MAX, 1, UINT64_MAX) == UINT32_MAX &&
      p_under.total_kb == 4 * gib_kb && p_under.avail_kb == 3 * gib_kb &&
      p_tight.total_kb == 4 * gib_kb && p_tight.avail_kb == (4 * gib_kb - 3900L * 1024L) &&
      p_over.total_kb == 4 * gib_kb && p_over.avail_kb == 0 &&
      p_host_tighter.total_kb == 4 * gib_kb && p_host_tighter.avail_kb == 256L * 1024L &&
      p_uncapped.total_kb == 8 * gib_kb && p_uncapped.avail_kb == 5 * gib_kb &&
      p_no_guest_sample.total_kb == 4 * gib_kb && p_no_guest_sample.avail_kb == 3 * gib_kb;
  std::puts(passed ? "DEVICE_MEMORY_PROFILE_OK" : "DEVICE_MEMORY_PROFILE_FAILED");
  return passed ? 0 : 1;
}
