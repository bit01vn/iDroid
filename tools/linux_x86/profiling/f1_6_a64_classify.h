// SPDX-License-Identifier: GPL-3.0-or-later
#ifndef IDROID_F1_6_A64_CLASSIFY_H
#define IDROID_F1_6_A64_CLASSIFY_H
#include <stdbool.h>
#include <stdint.h>

enum BranchKind {
    BR_NONE = -1,
    BR_DIRECT,
    BR_DIRECT_CALL,
    BR_CONDITIONAL,
    BR_INDIRECT,
    BR_INDIRECT_CALL,
    BR_RETURN,
    BR_KIND_COUNT
};

enum StaticKind {
    ST_SCALAR,
    ST_SIMD,
    ST_MEMORY,
    ST_COUNT
};

static inline enum BranchKind classify_branch(uint32_t word, int *reg_out)
{
    uint32_t masked = word & 0xfffffc1fU;
    *reg_out = -1;
    if ((word & 0x7c000000U) == 0x14000000U) {
        return (word & 0x80000000U) ? BR_DIRECT_CALL : BR_DIRECT;
    }
    if ((word & 0xff000010U) == 0x54000000U ||
        (word & 0x7e000000U) == 0x34000000U ||
        (word & 0x7e000000U) == 0x36000000U) {
        return BR_CONDITIONAL;
    }
    if (masked == 0xd61f0000U) {
        *reg_out = (int)((word >> 5) & 31U);
        return BR_INDIRECT;
    }
    if (masked == 0xd63f0000U) {
        *reg_out = (int)((word >> 5) & 31U);
        return BR_INDIRECT_CALL;
    }
    if (masked == 0xd65f0000U) {
        *reg_out = (int)((word >> 5) & 31U);
        return BR_RETURN;
    }
    return BR_NONE;
}

/* Mirrors only the current F1 trace-lifter's supported opcode subset. This is
 * a screening proxy; it does not model all contextual/trace constraints. */
static inline bool tier2_supported(uint32_t w)
{
    int reg;
    enum BranchKind kind = classify_branch(w, &reg);
    if (kind == BR_DIRECT || kind == BR_DIRECT_CALL || kind == BR_INDIRECT ||
        kind == BR_INDIRECT_CALL || kind == BR_RETURN) {
        return kind != BR_RETURN || reg == 30;
    }
    if (kind == BR_CONDITIONAL) {
        return (w >> 24) == 0xb4U || (w & 0xff00001fU) == 0x54000001U;
    }
    if (w == 0xd503201fU) {
        return true;
    }
    if ((w & 0xff200000U) == 0x8b000000U ||
        (w & 0xff200000U) == 0xcb000000U ||
        (w & 0xff200000U) == 0xca000000U) {
        return ((w >> 22) & 3U) != 3U; /* ROR is rejected by the lifter. */
    }
    if ((w & 0xffc00000U) == 0xa9800000U) {
        uint32_t rn = (w >> 5) & 31U;
        uint32_t rt1 = w & 31U;
        uint32_t rt2 = (w >> 10) & 31U;
        return rn == 31U || (rn != rt1 && rn != rt2);
    }
    if ((w & 0xffc00000U) == 0xa8c00000U) {
        uint32_t rn = (w >> 5) & 31U;
        uint32_t rt1 = w & 31U;
        uint32_t rt2 = (w >> 10) & 31U;
        return rt1 != rt2 && (rn == 31U || (rn != rt1 && rn != rt2));
    }
    if ((w & 0xff800000U) == 0xd2800000U ||
        (w & 0xff800000U) == 0xf2800000U ||
        (w & 0xff800000U) == 0x91000000U ||
        (w & 0xff800000U) == 0xd1000000U ||
        (w & 0xffe0ffe0U) == 0xaa0003e0U ||
        (w & 0xff200000U) == 0x8b000000U ||
        (w & 0xff200000U) == 0xcb000000U ||
        (w & 0xff200000U) == 0xca000000U ||
        (w & 0xffe08000U) == 0x9b000000U ||
        (w & 0xffe0fc1fU) == 0xeb00001fU ||
        (w & 0xffc00000U) == 0xa9800000U ||
        (w & 0xffc00000U) == 0xa8c00000U ||
        (w & 0xffc00000U) == 0xf9000000U ||
        (w & 0xffc00000U) == 0xf9400000U) {
        return true;
    }
    return false;
}

static inline bool looks_simd(uint32_t w)
{
    /* Broad A64 Advanced SIMD/FP major-space screen, not a decoder. */
    return (w & 0x0e000000U) == 0x0e000000U ||
           (w & 0x1e000000U) == 0x1e000000U;
}

static inline bool looks_memory(uint32_t w)
{
    return (w & 0x0a000000U) == 0x08000000U ||
           (w & 0x3b000000U) == 0x39000000U;
}

#endif
