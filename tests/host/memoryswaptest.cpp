// SPDX-License-Identifier: GPL-3.0-or-later
#include "../../kernel/proc.h"
#include <cstdio>

int main() {
  constexpr long gib_kb = 1024L * 1024;
  // The guest has 4 GiB, but swap is measured across the 32 GiB host.
  const auto calm = idroid::proc::swap_pressure_policy(4 * gib_kb, 1200L * 1024,
      16 * gib_kb, 14 * gib_kb, 0, false, 150, 32 * gib_kb);
  const auto high = idroid::proc::swap_pressure_policy(4 * gib_kb, 1200L * 1024,
      16 * gib_kb, 4 * gib_kb, 0, false, 150, 32 * gib_kb);
  // A 16 GiB cgroup with 4+ GiB swap (swap_used_pct >= 25) and pct < 22 triggers
  // shed_idle_daemons when cgroup_limited == true, while a 32 GiB host basis does not.
  const auto cgroup_high = idroid::proc::swap_pressure_policy(16 * gib_kb, 3 * gib_kb,
      16 * gib_kb, 12 * gib_kb, 0, false, 0, 16 * gib_kb, true);
  const auto host_calm = idroid::proc::swap_pressure_policy(16 * gib_kb, 3 * gib_kb,
      16 * gib_kb, 12 * gib_kb, 0, false, 0, 32 * gib_kb, false);
  if (calm.shed_idle_daemons || calm.elevated_pressure ||
      !high.shed_idle_daemons || !high.elevated_pressure ||
      !cgroup_high.shed_idle_daemons || !cgroup_high.elevated_pressure ||
      host_calm.shed_idle_daemons || host_calm.elevated_pressure ||
      idroid::proc::shed_budget(4 * gib_kb, 1200L * 1024, 16 * gib_kb, 14 * gib_kb,
                                17, 32 * gib_kb) != 0 ||
      idroid::proc::shed_budget(4 * gib_kb, 1200L * 1024, 16 * gib_kb, 4 * gib_kb,
                                17, 32 * gib_kb) != 1) {
    std::puts("memory swap host basis: FAILED");
    return 1;
  }
  std::puts("memory swap host basis: ok");
}
