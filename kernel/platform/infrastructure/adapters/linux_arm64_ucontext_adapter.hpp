// SPDX-License-Identifier: GPL-3.0-or-later

#pragma once

#if defined(__aarch64__) && defined(__linux__)

#include <cstddef>
#include <cstdint>
#include <ucontext.h>

#include "platform/domain/ports/guest_execution_context_port.hpp"
#include "platform/domain/value_objects/guest_register_bank.hpp"

namespace idroid::platform::infrastructure {

class LinuxArm64UcontextAdapter final : public domain::GuestExecutionContextPort {
 public:
  using RestartFrameRecorder = void (*)(void* opaqueContext,
                                        std::uint64_t restartProgramCounter,
                                        std::uint64_t originalX0,
                                        std::uint64_t originalX16,
                                        std::uint64_t originalProcessorState) noexcept;

  explicit LinuxArm64UcontextAdapter(ucontext_t* signalContext,
                                     RestartFrameRecorder restartRecorder = nullptr,
                                     void* recorderContext = nullptr) noexcept
      : signal_context_(signalContext),
        restart_recorder_(restartRecorder),
        recorder_context_(recorderContext) {}

  [[nodiscard]] std::uint64_t readGeneralRegister(std::size_t index) const noexcept override {
    if (signal_context_ == nullptr ||
        index >= domain::GuestRegisterBank::kGeneralRegisterCount) {
      return 0ull;
    }
    return static_cast<std::uint64_t>(signal_context_->uc_mcontext.regs[index]);
  }

  void writeGeneralRegister(std::size_t index, std::uint64_t value) noexcept override {
    if (signal_context_ == nullptr ||
        index >= domain::GuestRegisterBank::kGeneralRegisterCount) {
      return;
    }
    signal_context_->uc_mcontext.regs[index] = value;
  }

  [[nodiscard]] std::uint64_t readProgramCounter() const noexcept override {
    if (signal_context_ == nullptr) {
      return 0ull;
    }
    return static_cast<std::uint64_t>(signal_context_->uc_mcontext.pc);
  }

  void writeProgramCounter(std::uint64_t value) noexcept override {
    if (signal_context_ != nullptr) {
      signal_context_->uc_mcontext.pc = value;
    }
  }

  [[nodiscard]] std::uint64_t readProcessorState() const noexcept override {
    if (signal_context_ == nullptr) {
      return 0ull;
    }
    return static_cast<std::uint64_t>(signal_context_->uc_mcontext.pstate);
  }

  void writeProcessorState(std::uint64_t value) noexcept override {
    if (signal_context_ != nullptr) {
      signal_context_->uc_mcontext.pstate = value;
    }
  }

  void setCarryFlag(bool enabled) noexcept override {
    if (signal_context_ == nullptr) {
      return;
    }
    if (enabled) {
      signal_context_->uc_mcontext.pstate |= domain::GuestRegisterBank::kCarryFlagMask;
    } else {
      signal_context_->uc_mcontext.pstate &= ~domain::GuestRegisterBank::kCarryFlagMask;
    }
  }

  void recordSyscallRestartFrame(std::uint64_t restartProgramCounter,
                                 std::uint64_t originalX0,
                                 std::uint64_t originalX16,
                                 std::uint64_t originalProcessorState) noexcept override {
    if (restart_recorder_ != nullptr) {
      restart_recorder_(recorder_context_,
                        restartProgramCounter,
                        originalX0,
                        originalX16,
                        originalProcessorState);
    }
  }

 private:
  ucontext_t* signal_context_;
  RestartFrameRecorder restart_recorder_;
  void* recorder_context_;
};

}  // namespace idroid::platform::infrastructure

#endif
