// SPDX-License-Identifier: GPL-3.0-or-later
// Original firmware-free translated TBL/TBX throughput benchmark.
#include <arm_neon.h>
#include <stdint.h>
#include <stdio.h>
#include <time.h>
#include <inttypes.h>
static uint8x16_t lookup_many(uint8x16x4_t tables, uint8x16_t indices,
                             uint8x16_t previous, unsigned count, unsigned extend) {
  uint8x16x2_t pair = {{tables.val[0], tables.val[1]}};
  uint8x16x3_t triple = {{tables.val[0], tables.val[1], tables.val[2]}};
  switch (count) {
    case 2: return extend ? vqtbx2q_u8(previous, pair, indices) : vqtbl2q_u8(pair, indices);
    case 3: return extend ? vqtbx3q_u8(previous, triple, indices) : vqtbl3q_u8(triple, indices);
    default: return extend ? vqtbx4q_u8(previous, tables, indices) : vqtbl4q_u8(tables, indices);
  }
}

// The dependent previous vector prevents invariant lookup hoisting. Ten million
// operations amortize cold translation and clock noise; timings are not CI assertions.
__attribute__((noinline)) static uint64_t run(unsigned count, unsigned extend) {
  uint8_t bytes[64];
  for (unsigned i = 0; i < 64; ++i) bytes[i] = i * 37 + 11;
  uint8x16x4_t tables = vld1q_u8_x4(bytes);
  uint8x16_t index = vld1q_u8(bytes), previous = vdupq_n_u8(171);
  uint32x4_t checksum = vdupq_n_u32(0);
  for (unsigned i = 0; i < 10000000; ++i) {
    index = vaddq_u8(index, vdupq_n_u8(1));
    uint8x16_t result = count == 1
        ? (extend ? vqtbx1q_u8(previous, tables.val[0], index)
                  : vqtbl1q_u8(tables.val[0], index))
        : lookup_many(tables, index, previous, count, extend);
    checksum = vaddq_u32(checksum, vreinterpretq_u32_u8(result));
    previous = veorq_u8(result, index);
  }
  uint32_t words[4];
  vst1q_u32(words, checksum);
  return (uint64_t)words[0] + words[1] + words[2] + words[3];
}

int main(void) {
  for (unsigned count = 1; count <= 4; ++count) {
    for (unsigned extend = 0; extend <= 1; ++extend) {
      struct timespec start, end;
      if (clock_gettime(CLOCK_MONOTONIC, &start) != 0) return 1;
      uint64_t sum = run(count, extend);
      if (clock_gettime(CLOCK_MONOTONIC, &end) != 0) return 1;
      double ms = (end.tv_sec - start.tv_sec) * 1000. + (end.tv_nsec - start.tv_nsec) / 1e6;
      printf("{\"tables\":%u,\"tbx\":%u,\"ms\":%.3f,\"checksum\":%" PRIu64 "}\n",
             count, extend, ms, sum);
    }
  }
  return 0;
}
