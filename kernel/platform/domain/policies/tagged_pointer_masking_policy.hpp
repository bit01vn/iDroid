// SPDX-License-Identifier: GPL-3.0-or-later

#pragma once

#include <cstdint>

namespace idroid::platform::domain {

class TaggedPointerMaskingPolicy {
 public:
  virtual ~TaggedPointerMaskingPolicy() = default;

  [[nodiscard]] virtual std::uint64_t normalizeGuestAddress(
      std::uint64_t rawGuestAddress) const noexcept = 0;

  [[nodiscard]] virtual bool isHardwareBacked() const noexcept = 0;
};

}  // namespace idroid::platform::domain
