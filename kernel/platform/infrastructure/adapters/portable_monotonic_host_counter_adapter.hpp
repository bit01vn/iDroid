// SPDX-License-Identifier: GPL-3.0-or-later

#pragma once

#include <chrono>
#include <cstdint>

#include "platform/domain/ports/host_counter_port.hpp"

namespace idroid::platform::infrastructure {

class PortableMonotonicHostCounterAdapter final : public domain::HostCounterPort {
 public:
  static constexpr std::uint64_t kNanosecondsPerSecond = 1000000000ull;

  [[nodiscard]] std::uint64_t readCurrentTicks() const noexcept override {
#if defined(__aarch64__)
    std::uint64_t counterValue = 0;
    asm volatile("isb; mrs %0, cntvct_el0" : "=r"(counterValue));
    return counterValue;
#else
    const auto now = std::chrono::steady_clock::now().time_since_epoch();
    const auto nanoseconds =
        std::chrono::duration_cast<std::chrono::nanoseconds>(now).count();
    return nanoseconds > 0 ? static_cast<std::uint64_t>(nanoseconds) : 0ull;
#endif
  }

  [[nodiscard]] std::uint64_t frequencyHz() const noexcept override {
#if defined(__aarch64__)
    std::uint64_t frequencyValue = 0;
    asm volatile("mrs %0, cntfrq_el0" : "=r"(frequencyValue));
    return frequencyValue;
#else
    return kNanosecondsPerSecond;
#endif
  }
};

}  // namespace idroid::platform::infrastructure
