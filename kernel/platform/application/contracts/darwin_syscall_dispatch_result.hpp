// SPDX-License-Identifier: GPL-3.0-or-later

#pragma once

#include <cstdint>

namespace idroid::platform::application {

class DarwinSyscallDispatchResult final {
 public:
  enum class DispatchKind : std::uint8_t {
    kBsdSuccess = 0,
    kBsdError = 1,
    kMachReturn = 2,
  };

  static constexpr std::int32_t kDarwinEintr = 4;

  [[nodiscard]] static constexpr DarwinSyscallDispatchResult bsdSuccess(
      std::uint64_t primaryValue,
      std::uint64_t secondaryValue = 0) noexcept {
    return DarwinSyscallDispatchResult(
        DispatchKind::kBsdSuccess, primaryValue, secondaryValue, 0, false);
  }

  [[nodiscard]] static constexpr DarwinSyscallDispatchResult bsdError(
      std::int32_t darwinErrno,
      bool allowRestartOnEintr = false) noexcept {
    return DarwinSyscallDispatchResult(
        DispatchKind::kBsdError, 0, 0, darwinErrno, allowRestartOnEintr);
  }

  [[nodiscard]] static constexpr DarwinSyscallDispatchResult machReturn(
      std::uint64_t kernReturnCode) noexcept {
    return DarwinSyscallDispatchResult(
        DispatchKind::kMachReturn, kernReturnCode, 0, 0, false);
  }

  [[nodiscard]] constexpr DispatchKind kind() const noexcept {
    return kind_;
  }

  [[nodiscard]] constexpr std::uint64_t primaryValue() const noexcept {
    return primary_value_;
  }

  [[nodiscard]] constexpr std::uint64_t secondaryValue() const noexcept {
    return secondary_value_;
  }

  [[nodiscard]] constexpr std::int32_t darwinErrno() const noexcept {
    return darwin_errno_;
  }

  [[nodiscard]] constexpr bool shouldRecordRestartFrame() const noexcept {
    return kind_ == DispatchKind::kBsdError &&
           allow_restart_on_eintr_ &&
           darwin_errno_ == kDarwinEintr;
  }

 private:
  constexpr DarwinSyscallDispatchResult(DispatchKind kind,
                                        std::uint64_t primaryValue,
                                        std::uint64_t secondaryValue,
                                        std::int32_t darwinErrno,
                                        bool allowRestartOnEintr) noexcept
      : kind_(kind),
        primary_value_(primaryValue),
        secondary_value_(secondaryValue),
        darwin_errno_(darwinErrno),
        allow_restart_on_eintr_(allowRestartOnEintr) {}

  DispatchKind kind_;
  std::uint64_t primary_value_;
  std::uint64_t secondary_value_;
  std::int32_t darwin_errno_;
  bool allow_restart_on_eintr_;
};

}  // namespace idroid::platform::application
