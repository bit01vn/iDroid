// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once

#include <atomic>
#include <cstdint>
#include <cstdio>
#include <ctime>
#include <unistd.h>

#include "log.h"
#include "trap.h"

namespace idroid::profile {

inline bool g_syscall_profile = false;

constexpr size_t kMaxBsd = 600;
constexpr size_t kMaxMach = 128;
constexpr size_t kMigBuckets = 256;

struct MigBucket {
  std::atomic<uint32_t> id{0};
  std::atomic<uint64_t> count{0};
  std::atomic<uint64_t> ns{0};
};

struct SyscallProfile {
  std::atomic<uint64_t> bsd_count[kMaxBsd]{};
  std::atomic<uint64_t> bsd_ns[kMaxBsd]{};
  std::atomic<uint64_t> mach_count[kMaxMach]{};
  std::atomic<uint64_t> mach_ns[kMaxMach]{};
  MigBucket mig[kMigBuckets]{};
  std::atomic<uint64_t> total_calls{0};
  std::atomic<uint64_t> total_ns{0};
};

inline SyscallProfile g_prof{};

inline uint64_t now_ns() noexcept {
  struct timespec ts;
  clock_gettime(CLOCK_MONOTONIC, &ts);
  return static_cast<uint64_t>(ts.tv_sec) * 1000000000ull + static_cast<uint64_t>(ts.tv_nsec);
}

inline bool record_bsd(int n, uint64_t dt_ns) noexcept {
  if (static_cast<unsigned>(n) < kMaxBsd) {
    g_prof.bsd_count[n].fetch_add(1, std::memory_order_relaxed);
    g_prof.bsd_ns[n].fetch_add(dt_ns, std::memory_order_relaxed);
  }
  uint64_t tc = g_prof.total_calls.fetch_add(1, std::memory_order_relaxed) + 1;
  g_prof.total_ns.fetch_add(dt_ns, std::memory_order_relaxed);
  return tc == 50000 || tc == 150000 || tc == 300000;
}

inline bool record_mach(int n, uint64_t dt_ns) noexcept {
  if (static_cast<unsigned>(n) < kMaxMach) {
    g_prof.mach_count[n].fetch_add(1, std::memory_order_relaxed);
    g_prof.mach_ns[n].fetch_add(dt_ns, std::memory_order_relaxed);
  }
  uint64_t tc = g_prof.total_calls.fetch_add(1, std::memory_order_relaxed) + 1;
  g_prof.total_ns.fetch_add(dt_ns, std::memory_order_relaxed);
  return tc == 50000 || tc == 150000 || tc == 300000;
}

inline void record_mig(uint32_t msgh_id, uint64_t dt_ns) noexcept {
  size_t idx = ((msgh_id * 2654435761u) >> 24) & (kMigBuckets - 1);
  for (size_t probe = 0; probe < 8; ++probe) {
    size_t i = (idx + probe) & (kMigBuckets - 1);
    uint32_t cur = g_prof.mig[i].id.load(std::memory_order_relaxed);
    if (cur == msgh_id) {
      g_prof.mig[i].count.fetch_add(1, std::memory_order_relaxed);
      g_prof.mig[i].ns.fetch_add(dt_ns, std::memory_order_relaxed);
      return;
    }
    if (cur == 0 && g_prof.mig[i].id.compare_exchange_strong(cur, msgh_id, std::memory_order_relaxed)) {
      g_prof.mig[i].count.fetch_add(1, std::memory_order_relaxed);
      g_prof.mig[i].ns.fetch_add(dt_ns, std::memory_order_relaxed);
      return;
    }
  }
  // Fallback: collide into primary bucket
  g_prof.mig[idx].count.fetch_add(1, std::memory_order_relaxed);
  g_prof.mig[idx].ns.fetch_add(dt_ns, std::memory_order_relaxed);
}

inline void dump_syscall_profile(int pid, const char* comm) noexcept {
  if (!g_syscall_profile) return;
  const uint64_t total_calls = g_prof.total_calls.load(std::memory_order_relaxed);
  if (total_calls < 500) return;
  const uint64_t total_ns = g_prof.total_ns.load(std::memory_order_relaxed);

  const int out_fd = kLogFd;
  dprintf(out_fd, "ikernel[prof]: pid=%d comm=%s total_calls=%llu total_ms=%.2f\n",
          pid, comm ? comm : "?", static_cast<unsigned long long>(total_calls),
          static_cast<double>(total_ns) / 1e6);

  // Top 12 BSD by ns
  struct Entry { uint32_t id; uint64_t count; uint64_t ns; };
  Entry bsd_top[12]{};
  for (size_t i = 0; i < kMaxBsd; ++i) {
    uint64_t ns = g_prof.bsd_ns[i].load(std::memory_order_relaxed);
    if (!ns) continue;
    uint64_t cnt = g_prof.bsd_count[i].load(std::memory_order_relaxed);
    for (int k = 0; k < 12; ++k) {
      if (ns > bsd_top[k].ns) {
        for (int j = 11; j > k; --j) bsd_top[j] = bsd_top[j - 1];
        bsd_top[k] = {static_cast<uint32_t>(i), cnt, ns};
        break;
      }
    }
  }
  for (int k = 0; k < 12 && bsd_top[k].ns; ++k) {
    dprintf(out_fd, "  bsd  %-24s (%3u) n=%-8llu ms=%8.2f avg_us=%7.2f\n",
            trap::bsd_name(static_cast<int>(bsd_top[k].id)), bsd_top[k].id,
            static_cast<unsigned long long>(bsd_top[k].count),
            static_cast<double>(bsd_top[k].ns) / 1e6,
            static_cast<double>(bsd_top[k].ns) / 1e3 / static_cast<double>(bsd_top[k].count));
  }

  // Top 8 Mach by ns
  Entry mach_top[8]{};
  for (size_t i = 0; i < kMaxMach; ++i) {
    uint64_t ns = g_prof.mach_ns[i].load(std::memory_order_relaxed);
    if (!ns) continue;
    uint64_t cnt = g_prof.mach_count[i].load(std::memory_order_relaxed);
    for (int k = 0; k < 8; ++k) {
      if (ns > mach_top[k].ns) {
        for (int j = 7; j > k; --j) mach_top[j] = mach_top[j - 1];
        mach_top[k] = {static_cast<uint32_t>(i), cnt, ns};
        break;
      }
    }
  }
  for (int k = 0; k < 8 && mach_top[k].ns; ++k) {
    dprintf(out_fd, "  mach %-24s (%3u) n=%-8llu ms=%8.2f avg_us=%7.2f\n",
            trap::mach_name(static_cast<int>(mach_top[k].id)), mach_top[k].id,
            static_cast<unsigned long long>(mach_top[k].count),
            static_cast<double>(mach_top[k].ns) / 1e6,
            static_cast<double>(mach_top[k].ns) / 1e3 / static_cast<double>(mach_top[k].count));
  }

  // Top 8 MIG by ns
  Entry mig_top[8]{};
  for (size_t i = 0; i < kMigBuckets; ++i) {
    uint64_t ns = g_prof.mig[i].ns.load(std::memory_order_relaxed);
    if (!ns) continue;
    uint32_t id = g_prof.mig[i].id.load(std::memory_order_relaxed);
    uint64_t cnt = g_prof.mig[i].count.load(std::memory_order_relaxed);
    for (int k = 0; k < 8; ++k) {
      if (ns > mig_top[k].ns) {
        for (int j = 7; j > k; --j) mig_top[j] = mig_top[j - 1];
        mig_top[k] = {id, cnt, ns};
        break;
      }
    }
  }
  for (int k = 0; k < 8 && mig_top[k].ns; ++k) {
    dprintf(out_fd, "  mig  id=%-8u              n=%-8llu ms=%8.2f avg_us=%7.2f\n",
            mig_top[k].id,
            static_cast<unsigned long long>(mig_top[k].count),
            static_cast<double>(mig_top[k].ns) / 1e6,
            static_cast<double>(mig_top[k].ns) / 1e3 / static_cast<double>(mig_top[k].count));
  }
}

}  // namespace idroid::profile
