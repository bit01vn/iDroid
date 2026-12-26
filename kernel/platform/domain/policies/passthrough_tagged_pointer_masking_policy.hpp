// SPDX-License-Identifier: GPL-3.0-or-later

#pragma once

#include <cstdint>

#include "tagged_pointer_masking_policy.hpp"

namespace idroid::platform::domain {

class PassthroughTaggedPointerMaskingPolicy final : public TaggedPointerMaskingPolicy {
 public:
  [[nodiscard]] std::uint64_t normalizeGuestAddress(
      std::uint64_t rawGuestAddress) const noexcept override {
    return rawGuestAddress;
  }

  [[nodiscard]] bool isHardwareBacked() const noexcept override {
    return true;
  }
};

}  // namespace idroid::platform::domain
