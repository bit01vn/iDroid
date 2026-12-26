// SPDX-License-Identifier: GPL-3.0-or-later

#pragma once

#include <cstdint>

#include "platform/application/contracts/darwin_syscall_dispatch_result.hpp"
#include "platform/domain/ports/guest_execution_context_port.hpp"

namespace idroid::platform::application {

class ApplySyscallResultToGuestContextUseCase final {
 public:
  static constexpr std::uint64_t kArm64InstructionSizeBytes = 4ull;

  void execute(domain::GuestExecutionContextPort& guestContext,
               const DarwinSyscallDispatchResult& result,
               std::uint64_t originalX0,
               std::uint64_t originalX16,
               std::uint64_t originalProcessorState) const noexcept {
    switch (result.kind()) {
      case DarwinSyscallDispatchResult::DispatchKind::kMachReturn:
        guestContext.writeGeneralRegister(0, result.primaryValue());
        return;

      case DarwinSyscallDispatchResult::DispatchKind::kBsdSuccess:
        guestContext.writeGeneralRegister(0, result.primaryValue());
        guestContext.writeGeneralRegister(1, result.secondaryValue());
        guestContext.setCarryFlag(false);
        return;

      case DarwinSyscallDispatchResult::DispatchKind::kBsdError:
        if (result.shouldRecordRestartFrame()) {
          const std::uint64_t currentPc = guestContext.readProgramCounter();
          const std::uint64_t restartPc =
              currentPc >= kArm64InstructionSizeBytes
                  ? (currentPc - kArm64InstructionSizeBytes)
                  : 0ull;
          guestContext.recordSyscallRestartFrame(
              restartPc, originalX0, originalX16, originalProcessorState);
        }
        guestContext.writeGeneralRegister(
            0, static_cast<std::uint64_t>(static_cast<std::uint32_t>(result.darwinErrno())));
        guestContext.setCarryFlag(true);
        return;
    }
  }
};

}  // namespace idroid::platform::application
