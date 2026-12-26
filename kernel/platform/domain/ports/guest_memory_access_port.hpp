// SPDX-License-Identifier: GPL-3.0-or-later

#pragma once

#include <cstddef>
#include <cstdint>

namespace idroid::platform::domain {

class GuestMemoryAccessPort {
 public:
  virtual ~GuestMemoryAccessPort() = default;

  [[nodiscard]] virtual bool readGuestBytes(std::uint64_t normalizedGuestAddress,
                                            void* destinationBuffer,
                                            std::size_t byteCount) const noexcept = 0;

  [[nodiscard]] virtual bool writeGuestBytes(std::uint64_t normalizedGuestAddress,
                                             const void* sourceBuffer,
                                             std::size_t byteCount) noexcept = 0;
};

}  // namespace idroid::platform::domain
