// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include <cstdint>
#include <cstring>

namespace idroid::device_memory {
inline uint64_t physical_bytes(const char* machine, uint64_t host_bytes) {
  // iPad mini 6 Wi-Fi and cellular have 4 GiB physical RAM. Model source:
  // https://everymac.com/ultimate-mac-lookup/?identify=iPad14%2C1
  // Unknown devices preserve the existing host-backed capacity.
  if (!std::strcmp(machine, "iPad14,1") || !std::strcmp(machine, "iPad14,2"))
    return 4ull << 30;
  return host_bytes;
}

// Keep host-derived occupancy ratios consistent with advertised guest capacity.
// VM event counters are not occupancy and must not be scaled.
inline uint32_t occupancy_pages(uint32_t pages, uint64_t host_bytes, uint64_t guest_bytes) {
  if (!host_bytes || host_bytes == guest_bytes) return pages;
  const auto scaled = static_cast<unsigned __int128>(pages) * guest_bytes / host_bytes;
  return scaled > UINT32_MAX ? UINT32_MAX : static_cast<uint32_t>(scaled);
}

struct PressureWindow {
  long total_kb;
  long avail_kb;
};

// When the advertised device RAM (e.g. 4 GiB for iPad14,1) is smaller than host RAM,
// evaluate jetsam/memory pressure against the device's physical budget so background
// daemons and extensions are shed like on real hardware.
inline PressureWindow effective_pressure_kb(long host_total_kb, long host_avail_kb,
                                            uint64_t guest_phys_bytes, long guest_used_kb) {
  if (host_total_kb <= 0 || host_avail_kb < 0 || guest_phys_bytes == 0) {
    return {host_total_kb, host_avail_kb};
  }
  const uint64_t host_bytes = static_cast<uint64_t>(host_total_kb) * 1024ull;
  if (guest_phys_bytes >= host_bytes) {
    return {host_total_kb, host_avail_kb};
  }
  const long guest_total_kb = static_cast<long>(guest_phys_bytes / 1024ull);
  long guest_avail_kb = 0;
  if (guest_used_kb >= 0) {
    guest_avail_kb = guest_used_kb >= guest_total_kb ? 0 : (guest_total_kb - guest_used_kb);
  } else {
    guest_avail_kb = static_cast<long>(
        (static_cast<unsigned __int128>(host_avail_kb) * guest_total_kb) /
        static_cast<uint64_t>(host_total_kb));
  }
  const long capped_avail_kb = host_avail_kb < guest_avail_kb ? host_avail_kb : guest_avail_kb;
  return {guest_total_kb, capped_avail_kb};
}
}  // namespace idroid::device_memory
