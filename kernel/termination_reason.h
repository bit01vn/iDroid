// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include <cstdint>
#include "log.h"

namespace idroid::termination_reason {
inline void record(int32_t caller, int32_t target, uint64_t reason_namespace,
                   uint64_t code, uint64_t flags, const char* reason) {
  logf("ikernel: terminate_with_payload: pid %d ends pid %d namespace %#llx code %#llx flags %#llx: %s",
       caller, target, static_cast<unsigned long long>(reason_namespace),
       static_cast<unsigned long long>(code), static_cast<unsigned long long>(flags), reason);
}
}  // namespace idroid::termination_reason
