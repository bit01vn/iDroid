// SPDX-License-Identifier: GPL-3.0-or-later

// Bounded, handover-safe IPv4 DNS answer cache for resolve4_linux_dns().
// Caches positive A-record results for a short TTL (15 s) keyed by lowercase
// hostname and a network-epoch tag so route/DNS handovers invalidate stale
// entries immediately without touching sockets.
#pragma once

#include <algorithm>
#include <cctype>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <mutex>

namespace idroid::dns_cache {

inline constexpr size_t kCapacity = 64;
inline constexpr size_t kMaxAddrs = 16;
inline constexpr uint64_t kTtlMs = 15000;

struct Entry {
  char host[256]{};
  size_t host_len = 0;
  uint64_t epoch = 0;
  uint64_t expires_ms = 0;
  uint64_t last_used = 0;
  uint32_t addrs[kMaxAddrs]{};
  size_t count = 0;
};

class Cache {
 public:
  // Looks up `host[0..host_len)` for `epoch` at `now_ms`. Copies up to
  // `cap_bytes / 4` addresses into `out` and sets `*out_bytes` on hit.
  bool lookup(const char* host, size_t host_len, uint64_t epoch, uint64_t now_ms,
              uint8_t* out, size_t cap_bytes, size_t* out_bytes) {
    if (!host || host_len == 0 || host_len > 253 || cap_bytes < 4 || !out || !out_bytes)
      return false;
    char norm[256];
    normalize(host, host_len, norm);

    std::lock_guard<std::mutex> hold(lock_);
    for (Entry& e : entries_) {
      if (e.count == 0 || e.epoch != epoch || e.host_len != host_len) continue;
      if (now_ms >= e.expires_ms) {
        e.count = 0;
        continue;
      }
      if (memcmp(e.host, norm, host_len) != 0) continue;
      e.last_used = ++tick_;
      const size_t n = std::min(e.count, cap_bytes / sizeof(uint32_t));
      memcpy(out, e.addrs, n * sizeof(uint32_t));
      *out_bytes = n * sizeof(uint32_t);
      return true;
    }
    return false;
  }

  // Stores positive IPv4 addresses (`in_bytes >= 4`) for `kTtlMs`.
  void store(const char* host, size_t host_len, uint64_t epoch, uint64_t now_ms,
             const uint8_t* in, size_t in_bytes) {
    const size_t count = std::min(in_bytes / sizeof(uint32_t), kMaxAddrs);
    if (!host || host_len == 0 || host_len > 253 || !in || count == 0) return;
    char norm[256];
    normalize(host, host_len, norm);

    std::lock_guard<std::mutex> hold(lock_);
    Entry* slot = nullptr;
    for (Entry& e : entries_) {
      if (e.count > 0 && e.epoch == epoch && e.host_len == host_len &&
          memcmp(e.host, norm, host_len) == 0) {
        slot = &e;
        break;
      }
      if (e.count == 0 || now_ms >= e.expires_ms) {
        e.count = 0;
        if (!slot) slot = &e;
      } else if (!slot || e.last_used < slot->last_used) {
        slot = &e;
      }
    }
    memcpy(slot->host, norm, host_len);
    slot->host[host_len] = 0;
    slot->host_len = host_len;
    slot->epoch = epoch;
    slot->expires_ms = now_ms + kTtlMs;
    slot->last_used = ++tick_;
    slot->count = count;
    memcpy(slot->addrs, in, count * sizeof(uint32_t));
  }

  void clear() {
    std::lock_guard<std::mutex> hold(lock_);
    for (Entry& e : entries_) e.count = 0;
  }

 private:
  static void normalize(const char* src, size_t len, char* dst) {
    for (size_t i = 0; i < len; ++i)
      dst[i] = static_cast<char>(std::tolower(static_cast<unsigned char>(src[i])));
    dst[len] = 0;
  }

  std::mutex lock_;
  Entry entries_[kCapacity]{};
  uint64_t tick_ = 0;
};

inline Cache g_cache;

}  // namespace idroid::dns_cache
