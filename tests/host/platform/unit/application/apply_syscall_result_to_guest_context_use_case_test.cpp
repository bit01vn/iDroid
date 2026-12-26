// SPDX-License-Identifier: GPL-3.0-or-later

#include <cassert>
#include <cstdint>
#include <cstdio>

#include "platform/application/contracts/darwin_syscall_dispatch_result.hpp"
#include "platform/application/use_cases/apply_syscall_result_to_guest_context_use_case.hpp"
#include "platform/infrastructure/adapters/in_memory_guest_execution_context_adapter.hpp"

using idroid::platform::application::ApplySyscallResultToGuestContextUseCase;
using idroid::platform::application::DarwinSyscallDispatchResult;
using idroid::platform::infrastructure::InMemoryGuestExecutionContextAdapter;

namespace {

void shouldApplyBsdSuccessClearingCarryAndWritingX0AndX1() {
  InMemoryGuestExecutionContextAdapter context;
  context.setCarryFlag(true);
  const ApplySyscallResultToGuestContextUseCase useCase;

  useCase.execute(context, DarwinSyscallDispatchResult::bsdSuccess(42ull, 99ull), 1ull, 2ull, 0ull);
  assert(context.readGeneralRegister(0) == 42ull);
  assert(context.readGeneralRegister(1) == 99ull);
  assert(!context.registerBank().hasCarryFlag());
  assert(!context.hasRecordedRestartFrame());
}

void shouldSetCarryFlagAndRecordRestartFrameOnRestartableEintr() {
  InMemoryGuestExecutionContextAdapter context;
  context.writeProgramCounter(0x180001004ull);
  const ApplySyscallResultToGuestContextUseCase useCase;

  useCase.execute(
      context,
      DarwinSyscallDispatchResult::bsdError(DarwinSyscallDispatchResult::kDarwinEintr, true),
      0x1111ull,
      3ull,
      0x60000000ull);

  assert(context.readGeneralRegister(0) ==
         static_cast<std::uint64_t>(DarwinSyscallDispatchResult::kDarwinEintr));
  assert(context.registerBank().hasCarryFlag());
  assert(context.hasRecordedRestartFrame());
  assert(context.restartProgramCounter() == 0x180001000ull);
  assert(context.restartOriginalX0() == 0x1111ull);
  assert(context.restartOriginalX16() == 3ull);
  assert(context.restartOriginalProcessorState() == 0x60000000ull);
}

void shouldWriteMachReturnCodeToX0WithoutMutatingCarryFlag() {
  InMemoryGuestExecutionContextAdapter context;
  context.setCarryFlag(true);
  const ApplySyscallResultToGuestContextUseCase useCase;

  useCase.execute(context, DarwinSyscallDispatchResult::machReturn(0x10000003ull), 0ull, 0ull, 0ull);
  assert(context.readGeneralRegister(0) == 0x10000003ull);
  assert(context.registerBank().hasCarryFlag());
}

}  // namespace

int main() {
  shouldApplyBsdSuccessClearingCarryAndWritingX0AndX1();
  shouldSetCarryFlagAndRecordRestartFrameOnRestartableEintr();
  shouldWriteMachReturnCodeToX0WithoutMutatingCarryFlag();
  std::puts("apply_syscall_result_to_guest_context_use_case_test: PASS");
  return 0;
}
