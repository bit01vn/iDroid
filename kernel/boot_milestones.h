// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once

#include <atomic>
#include <cstdint>
#include <cstdlib>
#include <ctime>
#include <string_view>

#include "log.h"

namespace idroid::milestones {

inline bool g_enabled = false;

inline void init_from_env() noexcept {
  const char* v = std::getenv("IDROID_BOOT_MILESTONES");
  g_enabled = v && v[0] == '1' && v[1] == '\0';
}

inline uint64_t monotonic_ns() noexcept {
  struct timespec ts{};
  clock_gettime(CLOCK_MONOTONIC, &ts);
  return static_cast<uint64_t>(ts.tv_sec) * 1000000000ull + static_cast<uint64_t>(ts.tv_nsec);
}

inline void emit(const char* name) noexcept {
  if (!__builtin_expect(g_enabled, 0)) return;
  logf("%s ns=%llu", name, static_cast<unsigned long long>(monotonic_ns()));
}

inline void emit_once(const char* name, std::atomic<bool>& sent) noexcept {
  if (!__builtin_expect(g_enabled, 0)) return;
  if (!sent.exchange(true, std::memory_order_relaxed)) {
    logf("%s ns=%llu", name, static_cast<unsigned long long>(monotonic_ns()));
  }
}

inline void on_exec(std::string_view resolved, int pid) noexcept {
  if (!__builtin_expect(g_enabled, 0)) return;
  if (pid == 1 && resolved.ends_with("/launchd")) {
    emit("exec_launchd");
  } else if (resolved.ends_with("/fsck") || resolved.ends_with("/fsck_apfs")) {
    emit("fsck_start");
  } else if (resolved.ends_with("/backboardd")) {
    emit("spawn_backboardd");
  } else if (resolved.ends_with("/SpringBoard")) {
    emit("spawn_SpringBoard");
  }
}

inline void on_exit(std::string_view path) noexcept {
  if (!__builtin_expect(g_enabled, 0)) return;
  if (path.ends_with("/fsck") || path.ends_with("/fsck_apfs")) {
    emit("fsck_end");
  }
}

}  // namespace idroid::milestones
