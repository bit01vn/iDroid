// SPDX-License-Identifier: GPL-3.0-or-later

#include <cstdio>
#include <cstring>

#include "../../kernel/dns_cache.h"

namespace dns_cache = idroid::dns_cache;

static int failures = 0;

static void check(bool ok, const char* msg) {
  if (!ok) {
    fprintf(stderr, "FAIL: %s\n", msg);
    ++failures;
  } else {
    printf("ok %s\n", msg);
  }
}

int main() {
  dns_cache::Cache c;
  const uint32_t addr1 = 0x01020304u;
  const uint32_t addr2 = 0x05060708u;
  uint8_t out[16] = {};
  size_t out_len = 0;

  check(!c.lookup("example.com", 11, 1, 1000, out, sizeof out, &out_len),
        "empty cache misses");

  c.store("Example.COM", 11, 1, 1000, reinterpret_cast<const uint8_t*>(&addr1), sizeof addr1);
  check(c.lookup("example.com", 11, 1, 2000, out, sizeof out, &out_len) &&
            out_len == 4 && memcmp(out, &addr1, 4) == 0,
        "case-insensitive lookup hits within TTL");

  check(!c.lookup("example.com", 11, 2, 2000, out, sizeof out, &out_len),
        "epoch change invalidates cached entry");

  check(!c.lookup("example.com", 11, 1, 1000 + dns_cache::kTtlMs, out, sizeof out, &out_len),
        "expired entry misses");

  c.store("zero.example", 12, 1, 2000, reinterpret_cast<const uint8_t*>(&addr2), 0);
  check(!c.lookup("zero.example", 12, 1, 2000, out, sizeof out, &out_len),
        "empty negative response is not cached");

  printf("dnscachetest: %s\n", failures == 0 ? "PASS" : "FAIL");
  return failures == 0 ? 0 : 1;
}
