// SPDX-License-Identifier: GPL-3.0-or-later

#pragma once

#include <cstddef>
#include <cstdint>

#include "platform/domain/policies/tagged_pointer_masking_policy.hpp"
#include "platform/domain/ports/guest_memory_access_port.hpp"
#include "platform/domain/value_objects/guest_memory_range.hpp"

namespace idroid::platform::application {

class CopyGuestMemoryUseCase final {
 public:
  CopyGuestMemoryUseCase(const domain::GuestMemoryRange& guestRange,
                         const domain::TaggedPointerMaskingPolicy& maskingPolicy,
                         domain::GuestMemoryAccessPort& memoryAccessPort) noexcept
      : guest_range_(guestRange),
        masking_policy_(maskingPolicy),
        memory_access_port_(memoryAccessPort) {}

  [[nodiscard]] bool copyIn(void* hostDestination,
                            std::uint64_t rawGuestSource,
                            std::size_t byteCount) const noexcept {
    const std::uint64_t normalizedAddress =
        masking_policy_.normalizeGuestAddress(rawGuestSource);
    if (!guest_range_.containsRange(normalizedAddress, static_cast<std::uint64_t>(byteCount))) {
      return false;
    }
    if (byteCount == 0) {
      return true;
    }
    if (hostDestination == nullptr) {
      return false;
    }
    return memory_access_port_.readGuestBytes(normalizedAddress, hostDestination, byteCount);
  }

  [[nodiscard]] bool copyOut(std::uint64_t rawGuestDestination,
                             const void* hostSource,
                             std::size_t byteCount) const noexcept {
    const std::uint64_t normalizedAddress =
        masking_policy_.normalizeGuestAddress(rawGuestDestination);
    if (!guest_range_.containsRange(normalizedAddress, static_cast<std::uint64_t>(byteCount))) {
      return false;
    }
    if (byteCount == 0) {
      return true;
    }
    if (hostSource == nullptr) {
      return false;
    }
    return memory_access_port_.writeGuestBytes(normalizedAddress, hostSource, byteCount);
  }

 private:
  domain::GuestMemoryRange guest_range_;
  const domain::TaggedPointerMaskingPolicy& masking_policy_;
  domain::GuestMemoryAccessPort& memory_access_port_;
};

}  // namespace idroid::platform::application
