// SPDX-License-Identifier: GPL-3.0-or-later

#include <stdint.h>
#include <stdio.h>
#include <string.h>

int main(void) {
  uint64_t dczid = 0;
  __asm__ volatile("mrs %0, dczid_el0" : "=r"(dczid));
  const unsigned int bs = (unsigned int)(dczid & 0xfu);
  const size_t block_bytes = (size_t)4u << bs;
  if (block_bytes != 64u) {
    fprintf(stderr, "translated_dcz_blocksize_test: expected 64-byte DC ZVA, got %zu (dczid=0x%llx)\n",
            block_bytes, (unsigned long long)dczid);
    return 1;
  }

  // Verify dc zva zeroes exactly 64 bytes and preserves adjacent sentinel bytes.
  __attribute__((aligned(512))) uint8_t buf[512];
  memset(buf, 0xA5, sizeof(buf));
  __asm__ volatile("dc zva, %0" :: "r"(buf + 64) : "memory");
  for (size_t i = 0; i < 64; ++i) {
    if (buf[i] != 0xA5) {
      fprintf(stderr, "translated_dcz_blocksize_test: byte %zu before 64B block clobbered\n", i);
      return 1;
    }
  }
  for (size_t i = 64; i < 128; ++i) {
    if (buf[i] != 0x00) {
      fprintf(stderr, "translated_dcz_blocksize_test: byte %zu inside 64B block not zeroed\n", i);
      return 1;
    }
  }
  for (size_t i = 128; i < sizeof(buf); ++i) {
    if (buf[i] != 0xA5) {
      fprintf(stderr, "translated_dcz_blocksize_test: byte %zu after 64B block clobbered (overrun)\n", i);
      return 1;
    }
  }
  printf("TRANSLATED_DCZ_BLOCKSIZE_OK bytes=%zu\n", block_bytes);
  return 0;
}
