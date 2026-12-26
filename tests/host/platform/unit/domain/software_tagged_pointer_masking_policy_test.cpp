// SPDX-License-Identifier: GPL-3.0-or-later

#include <cassert>
#include <cstdint>
#include <cstdio>

#include "platform/domain/policies/software_tagged_pointer_masking_policy.hpp"

using idroid::platform::domain::SoftwareTaggedPointerMaskingPolicy;
using idroid::platform::domain::TaggedPointerMaskingPolicy;

namespace {

void shouldStripTopByteTagBitsAndPreserveLower56Bits() {
  const SoftwareTaggedPointerMaskingPolicy policy;
  const TaggedPointerMaskingPolicy& abstraction = policy;

  assert(!abstraction.isHardwareBacked());
  assert(abstraction.normalizeGuestAddress(0xFF00000180004000ull) == 0x0000000180004000ull);
  assert(abstraction.normalizeGuestAddress(0xB4123456789ABCDEull) == 0x00123456789ABCDEull);
  assert(abstraction.normalizeGuestAddress(0x0000000180000000ull) == 0x0000000180000000ull);
}

}  // namespace

int main() {
  shouldStripTopByteTagBitsAndPreserveLower56Bits();
  std::puts("software_tagged_pointer_masking_policy_test: PASS");
  return 0;
}
