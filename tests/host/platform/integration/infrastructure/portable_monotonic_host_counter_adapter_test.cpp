// SPDX-License-Identifier: GPL-3.0-or-later

#include <cassert>
#include <cstdint>
#include <cstdio>

#include "platform/infrastructure/adapters/portable_monotonic_host_counter_adapter.hpp"

using idroid::platform::domain::HostCounterPort;
using idroid::platform::infrastructure::PortableMonotonicHostCounterAdapter;

namespace {

void shouldReportPositiveFrequencyAndNonDecreasingTicks() {
  const PortableMonotonicHostCounterAdapter adapter;
  const HostCounterPort& port = adapter;

  assert(port.frequencyHz() > 0ull);
  const std::uint64_t firstSample = port.readCurrentTicks();
  const std::uint64_t secondSample = port.readCurrentTicks();
  assert(secondSample >= firstSample);
}

}  // namespace

int main() {
  shouldReportPositiveFrequencyAndNonDecreasingTicks();
  std::puts("portable_monotonic_host_counter_adapter_test: PASS");
  return 0;
}
