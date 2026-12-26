// SPDX-License-Identifier: GPL-3.0-or-later

#pragma once

#include <cstddef>
#include <cstdint>

#include "platform/domain/ports/guest_execution_context_port.hpp"
#include "platform/domain/value_objects/guest_register_bank.hpp"

namespace idroid::platform::infrastructure {

class InMemoryGuestExecutionContextAdapter final : public domain::GuestExecutionContextPort {
 public:
  InMemoryGuestExecutionContextAdapter() noexcept = default;

  [[nodiscard]] std::uint64_t readGeneralRegister(std::size_t index) const noexcept override {
    return register_bank_.generalRegister(index);
  }

  void writeGeneralRegister(std::size_t index, std::uint64_t value) noexcept override {
    register_bank_.setGeneralRegister(index, value);
  }

  [[nodiscard]] std::uint64_t readProgramCounter() const noexcept override {
    return register_bank_.programCounter();
  }

  void writeProgramCounter(std::uint64_t value) noexcept override {
    register_bank_.setProgramCounter(value);
  }

  [[nodiscard]] std::uint64_t readProcessorState() const noexcept override {
    return register_bank_.processorState();
  }

  void writeProcessorState(std::uint64_t value) noexcept override {
    register_bank_.setProcessorState(value);
  }

  void setCarryFlag(bool enabled) noexcept override {
    register_bank_.setCarryFlag(enabled);
  }

  void recordSyscallRestartFrame(std::uint64_t restartProgramCounter,
                                 std::uint64_t originalX0,
                                 std::uint64_t originalX16,
                                 std::uint64_t originalProcessorState) noexcept override {
    has_restart_frame_ = true;
    restart_program_counter_ = restartProgramCounter;
    restart_original_x0_ = originalX0;
    restart_original_x16_ = originalX16;
    restart_original_processor_state_ = originalProcessorState;
  }

  [[nodiscard]] bool hasRecordedRestartFrame() const noexcept {
    return has_restart_frame_;
  }

  [[nodiscard]] std::uint64_t restartProgramCounter() const noexcept {
    return restart_program_counter_;
  }

  [[nodiscard]] std::uint64_t restartOriginalX0() const noexcept {
    return restart_original_x0_;
  }

  [[nodiscard]] std::uint64_t restartOriginalX16() const noexcept {
    return restart_original_x16_;
  }

  [[nodiscard]] std::uint64_t restartOriginalProcessorState() const noexcept {
    return restart_original_processor_state_;
  }

  [[nodiscard]] const domain::GuestRegisterBank& registerBank() const noexcept {
    return register_bank_;
  }

  [[nodiscard]] domain::GuestRegisterBank& registerBank() noexcept {
    return register_bank_;
  }

 private:
  domain::GuestRegisterBank register_bank_{};
  bool has_restart_frame_ = false;
  std::uint64_t restart_program_counter_ = 0;
  std::uint64_t restart_original_x0_ = 0;
  std::uint64_t restart_original_x16_ = 0;
  std::uint64_t restart_original_processor_state_ = 0;
};

}  // namespace idroid::platform::infrastructure
