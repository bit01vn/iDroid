// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once

#include <atomic>
#include <cerrno>
#include <sys/prctl.h>
#include "substrate_fd_protocol.h"

namespace idroid::substrate_fds {

// Optional L0 extension, documented in docs/contracts/substrate.md.
// Only capability availability is inherited/cached; FD membership is always live.
inline bool owns(int fd) {
  if (fd < IDROID_FD_QUERY_MINIMUM) return false;
  static std::atomic<int> supported{-1};
  const int saved_errno = errno;
  int available = supported.load(std::memory_order_relaxed);
  if (available < 0) {
    const int result = prctl(IDROID_FD_QUERY_PRCTL,
                            static_cast<unsigned long>(IDROID_FD_QUERY_VERSION),
                            static_cast<unsigned long>(IDROID_FD_QUERY_PROBE), 0UL, 0UL);
    available = result == 1;
    if (result >= 0 || errno == EINVAL || errno == ENOSYS)
      supported.store(available, std::memory_order_relaxed);
  }
  const bool owned = available == 1 &&
      prctl(IDROID_FD_QUERY_PRCTL, static_cast<unsigned long>(IDROID_FD_QUERY_VERSION),
            static_cast<unsigned long>(IDROID_FD_QUERY_CHECK),
            static_cast<unsigned long>(fd), 0UL) == 1;
  errno = saved_errno;
  return owned;
}

}  // namespace idroid::substrate_fds
