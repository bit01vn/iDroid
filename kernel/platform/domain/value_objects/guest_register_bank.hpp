// SPDX-License-Identifier: GPL-3.0-or-later

#pragma once

#include <array>
#include <cstddef>
#include <cstdint>

namespace idroid::platform::domain {

class GuestRegisterBank final {
 public:
  static constexpr std::size_t kGeneralRegisterCount = 31;
  static constexpr std::uint64_t kCarryFlagMask = 1ull << 29;

  constexpr GuestRegisterBank() noexcept = default;

  [[nodiscard]] constexpr std::uint64_t generalRegister(std::size_t index) const noexcept {
    return index < kGeneralRegisterCount ? general_registers_[index] : 0;
  }

  constexpr void setGeneralRegister(std::size_t index, std::uint64_t value) noexcept {
    if (index < kGeneralRegisterCount) {
      general_registers_[index] = value;
    }
  }

  [[nodiscard]] constexpr std::uint64_t stackPointer() const noexcept {
    return stack_pointer_;
  }

  constexpr void setStackPointer(std::uint64_t value) noexcept {
    stack_pointer_ = value;
  }

  [[nodiscard]] constexpr std::uint64_t programCounter() const noexcept {
    return program_counter_;
  }

  constexpr void setProgramCounter(std::uint64_t value) noexcept {
    program_counter_ = value;
  }

  [[nodiscard]] constexpr std::uint64_t processorState() const noexcept {
    return processor_state_;
  }

  constexpr void setProcessorState(std::uint64_t value) noexcept {
    processor_state_ = value;
  }

  constexpr void setCarryFlag(bool enabled) noexcept {
    if (enabled) {
      processor_state_ |= kCarryFlagMask;
    } else {
      processor_state_ &= ~kCarryFlagMask;
    }
  }

  [[nodiscard]] constexpr bool hasCarryFlag() const noexcept {
    return (processor_state_ & kCarryFlagMask) != 0;
  }

  [[nodiscard]] constexpr std::uint64_t threadPointerEl0() const noexcept {
    return thread_pointer_el0_;
  }

  constexpr void setThreadPointerEl0(std::uint64_t value) noexcept {
    thread_pointer_el0_ = value;
  }

  [[nodiscard]] constexpr std::uint64_t threadPointerReadOnlyEl0() const noexcept {
    return thread_pointer_read_only_el0_;
  }

  constexpr void setThreadPointerReadOnlyEl0(std::uint64_t value) noexcept {
    thread_pointer_read_only_el0_ = value;
  }

 private:
  std::array<std::uint64_t, kGeneralRegisterCount> general_registers_{};
  std::uint64_t stack_pointer_ = 0;
  std::uint64_t program_counter_ = 0;
  std::uint64_t processor_state_ = 0;
  std::uint64_t thread_pointer_el0_ = 0;
  std::uint64_t thread_pointer_read_only_el0_ = 0;
};

}  // namespace idroid::platform::domain
