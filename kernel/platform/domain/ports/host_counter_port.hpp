// SPDX-License-Identifier: GPL-3.0-or-later

#pragma once

#include <cstdint>

namespace idroid::platform::domain {

class HostCounterPort {
 public:
  virtual ~HostCounterPort() = default;

  [[nodiscard]] virtual std::uint64_t readCurrentTicks() const noexcept = 0;
  [[nodiscard]] virtual std::uint64_t frequencyHz() const noexcept = 0;
};

}  // namespace idroid::platform::domain
