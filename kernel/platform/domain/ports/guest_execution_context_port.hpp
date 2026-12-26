// SPDX-License-Identifier: GPL-3.0-or-later

#pragma once

#include <cstddef>
#include <cstdint>

namespace idroid::platform::domain {

class GuestExecutionContextPort {
 public:
  virtual ~GuestExecutionContextPort() = default;

  [[nodiscard]] virtual std::uint64_t readGeneralRegister(std::size_t index) const noexcept = 0;
  virtual void writeGeneralRegister(std::size_t index, std::uint64_t value) noexcept = 0;

  [[nodiscard]] virtual std::uint64_t readProgramCounter() const noexcept = 0;
  virtual void writeProgramCounter(std::uint64_t value) noexcept = 0;

  [[nodiscard]] virtual std::uint64_t readProcessorState() const noexcept = 0;
  virtual void writeProcessorState(std::uint64_t value) noexcept = 0;

  virtual void setCarryFlag(bool enabled) noexcept = 0;

  virtual void recordSyscallRestartFrame(std::uint64_t restartProgramCounter,
                                         std::uint64_t originalX0,
                                         std::uint64_t originalX16,
                                         std::uint64_t originalProcessorState) noexcept = 0;
};

}  // namespace idroid::platform::domain
