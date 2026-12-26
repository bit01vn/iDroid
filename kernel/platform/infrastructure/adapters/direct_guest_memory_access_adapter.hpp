// SPDX-License-Identifier: GPL-3.0-or-later

#pragma once

#include <cstddef>
#include <cstdint>
#include <cstring>

#include "platform/domain/ports/guest_memory_access_port.hpp"

namespace idroid::platform::infrastructure {

class DirectGuestMemoryAccessAdapter final : public domain::GuestMemoryAccessPort {
 public:
  DirectGuestMemoryAccessAdapter(std::uint64_t windowGuestBase,
                                 std::uint8_t* hostBackingBuffer,
                                 std::size_t backingByteLength) noexcept
      : window_guest_base_(windowGuestBase),
        host_backing_buffer_(hostBackingBuffer),
        backing_byte_length_(backingByteLength) {}

  [[nodiscard]] bool readGuestBytes(std::uint64_t normalizedGuestAddress,
                                    void* destinationBuffer,
                                    std::size_t byteCount) const noexcept override {
    if (byteCount == 0) {
      return isOffsetWithinWindow(normalizedGuestAddress, 0);
    }
    if (destinationBuffer == nullptr || host_backing_buffer_ == nullptr) {
      return false;
    }
    if (!isOffsetWithinWindow(normalizedGuestAddress, byteCount)) {
      return false;
    }
    const std::size_t offset =
        static_cast<std::size_t>(normalizedGuestAddress - window_guest_base_);
    std::memcpy(destinationBuffer, host_backing_buffer_ + offset, byteCount);
    return true;
  }

  [[nodiscard]] bool writeGuestBytes(std::uint64_t normalizedGuestAddress,
                                     const void* sourceBuffer,
                                     std::size_t byteCount) noexcept override {
    if (byteCount == 0) {
      return isOffsetWithinWindow(normalizedGuestAddress, 0);
    }
    if (sourceBuffer == nullptr || host_backing_buffer_ == nullptr) {
      return false;
    }
    if (!isOffsetWithinWindow(normalizedGuestAddress, byteCount)) {
      return false;
    }
    const std::size_t offset =
        static_cast<std::size_t>(normalizedGuestAddress - window_guest_base_);
    std::memcpy(host_backing_buffer_ + offset, sourceBuffer, byteCount);
    return true;
  }

 private:
  [[nodiscard]] bool isOffsetWithinWindow(std::uint64_t normalizedGuestAddress,
                                          std::size_t byteCount) const noexcept {
    if (normalizedGuestAddress < window_guest_base_) {
      return false;
    }
    const std::uint64_t relativeOffset = normalizedGuestAddress - window_guest_base_;
    if (relativeOffset > backing_byte_length_) {
      return false;
    }
    return byteCount <= (backing_byte_length_ - static_cast<std::size_t>(relativeOffset));
  }

  std::uint64_t window_guest_base_;
  std::uint8_t* host_backing_buffer_;
  std::size_t backing_byte_length_;
};

}  // namespace idroid::platform::infrastructure
