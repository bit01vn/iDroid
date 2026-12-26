// SPDX-License-Identifier: GPL-3.0-or-later

#pragma once

#include <cstdint>
#include <optional>

namespace idroid::platform::domain {

class GuestMemoryRange final {
 public:
  static constexpr std::uint64_t kGuestPageSize = 0x4000ull;
  static constexpr std::uint64_t kMinimumGuestLowerBound = 0x100000000ull;   // 4 GiB
  static constexpr std::uint64_t kIosDefaultUpperBound = 0x1800000000ull;    // 96 GiB
  static constexpr std::uint64_t kMacOsMaximumUpperBound = 0x3000000000ull;  // 192 GiB

  [[nodiscard]] static constexpr GuestMemoryRange forIosDefault() noexcept {
    return GuestMemoryRange(kMinimumGuestLowerBound, kIosDefaultUpperBound);
  }

  [[nodiscard]] static constexpr GuestMemoryRange forMacOs() noexcept {
    return GuestMemoryRange(kMinimumGuestLowerBound, kMacOsMaximumUpperBound);
  }

  [[nodiscard]] static constexpr std::optional<GuestMemoryRange> createChecked(
      std::uint64_t lowerBound,
      std::uint64_t upperBound) noexcept {
    if ((lowerBound & (kGuestPageSize - 1)) != 0) {
      return std::nullopt;
    }
    if ((upperBound & (kGuestPageSize - 1)) != 0) {
      return std::nullopt;
    }
    if (lowerBound < kMinimumGuestLowerBound || upperBound > kMacOsMaximumUpperBound) {
      return std::nullopt;
    }
    if (lowerBound >= upperBound) {
      return std::nullopt;
    }
    return GuestMemoryRange(lowerBound, upperBound);
  }

  [[nodiscard]] constexpr std::uint64_t lowerBound() const noexcept {
    return lower_bound_;
  }

  [[nodiscard]] constexpr std::uint64_t upperBound() const noexcept {
    return upper_bound_;
  }

  [[nodiscard]] constexpr bool containsAddress(std::uint64_t address) const noexcept {
    return address >= lower_bound_ && address < upper_bound_;
  }

  [[nodiscard]] constexpr bool containsRange(std::uint64_t address,
                                             std::uint64_t length) const noexcept {
    if (address < lower_bound_ || address > upper_bound_) {
      return false;
    }
    if (length == 0) {
      return address < upper_bound_;
    }
    return length <= (upper_bound_ - address);
  }

  [[nodiscard]] static constexpr std::uint64_t roundUpToGuestPage(std::uint64_t value) noexcept {
    if (value > UINT64_MAX - (kGuestPageSize - 1)) {
      return UINT64_MAX & ~(kGuestPageSize - 1);
    }
    return (value + kGuestPageSize - 1) & ~(kGuestPageSize - 1);
  }

  [[nodiscard]] static constexpr std::uint64_t roundDownToGuestPage(std::uint64_t value) noexcept {
    return value & ~(kGuestPageSize - 1);
  }

 private:
  constexpr GuestMemoryRange(std::uint64_t lowerBound, std::uint64_t upperBound) noexcept
      : lower_bound_(lowerBound), upper_bound_(upperBound) {}

  std::uint64_t lower_bound_;
  std::uint64_t upper_bound_;
};

}  // namespace idroid::platform::domain
