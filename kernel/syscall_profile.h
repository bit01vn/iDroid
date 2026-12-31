// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once

#include <atomic>
#include <cerrno>
#include <cstdint>
#include <cstring>
#include <ctime>
#include <unistd.h>

#include "log.h"
#include "trap.h"

namespace idroid::profile {

inline bool g_syscall_profile = false;

constexpr size_t kMaxBsd = 600;
constexpr size_t kMaxMach = 128;
constexpr size_t kMigBuckets = 256;

struct Sample {
  uint64_t wall_ns{0};
  uint64_t cpu_ns{0};
};

struct MigBucket {
  std::atomic<uint32_t> id{0};
  std::atomic<uint64_t> count{0};
  std::atomic<uint64_t> wall_ns{0};
  std::atomic<uint64_t> cpu_ns{0};
};

struct SyscallProfile {
  std::atomic<uint64_t> bsd_count[kMaxBsd]{};
  std::atomic<uint64_t> bsd_wall_ns[kMaxBsd]{};
  std::atomic<uint64_t> bsd_cpu_ns[kMaxBsd]{};
  std::atomic<uint64_t> mach_count[kMaxMach]{};
  std::atomic<uint64_t> mach_wall_ns[kMaxMach]{};
  std::atomic<uint64_t> mach_cpu_ns[kMaxMach]{};
  MigBucket mig[kMigBuckets]{};
  std::atomic<uint64_t> mig_overflow_count{0};
  std::atomic<uint64_t> mig_overflow_wall_ns{0};
  std::atomic<uint64_t> mig_overflow_cpu_ns{0};
  std::atomic<uint64_t> total_calls{0};
  std::atomic<uint64_t> total_wall_ns{0};
  std::atomic<uint64_t> total_cpu_ns{0};
};

inline SyscallProfile g_prof{};

inline Sample sample_now() noexcept {
  struct timespec wall_ts{};
  struct timespec cpu_ts{};
  clock_gettime(CLOCK_MONOTONIC, &wall_ts);
  clock_gettime(CLOCK_THREAD_CPUTIME_ID, &cpu_ts);
  return {
      static_cast<uint64_t>(wall_ts.tv_sec) * 1000000000ull + static_cast<uint64_t>(wall_ts.tv_nsec),
      static_cast<uint64_t>(cpu_ts.tv_sec) * 1000000000ull + static_cast<uint64_t>(cpu_ts.tv_nsec),
  };
}

inline void reset_after_fork() noexcept {
  if (!g_syscall_profile) return;
  for (size_t i = 0; i < kMaxBsd; ++i) {
    g_prof.bsd_count[i].store(0, std::memory_order_relaxed);
    g_prof.bsd_wall_ns[i].store(0, std::memory_order_relaxed);
    g_prof.bsd_cpu_ns[i].store(0, std::memory_order_relaxed);
  }
  for (size_t i = 0; i < kMaxMach; ++i) {
    g_prof.mach_count[i].store(0, std::memory_order_relaxed);
    g_prof.mach_wall_ns[i].store(0, std::memory_order_relaxed);
    g_prof.mach_cpu_ns[i].store(0, std::memory_order_relaxed);
  }
  for (size_t i = 0; i < kMigBuckets; ++i) {
    g_prof.mig[i].id.store(0, std::memory_order_relaxed);
    g_prof.mig[i].count.store(0, std::memory_order_relaxed);
    g_prof.mig[i].wall_ns.store(0, std::memory_order_relaxed);
    g_prof.mig[i].cpu_ns.store(0, std::memory_order_relaxed);
  }
  g_prof.mig_overflow_count.store(0, std::memory_order_relaxed);
  g_prof.mig_overflow_wall_ns.store(0, std::memory_order_relaxed);
  g_prof.mig_overflow_cpu_ns.store(0, std::memory_order_relaxed);
  g_prof.total_calls.store(0, std::memory_order_relaxed);
  g_prof.total_wall_ns.store(0, std::memory_order_relaxed);
  g_prof.total_cpu_ns.store(0, std::memory_order_relaxed);
}

inline bool record_bsd(int n, const Sample& start, const Sample& end) noexcept {
  const uint64_t wall_dt = end.wall_ns >= start.wall_ns ? end.wall_ns - start.wall_ns : 0;
  const uint64_t cpu_dt = end.cpu_ns >= start.cpu_ns ? end.cpu_ns - start.cpu_ns : 0;
  if (static_cast<unsigned>(n) < kMaxBsd) {
    g_prof.bsd_count[n].fetch_add(1, std::memory_order_relaxed);
    g_prof.bsd_wall_ns[n].fetch_add(wall_dt, std::memory_order_relaxed);
    g_prof.bsd_cpu_ns[n].fetch_add(cpu_dt, std::memory_order_relaxed);
  }
  uint64_t tc = g_prof.total_calls.fetch_add(1, std::memory_order_relaxed) + 1;
  g_prof.total_wall_ns.fetch_add(wall_dt, std::memory_order_relaxed);
  g_prof.total_cpu_ns.fetch_add(cpu_dt, std::memory_order_relaxed);
  return tc == 50000 || tc == 150000 || tc == 300000;
}

inline bool record_mach(int n, const Sample& start, const Sample& end) noexcept {
  const uint64_t wall_dt = end.wall_ns >= start.wall_ns ? end.wall_ns - start.wall_ns : 0;
  const uint64_t cpu_dt = end.cpu_ns >= start.cpu_ns ? end.cpu_ns - start.cpu_ns : 0;
  if (static_cast<unsigned>(n) < kMaxMach) {
    g_prof.mach_count[n].fetch_add(1, std::memory_order_relaxed);
    g_prof.mach_wall_ns[n].fetch_add(wall_dt, std::memory_order_relaxed);
    g_prof.mach_cpu_ns[n].fetch_add(cpu_dt, std::memory_order_relaxed);
  }
  uint64_t tc = g_prof.total_calls.fetch_add(1, std::memory_order_relaxed) + 1;
  g_prof.total_wall_ns.fetch_add(wall_dt, std::memory_order_relaxed);
  g_prof.total_cpu_ns.fetch_add(cpu_dt, std::memory_order_relaxed);
  return tc == 50000 || tc == 150000 || tc == 300000;
}

inline void record_mig(uint32_t msgh_id, const Sample& start, const Sample& end) noexcept {
  const uint64_t wall_dt = end.wall_ns >= start.wall_ns ? end.wall_ns - start.wall_ns : 0;
  const uint64_t cpu_dt = end.cpu_ns >= start.cpu_ns ? end.cpu_ns - start.cpu_ns : 0;
  if (msgh_id != 0) {
    size_t idx = ((msgh_id * 2654435761u) >> 24) & (kMigBuckets - 1);
    for (size_t probe = 0; probe < 8; ++probe) {
      size_t i = (idx + probe) & (kMigBuckets - 1);
      uint32_t cur = g_prof.mig[i].id.load(std::memory_order_acquire);
      if (cur == msgh_id) {
        g_prof.mig[i].count.fetch_add(1, std::memory_order_relaxed);
        g_prof.mig[i].wall_ns.fetch_add(wall_dt, std::memory_order_relaxed);
        g_prof.mig[i].cpu_ns.fetch_add(cpu_dt, std::memory_order_relaxed);
        return;
      }
      if (cur == 0 &&
          g_prof.mig[i].id.compare_exchange_strong(cur, msgh_id, std::memory_order_acq_rel,
                                                   std::memory_order_acquire)) {
        g_prof.mig[i].count.fetch_add(1, std::memory_order_relaxed);
        g_prof.mig[i].wall_ns.fetch_add(wall_dt, std::memory_order_relaxed);
        g_prof.mig[i].cpu_ns.fetch_add(cpu_dt, std::memory_order_relaxed);
        return;
      }
    }
  }
  g_prof.mig_overflow_count.fetch_add(1, std::memory_order_relaxed);
  g_prof.mig_overflow_wall_ns.fetch_add(wall_dt, std::memory_order_relaxed);
  g_prof.mig_overflow_cpu_ns.fetch_add(cpu_dt, std::memory_order_relaxed);
}

namespace detail {

struct SafeBuf {
  char data[512];
  size_t len{0};

  void push(char ch) noexcept {
    if (len < sizeof(data)) data[len++] = ch;
  }

  void str(const char* s) noexcept {
    if (!s) s = "?";
    while (*s && len < sizeof(data)) data[len++] = *s++;
  }

  void padded_str(const char* s, size_t width) noexcept {
    if (!s) s = "?";
    size_t n = 0;
    while (s[n] && n < width && len < sizeof(data)) {
      data[len++] = s[n++];
    }
    while (n < width && len < sizeof(data)) {
      data[len++] = ' ';
      ++n;
    }
  }

  void u64(uint64_t v) noexcept {
    char tmp[24];
    size_t n = 0;
    do {
      tmp[n++] = static_cast<char>('0' + (v % 10));
      v /= 10;
    } while (v != 0);
    while (n > 0 && len < sizeof(data)) data[len++] = tmp[--n];
  }

  void i64(int64_t v) noexcept {
    if (v < 0) {
      push('-');
      u64(static_cast<uint64_t>(-(v + 1)) + 1);
    } else {
      u64(static_cast<uint64_t>(v));
    }
  }

  void fixed2_from_hundredths(uint64_t hundredths) noexcept {
    u64(hundredths / 100);
    push('.');
    uint64_t frac = hundredths % 100;
    push(static_cast<char>('0' + (frac / 10)));
    push(static_cast<char>('0' + (frac % 10)));
  }

  void flush(int fd) noexcept {
    size_t off = 0;
    while (off < len) {
      ssize_t w = ::write(fd, data + off, len - off);
      if (w > 0) {
        off += static_cast<size_t>(w);
      } else if (w < 0 && errno == EINTR) {
        continue;
      } else {
        break;
      }
    }
    len = 0;
  }
};

struct Entry {
  uint32_t id;
  uint64_t count;
  uint64_t cpu_ns;
  uint64_t wall_ns;
};

template <size_t K>
inline void insert_top(Entry (&top)[K], uint32_t id, uint64_t count, uint64_t cpu_ns,
                       uint64_t wall_ns) noexcept {
  for (size_t k = 0; k < K; ++k) {
    if (cpu_ns > top[k].cpu_ns || (cpu_ns == top[k].cpu_ns && wall_ns > top[k].wall_ns)) {
      for (size_t j = K - 1; j > k; --j) top[j] = top[j - 1];
      top[k] = {id, count, cpu_ns, wall_ns};
      break;
    }
  }
}

inline void emit_entry(SafeBuf& b, int out_fd, const char* kind, const char* name, uint32_t id,
                       bool show_name, const Entry& e) noexcept {
  b.str("  ");
  b.str(kind);
  b.push(' ');
  if (show_name) {
    b.padded_str(name, 24);
    b.str(" (");
    b.u64(id);
    b.str(")");
  } else {
    b.str("id=");
    b.u64(id);
  }
  b.str(" n=");
  b.u64(e.count);
  b.str(" cpu_ms=");
  b.fixed2_from_hundredths(e.cpu_ns / 10000ull);
  b.str(" wall_ms=");
  b.fixed2_from_hundredths(e.wall_ns / 10000ull);
  b.str(" avg_cpu_us=");
  if (e.count > 0) {
    b.fixed2_from_hundredths(e.cpu_ns / (10ull * e.count));
  } else {
    b.str("0.00");
  }
  b.push('\n');
  b.flush(out_fd);
}

}  // namespace detail

inline void dump_syscall_profile(int pid, const char* comm) noexcept {
  if (!g_syscall_profile) return;
  const uint64_t total_calls = g_prof.total_calls.load(std::memory_order_relaxed);
  if (total_calls < 500) return;
  const uint64_t total_cpu_ns = g_prof.total_cpu_ns.load(std::memory_order_relaxed);
  const uint64_t total_wall_ns = g_prof.total_wall_ns.load(std::memory_order_relaxed);

  const int out_fd = kLogFd;
  detail::SafeBuf b;
  b.str("ikernel[prof]: pid=");
  b.i64(pid);
  b.str(" comm=");
  b.str(comm ? comm : "?");
  b.str(" total_calls=");
  b.u64(total_calls);
  b.str(" cpu_ms=");
  b.fixed2_from_hundredths(total_cpu_ns / 10000ull);
  b.str(" wall_ms=");
  b.fixed2_from_hundredths(total_wall_ns / 10000ull);
  b.push('\n');
  b.flush(out_fd);

  // Top 12 BSD by thread CPU ns
  detail::Entry bsd_top[12]{};
  for (size_t i = 0; i < kMaxBsd; ++i) {
    uint64_t cpu_ns = g_prof.bsd_cpu_ns[i].load(std::memory_order_relaxed);
    uint64_t wall_ns = g_prof.bsd_wall_ns[i].load(std::memory_order_relaxed);
    if (!cpu_ns && !wall_ns) continue;
    uint64_t cnt = g_prof.bsd_count[i].load(std::memory_order_relaxed);
    detail::insert_top(bsd_top, static_cast<uint32_t>(i), cnt, cpu_ns, wall_ns);
  }
  for (size_t k = 0; k < 12 && (bsd_top[k].cpu_ns || bsd_top[k].wall_ns); ++k) {
    detail::emit_entry(b, out_fd, "bsd ", trap::bsd_name(static_cast<int>(bsd_top[k].id)),
                       bsd_top[k].id, true, bsd_top[k]);
  }

  // Top 8 Mach by thread CPU ns
  detail::Entry mach_top[8]{};
  for (size_t i = 0; i < kMaxMach; ++i) {
    uint64_t cpu_ns = g_prof.mach_cpu_ns[i].load(std::memory_order_relaxed);
    uint64_t wall_ns = g_prof.mach_wall_ns[i].load(std::memory_order_relaxed);
    if (!cpu_ns && !wall_ns) continue;
    uint64_t cnt = g_prof.mach_count[i].load(std::memory_order_relaxed);
    detail::insert_top(mach_top, static_cast<uint32_t>(i), cnt, cpu_ns, wall_ns);
  }
  for (size_t k = 0; k < 8 && (mach_top[k].cpu_ns || mach_top[k].wall_ns); ++k) {
    detail::emit_entry(b, out_fd, "mach", trap::mach_name(static_cast<int>(mach_top[k].id)),
                       mach_top[k].id, true, mach_top[k]);
  }

  // Top 8 MIG (nested inside mach_msg) by thread CPU ns
  detail::Entry mig_top[8]{};
  for (size_t i = 0; i < kMigBuckets; ++i) {
    uint32_t id = g_prof.mig[i].id.load(std::memory_order_acquire);
    if (!id) continue;
    uint64_t cpu_ns = g_prof.mig[i].cpu_ns.load(std::memory_order_relaxed);
    uint64_t wall_ns = g_prof.mig[i].wall_ns.load(std::memory_order_relaxed);
    if (!cpu_ns && !wall_ns) continue;
    uint64_t cnt = g_prof.mig[i].count.load(std::memory_order_relaxed);
    detail::insert_top(mig_top, id, cnt, cpu_ns, wall_ns);
  }
  for (size_t k = 0; k < 8 && (mig_top[k].cpu_ns || mig_top[k].wall_ns); ++k) {
    detail::emit_entry(b, out_fd, "mig(nested)", nullptr, mig_top[k].id, false, mig_top[k]);
  }
  uint64_t ov_cnt = g_prof.mig_overflow_count.load(std::memory_order_relaxed);
  if (ov_cnt > 0) {
    detail::Entry ov{
        0, ov_cnt, g_prof.mig_overflow_cpu_ns.load(std::memory_order_relaxed),
        g_prof.mig_overflow_wall_ns.load(std::memory_order_relaxed)};
    detail::emit_entry(b, out_fd, "mig(overflow)", nullptr, 0, false, ov);
  }
}

}  // namespace idroid::profile
