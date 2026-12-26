// SPDX-License-Identifier: GPL-3.0-or-later

#include <cassert>
#include <cstdint>
#include <cstdio>

#include "platform/infrastructure/adapters/in_memory_guest_execution_context_adapter.hpp"

using idroid::platform::domain::GuestExecutionContextPort;
using idroid::platform::infrastructure::InMemoryGuestExecutionContextAdapter;

namespace {

void shouldReadWriteRegistersAndRecordRestartFrame() {
  InMemoryGuestExecutionContextAdapter adapter;
  GuestExecutionContextPort& port = adapter;

  port.writeGeneralRegister(16, 336ull);
  port.writeProgramCounter(0x180002004ull);
  port.writeProcessorState(0x40000000ull);
  port.setCarryFlag(true);

  assert(port.readGeneralRegister(16) == 336ull);
  assert(port.readProgramCounter() == 0x180002004ull);
  assert((port.readProcessorState() & (1ull << 29)) != 0ull);
  assert(!adapter.hasRecordedRestartFrame());

  port.recordSyscallRestartFrame(0x180002000ull, 0xAAull, 336ull, 0x40000000ull);
  assert(adapter.hasRecordedRestartFrame());
  assert(adapter.restartProgramCounter() == 0x180002000ull);
  assert(adapter.restartOriginalX0() == 0xAAull);
  assert(adapter.restartOriginalX16() == 336ull);
  assert(adapter.restartOriginalProcessorState() == 0x40000000ull);
}

}  // namespace

int main() {
  shouldReadWriteRegistersAndRecordRestartFrame();
  std::puts("in_memory_guest_execution_context_adapter_test: PASS");
  return 0;
}
