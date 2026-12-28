// SPDX-License-Identifier: GPL-3.0-or-later
// Original synthetic AdvSIMD TBL/TBX checks, no firmware input.
#include <arm_neon.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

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

static uint8x8_t lookup_many_short(uint8x16x4_t tables, uint8x8_t indices,
                                 uint8x8_t previous, unsigned count, unsigned extend) {
  uint8x16x2_t pair = {{tables.val[0], tables.val[1]}};
  uint8x16x3_t triple = {{tables.val[0], tables.val[1], tables.val[2]}};
  switch (count) {
    case 2: return extend ? vqtbx2_u8(previous, pair, indices) : vqtbl2_u8(pair, indices);
    case 3: return extend ? vqtbx3_u8(previous, triple, indices) : vqtbl3_u8(triple, indices);
    default: return extend ? vqtbx4_u8(previous, tables, indices) : vqtbl4_u8(tables, indices);
  }
}

// All table inputs are loaded before an overlapping destination is written.
// Table register lists cross V31 -> V0; destinations cover first/last table
// and index aliasing. D forms must clear bytes 8..15 even for TBX.
#define CHECK_WRAPPING(operation, registers, destination, prior, width, extend) \
  do { \
    __asm__ volatile("ldr q31, [%1]\nldr q0, [%1, #16]\n" \
                     "ldr q1, [%1, #32]\nldr q2, [%1, #48]\nldr q4, [%2]\n" \
                     operation " " "v" #destination "." #width "b, " registers ", v4." #width "b\n" \
                     "str q" #destination ", [%0]" \
                     : : "r"(actual), "r"(table), "r"(indices) \
                     : "v31", "v0", "v1", "v2", "v4", "memory"); \
    for (unsigned i = 0; i < 16; ++i) { \
      uint8_t expected = i >= width ? 0 : indices[i] < count * 16 ? table[indices[i]] \
                                      : extend ? (prior)[i] : 0; \
      if (actual[i] != expected) return 12; \
    } \
  } while (0)

static int check_many(void) {
  uint8_t table[64], indices[16], previous[16], actual[16];
  for (unsigned i = 0; i < 64; ++i) table[i] = i * 37 + 11;
  for (unsigned i = 0; i < 16; ++i) previous[i] = i * 17 + 3;
  uint8x16x4_t tables = vld1q_u8_x4(table);
  for (unsigned count = 2; count <= 4; ++count) {
    for (unsigned base = 0; base < 256; ++base) {
      for (unsigned i = 0; i < 16; ++i) indices[i] = base + i * 31;
      for (unsigned extend = 0; extend < 2; ++extend) {
        vst1q_u8(actual, lookup_many(tables, vld1q_u8(indices), vld1q_u8(previous), count, extend));
        for (unsigned i = 0; i < 16; ++i) {
          uint8_t expected = indices[i] < count * 16 ? table[indices[i]]
                                                    : extend ? previous[i] : 0;
          if (actual[i] != expected) return 10;
        }
        vst1_u8(actual, lookup_many_short(tables, vld1_u8(indices), vld1_u8(previous), count, extend));
        for (unsigned i = 0; i < 8; ++i) {
          uint8_t expected = indices[i] < count * 16 ? table[indices[i]]
                                                    : extend ? previous[i] : 0;
          if (actual[i] != expected) return 11;
        }
      }
      if (count == 2) {
        CHECK_WRAPPING("tbl", "{v31.16b, v0.16b}", 31, table, 8, 0);
        CHECK_WRAPPING("tbl", "{v31.16b, v0.16b}", 31, table, 16, 0);
        CHECK_WRAPPING("tbl", "{v31.16b, v0.16b}", 0, table + 16, 8, 0);
        CHECK_WRAPPING("tbl", "{v31.16b, v0.16b}", 0, table + 16, 16, 0);
        CHECK_WRAPPING("tbl", "{v31.16b, v0.16b}", 4, indices, 8, 0);
        CHECK_WRAPPING("tbl", "{v31.16b, v0.16b}", 4, indices, 16, 0);
        CHECK_WRAPPING("tbx", "{v31.16b, v0.16b}", 31, table, 8, 1);
        CHECK_WRAPPING("tbx", "{v31.16b, v0.16b}", 31, table, 16, 1);
        CHECK_WRAPPING("tbx", "{v31.16b, v0.16b}", 0, table + 16, 8, 1);
        CHECK_WRAPPING("tbx", "{v31.16b, v0.16b}", 0, table + 16, 16, 1);
        CHECK_WRAPPING("tbx", "{v31.16b, v0.16b}", 4, indices, 8, 1);
        CHECK_WRAPPING("tbx", "{v31.16b, v0.16b}", 4, indices, 16, 1);
      }
      if (count == 3) {
        CHECK_WRAPPING("tbl", "{v31.16b, v0.16b, v1.16b}", 31, table, 8, 0);
        CHECK_WRAPPING("tbl", "{v31.16b, v0.16b, v1.16b}", 31, table, 16, 0);
        CHECK_WRAPPING("tbl", "{v31.16b, v0.16b, v1.16b}", 1, table + 32, 8, 0);
        CHECK_WRAPPING("tbl", "{v31.16b, v0.16b, v1.16b}", 1, table + 32, 16, 0);
        CHECK_WRAPPING("tbl", "{v31.16b, v0.16b, v1.16b}", 4, indices, 8, 0);
        CHECK_WRAPPING("tbl", "{v31.16b, v0.16b, v1.16b}", 4, indices, 16, 0);
        CHECK_WRAPPING("tbx", "{v31.16b, v0.16b, v1.16b}", 31, table, 8, 1);
        CHECK_WRAPPING("tbx", "{v31.16b, v0.16b, v1.16b}", 31, table, 16, 1);
        CHECK_WRAPPING("tbx", "{v31.16b, v0.16b, v1.16b}", 1, table + 32, 8, 1);
        CHECK_WRAPPING("tbx", "{v31.16b, v0.16b, v1.16b}", 1, table + 32, 16, 1);
        CHECK_WRAPPING("tbx", "{v31.16b, v0.16b, v1.16b}", 4, indices, 8, 1);
        CHECK_WRAPPING("tbx", "{v31.16b, v0.16b, v1.16b}", 4, indices, 16, 1);
      }
      if (count == 4) {
        CHECK_WRAPPING("tbl", "{v31.16b, v0.16b, v1.16b, v2.16b}", 31, table, 8, 0);
        CHECK_WRAPPING("tbl", "{v31.16b, v0.16b, v1.16b, v2.16b}", 31, table, 16, 0);
        CHECK_WRAPPING("tbl", "{v31.16b, v0.16b, v1.16b, v2.16b}", 2, table + 48, 8, 0);
        CHECK_WRAPPING("tbl", "{v31.16b, v0.16b, v1.16b, v2.16b}", 2, table + 48, 16, 0);
        CHECK_WRAPPING("tbl", "{v31.16b, v0.16b, v1.16b, v2.16b}", 4, indices, 8, 0);
        CHECK_WRAPPING("tbl", "{v31.16b, v0.16b, v1.16b, v2.16b}", 4, indices, 16, 0);
        CHECK_WRAPPING("tbx", "{v31.16b, v0.16b, v1.16b, v2.16b}", 31, table, 8, 1);
        CHECK_WRAPPING("tbx", "{v31.16b, v0.16b, v1.16b, v2.16b}", 31, table, 16, 1);
        CHECK_WRAPPING("tbx", "{v31.16b, v0.16b, v1.16b, v2.16b}", 2, table + 48, 8, 1);
        CHECK_WRAPPING("tbx", "{v31.16b, v0.16b, v1.16b, v2.16b}", 2, table + 48, 16, 1);
        CHECK_WRAPPING("tbx", "{v31.16b, v0.16b, v1.16b, v2.16b}", 4, indices, 8, 1);
        CHECK_WRAPPING("tbx", "{v31.16b, v0.16b, v1.16b, v2.16b}", 4, indices, 16, 1);
      }
    }
  }
  return 0;
}

#undef CHECK_WRAPPING

int main(void) {
  uint8_t table[16], indices[16], original[16], actual[16];
  for (unsigned i = 0; i < 16; ++i) {
    table[i] = i * 13 + 3;
    original[i] = i + 128;
  }
  for (unsigned base = 0; base < 256; ++base) {
    for (unsigned i = 0; i < 16; ++i) indices[i] = base + i * 31;
    uint8x16_t t = vld1q_u8(table), index = vld1q_u8(indices);
    for (unsigned extend = 0; extend < 2; ++extend) {
      uint8x16_t result = extend ? vqtbx1q_u8(vld1q_u8(original), t, index)
                                : vqtbl1q_u8(t, index);
      vst1q_u8(actual, result);
      for (unsigned i = 0; i < 16; ++i) {
        uint8_t expected = indices[i] < 16 ? table[indices[i]]
                                         : extend ? original[i] : 0;
        if (actual[i] != expected) return 1;
      }
      uint8x8_t short_result = extend
          ? vqtbx1_u8(vld1_u8(original), t, vld1_u8(indices))
          : vqtbl1_u8(t, vld1_u8(indices));
      vst1_u8(actual, short_result);
      for (unsigned i = 0; i < 8; ++i) {
        uint8_t expected = indices[i] < 16 ? table[indices[i]]
                                         : extend ? original[i] : 0;
        if (actual[i] != expected) return 2;
      }
    }
    uint8x16x2_t pair = {{t, vmvnq_u8(t)}};
    vst1q_u8(actual, vqtbl2q_u8(pair, index));
    for (unsigned i = 0; i < 16; ++i) {
      uint8_t expected = indices[i] < 16 ? table[indices[i]]
          : indices[i] < 32 ? (uint8_t)~table[indices[i] - 16] : 0;
      if (actual[i] != expected) return 5;
    }
    // The 64-bit form must clear the upper half of the destination register.
    __asm__ volatile("ldr q0, [%1]\nldr q1, [%2]\n"
                     "tbl v0.8b, {v0.16b}, v1.8b\nstr q0, [%0]"
                     : : "r"(actual), "r"(table), "r"(indices)
                     : "v0", "v1", "memory");
    for (unsigned i = 8; i < 16; ++i) if (actual[i]) return 6;
    // Explicit destination/table alias.
    __asm__ volatile("ldr q0, [%1]\nldr q1, [%2]\n"
                     "tbl v0.16b, {v0.16b}, v1.16b\nstr q0, [%0]"
                     : : "r"(actual), "r"(table), "r"(indices)
                     : "v0", "v1", "memory");
    for (unsigned i = 0; i < 16; ++i)
      if (actual[i] != (indices[i] < 16 ? table[indices[i]] : 0)) return 3;
    // Explicit destination/index alias, with TBX preservation.
    __asm__ volatile("ldr q0, [%1]\nldr q1, [%2]\n"
                     "tbx v1.16b, {v0.16b}, v1.16b\nstr q1, [%0]"
                     : : "r"(actual), "r"(table), "r"(indices)
                     : "v0", "v1", "memory");
    for (unsigned i = 0; i < 16; ++i)
      if (actual[i] != (indices[i] < 16 ? table[indices[i]] : indices[i])) return 4;
  }
  int status = check_many();
  if (status) return status;
  puts("TRANSLATED_TABLE_LOOKUP_OK");
  return 0;
}
