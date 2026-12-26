// SPDX-License-Identifier: GPL-3.0-or-later

#pragma once

#include <cstdint>

#include "tagged_pointer_masking_policy.hpp"

namespace idroid::platform::domain {

class SoftwareTaggedPointerMaskingPolicy final : public TaggedPointerMaskingPolicy {
 public:
  static constexpr std::uint64_t kTopByteIgnoreDataMask = 0x00FFFFFFFFFFFFFFull;

  [[nodiscard]] std::uint64_t normalizeGuestAddress(
      std::uint64_t rawGuestAddress) const noexcept override {
    return rawGuestAddress & kTopByteIgnoreDataMask;
  }

  [[nodiscard]] bool isHardwareBacked() const noexcept override {
    return false;
  }
};

}  // namespace idroid::platform::domain
