// SPDX-License-Identifier: GPL-3.0-or-later
// Exercises the production Mach reporting functions without loading firmware.
#include "../../kernel/mig.cpp"
#include <cstdlib>

namespace idroid {
uint32_t g_log_mask = 0;
void logf(const char*, ...) {}
}

extern "C" FILE* __wrap_fopen(const char*, const char*) {
  static char information[] = "MemTotal: 16777216 kB\nMemFree: 4194304 kB\n"
      "Active: 4194304 kB\nInactive: 4194304 kB\nUnevictable: 0 kB\n"
      "Active(file): 1048576 kB\nActive(anon): 3145728 kB\n";
  return fmemopen(information, sizeof information - 1, "r");
}

int main() {
  idroid::path::set_root("/nonexistent-idroid-memory-test");
  if (!idroid::identity::configure_device_model("iPad14,1")) return 1;
  int32_t basic[12]{};
  if (idroid::mig::host_info(1, basic, 12) != 12) return 2;
  uint64_t memory = 0;
  memcpy(&memory, basic + 10, sizeof memory);
  if (memory != (4ull << 30)) return 3;
  int32_t statistics[40]{};
  bool occupancy = false;
  if (idroid::mig::vm_stats(statistics, 40, &occupancy) != 40 || !occupancy) return 4;
  // Each 4 GiB host category becomes 1 GiB of guest pages at 16 KiB/page.
  if (statistics[0] != 65536 || statistics[1] != 65536 || statistics[2] != 65536 ||
      statistics[34] != 16384 || statistics[35] != 49152) return 5;
  std::puts("DEVICE_MEMORY_MACH_API_OK bytes=4294967296");
}
