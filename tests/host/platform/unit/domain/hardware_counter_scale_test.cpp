// SPDX-License-Identifier: GPL-3.0-or-later

#include <cassert>
#include <cstdint>
#include <cstdio>

#include "platform/domain/value_objects/hardware_counter_scale.hpp"

using idroid::platform::domain::HardwareCounterScale;

namespace {

void shouldScaleOneGHzHostCounterTo24MHzAppleTimebaseAccurately() {
  const HardwareCounterScale scale = HardwareCounterScale::fromHostFrequencyHz(1000000000ull);
  assert(scale.isValid());
  const std::uint64_t oneSecondTicks = scale.scaleElapsedTicks(1000000000ull);
  assert(oneSecondTicks >= 23999999ull && oneSecondTicks <= 24000000ull);

  const std::uint64_t ns = HardwareCounterScale::ticksToNanosecondsSaturating(24000000ull);
  assert(ns == 1000000000ull);
}

void shouldRejectZeroHostFrequencyWithoutDivisionByZero() {
  const HardwareCounterScale invalid = HardwareCounterScale::fromHostFrequencyHz(0ull);
  assert(!invalid.isValid());
  assert(invalid.scaleElapsedTicks(123456ull) == 0ull);
}

void shouldSaturateNanosecondsAtUint64MaxOnExtremeDeadlines() {
  const std::uint64_t saturated = HardwareCounterScale::ticksToNanosecondsSaturating(UINT64_MAX);
  assert(saturated == UINT64_MAX);
}

}  // namespace

int main() {
  shouldScaleOneGHzHostCounterTo24MHzAppleTimebaseAccurately();
  shouldRejectZeroHostFrequencyWithoutDivisionByZero();
  shouldSaturateNanosecondsAtUint64MaxOnExtremeDeadlines();
  std::puts("hardware_counter_scale_test: PASS");
  return 0;
}
