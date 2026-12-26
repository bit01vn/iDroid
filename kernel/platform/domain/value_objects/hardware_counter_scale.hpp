// SPDX-License-Identifier: GPL-3.0-or-later

#pragma once

#include <cstdint>

namespace idroid::platform::domain {

class HardwareCounterScale final {
 public:
  __extension__ using UnsignedInt128 = unsigned __int128;

  static constexpr std::uint64_t kAppleTimebaseFrequencyHz = 24000000ull;
  static constexpr std::uint64_t kAppleTimebaseNumerator = 125ull;
  static constexpr std::uint64_t kAppleTimebaseDenominator = 3ull;

  [[nodiscard]] static constexpr HardwareCounterScale fromHostFrequencyHz(
      std::uint64_t hostFrequencyHz) noexcept {
    if (hostFrequencyHz == 0) {
      return HardwareCounterScale(0, 0, false);
    }
    const std::uint64_t integerFactor = kAppleTimebaseFrequencyHz / hostFrequencyHz;
    const std::uint64_t remainder = kAppleTimebaseFrequencyHz % hostFrequencyHz;
    const std::uint64_t fractionalFactor = static_cast<std::uint64_t>(
        (static_cast<UnsignedInt128>(remainder) << 64) / hostFrequencyHz);
    return HardwareCounterScale(integerFactor, fractionalFactor, true);
  }

  [[nodiscard]] constexpr bool isValid() const noexcept {
    return is_valid_;
  }

  [[nodiscard]] constexpr std::uint64_t integerMultiplier() const noexcept {
    return integer_multiplier_;
  }

  [[nodiscard]] constexpr std::uint64_t fractionalMultiplier() const noexcept {
    return fractional_multiplier_;
  }

  [[nodiscard]] constexpr std::uint64_t scaleElapsedTicks(
      std::uint64_t elapsedHostTicks) const noexcept {
    if (!is_valid_) {
      return 0;
    }
    const std::uint64_t fractionalContribution = static_cast<std::uint64_t>(
        (static_cast<UnsignedInt128>(elapsedHostTicks) * fractional_multiplier_) >> 64);
    return elapsedHostTicks * integer_multiplier_ + fractionalContribution;
  }

  [[nodiscard]] static constexpr std::uint64_t ticksToNanosecondsSaturating(
      std::uint64_t appleTimebaseTicks) noexcept {
    const UnsignedInt128 nanoseconds =
        (static_cast<UnsignedInt128>(appleTimebaseTicks) * kAppleTimebaseNumerator) /
        kAppleTimebaseDenominator;
    return nanoseconds > UINT64_MAX ? UINT64_MAX : static_cast<std::uint64_t>(nanoseconds);
  }

 private:
  constexpr HardwareCounterScale(std::uint64_t integerMultiplier,
                                 std::uint64_t fractionalMultiplier,
                                 bool isValid) noexcept
      : integer_multiplier_(integerMultiplier),
        fractional_multiplier_(fractionalMultiplier),
        is_valid_(isValid) {}

  std::uint64_t integer_multiplier_;
  std::uint64_t fractional_multiplier_;
  bool is_valid_;
};

}  // namespace idroid::platform::domain
