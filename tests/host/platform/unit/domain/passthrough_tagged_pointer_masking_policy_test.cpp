// SPDX-License-Identifier: GPL-3.0-or-later

#include <cassert>
#include <cstdint>
#include <cstdio>

#include "platform/domain/policies/passthrough_tagged_pointer_masking_policy.hpp"

using idroid::platform::domain::PassthroughTaggedPointerMaskingPolicy;
using idroid::platform::domain::TaggedPointerMaskingPolicy;

namespace {

void shouldPreserveRawGuestAddressWhenHardwareMaskingIsActive() {
  const PassthroughTaggedPointerMaskingPolicy policy;
  const TaggedPointerMaskingPolicy& abstraction = policy;

  assert(abstraction.isHardwareBacked());
  assert(abstraction.normalizeGuestAddress(0xB400000180004000ull) == 0xB400000180004000ull);
  assert(abstraction.normalizeGuestAddress(0x0000000180000000ull) == 0x0000000180000000ull);
}

}  // namespace

int main() {
  shouldPreserveRawGuestAddressWhenHardwareMaskingIsActive();
  std::puts("passthrough_tagged_pointer_masking_policy_test: PASS");
  return 0;
}
