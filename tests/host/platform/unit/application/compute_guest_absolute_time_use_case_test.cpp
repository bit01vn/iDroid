// SPDX-License-Identifier: GPL-3.0-or-later

#include <cassert>
#include <cstdint>
#include <cstdio>

#include "platform/application/use_cases/compute_guest_absolute_time_use_case.hpp"
#include "platform/domain/ports/host_counter_port.hpp"
#include "platform/domain/value_objects/hardware_counter_scale.hpp"

using idroid::platform::application::ComputeGuestAbsoluteTimeUseCase;
using idroid::platform::domain::HardwareCounterScale;
using idroid::platform::domain::HostCounterPort;

namespace {

class DeterministicFakeHostCounter final : public HostCounterPort {
 public:
  DeterministicFakeHostCounter(std::uint64_t initialTicks, std::uint64_t frequencyHz) noexcept
      : current_ticks_(initialTicks), frequency_hz_(frequencyHz) {}

  void setCurrentTicks(std::uint64_t ticks) noexcept { current_ticks_ = ticks; }

  [[nodiscard]] std::uint64_t readCurrentTicks() const noexcept override {
    return current_ticks_;
  }

  [[nodiscard]] std::uint64_t frequencyHz() const noexcept override {
    return frequency_hz_;
  }

 private:
  std::uint64_t current_ticks_;
  std::uint64_t frequency_hz_;
};

void shouldReturnBaseFrequencyAtBootAndAdvanceProportionally() {
  DeterministicFakeHostCounter fakeCounter(5000000000ull, 1000000000ull);
  const ComputeGuestAbsoluteTimeUseCase useCase(fakeCounter);
  assert(useCase.bootCounterTicks() == 5000000000ull);
  assert(useCase.execute() == HardwareCounterScale::kAppleTimebaseFrequencyHz);

  fakeCounter.setCurrentTicks(7000000000ull);  // +2 seconds
  const std::uint64_t afterTwoSeconds = useCase.execute();
  assert(afterTwoSeconds >= 71999998ull && afterTwoSeconds <= 72000000ull);
}

void shouldGuardAgainstBackwardCounterDriftWithoutUnderflow() {
  DeterministicFakeHostCounter fakeCounter(10000ull, 24000000ull);
  const ComputeGuestAbsoluteTimeUseCase useCase(fakeCounter);
  fakeCounter.setCurrentTicks(5000ull);  // backward sample
  assert(useCase.execute() == HardwareCounterScale::kAppleTimebaseFrequencyHz);
}

}  // namespace

int main() {
  shouldReturnBaseFrequencyAtBootAndAdvanceProportionally();
  shouldGuardAgainstBackwardCounterDriftWithoutUnderflow();
  std::puts("compute_guest_absolute_time_use_case_test: PASS");
  return 0;
}
