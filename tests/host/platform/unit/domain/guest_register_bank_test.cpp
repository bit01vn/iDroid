// SPDX-License-Identifier: GPL-3.0-or-later

#include <cassert>
#include <cstdint>
#include <cstdio>

#include "platform/domain/value_objects/guest_register_bank.hpp"

using idroid::platform::domain::GuestRegisterBank;

namespace {

void shouldReadAndWriteAllGeneralRegistersWithinBounds() {
  GuestRegisterBank bank;
  for (std::size_t index = 0; index < GuestRegisterBank::kGeneralRegisterCount; ++index) {
    bank.setGeneralRegister(index, 0x1000ull + index);
  }
  for (std::size_t index = 0; index < GuestRegisterBank::kGeneralRegisterCount; ++index) {
    assert(bank.generalRegister(index) == 0x1000ull + index);
  }
  bank.setStackPointer(0x16FDFF000ull);
  bank.setProgramCounter(0x180001000ull);
  bank.setThreadPointerEl0(0x200000000ull);
  bank.setThreadPointerReadOnlyEl0(0x200004000ull);
  assert(bank.stackPointer() == 0x16FDFF000ull);
  assert(bank.programCounter() == 0x180001000ull);
  assert(bank.threadPointerEl0() == 0x200000000ull);
  assert(bank.threadPointerReadOnlyEl0() == 0x200004000ull);
}

void shouldIgnoreOutOfRangeRegisterIndicesSafely() {
  GuestRegisterBank bank;
  bank.setGeneralRegister(31, 0xDEADBEEFull);
  bank.setGeneralRegister(999, 0xCAFEBABEull);
  assert(bank.generalRegister(31) == 0ull);
  assert(bank.generalRegister(999) == 0ull);
}

void shouldToggleCarryFlagBit29WithoutMutatingOtherProcessorStateBits() {
  GuestRegisterBank bank;
  constexpr std::uint64_t kOtherFlags = (1ull << 31) | (1ull << 30) | (1ull << 28);
  bank.setProcessorState(kOtherFlags);
  assert(!bank.hasCarryFlag());

  bank.setCarryFlag(true);
  assert(bank.hasCarryFlag());
  assert(bank.processorState() == (kOtherFlags | GuestRegisterBank::kCarryFlagMask));

  bank.setCarryFlag(false);
  assert(!bank.hasCarryFlag());
  assert(bank.processorState() == kOtherFlags);
}

}  // namespace

int main() {
  shouldReadAndWriteAllGeneralRegistersWithinBounds();
  shouldIgnoreOutOfRangeRegisterIndicesSafely();
  shouldToggleCarryFlagBit29WithoutMutatingOtherProcessorStateBits();
  std::puts("guest_register_bank_test: PASS");
  return 0;
}
