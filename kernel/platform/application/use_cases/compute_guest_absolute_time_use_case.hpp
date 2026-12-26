// SPDX-License-Identifier: GPL-3.0-or-later

#pragma once

#include <cstdint>

#include "platform/domain/ports/host_counter_port.hpp"
#include "platform/domain/value_objects/hardware_counter_scale.hpp"

namespace idroid::platform::application {

class ComputeGuestAbsoluteTimeUseCase final {
 public:
  explicit ComputeGuestAbsoluteTimeUseCase(const domain::HostCounterPort& hostCounter) noexcept
      : host_counter_(hostCounter),
        scale_(domain::HardwareCounterScale::fromHostFrequencyHz(hostCounter.frequencyHz())),
        boot_counter_ticks_(hostCounter.readCurrentTicks()) {}

  [[nodiscard]] std::uint64_t execute() const noexcept {
    const std::uint64_t currentTicks = host_counter_.readCurrentTicks();
    const std::uint64_t elapsedTicks =
        currentTicks >= boot_counter_ticks_ ? (currentTicks - boot_counter_ticks_) : 0ull;
    return domain::HardwareCounterScale::kAppleTimebaseFrequencyHz +
           scale_.scaleElapsedTicks(elapsedTicks);
  }

  [[nodiscard]] std::uint64_t bootCounterTicks() const noexcept {
    return boot_counter_ticks_;
  }

  [[nodiscard]] const domain::HardwareCounterScale& scale() const noexcept {
    return scale_;
  }

 private:
  const domain::HostCounterPort& host_counter_;
  domain::HardwareCounterScale scale_;
  std::uint64_t boot_counter_ticks_;
};

}  // namespace idroid::platform::application
