/* SPDX-License-Identifier: GPL-3.0-or-later */
/*
 * AArch64 -> x86_64 Cross-Block Trace Lifter implementation.
 * Decodes raw AArch64 32-bit machine instructions, inlines across BL/RET
 * boundaries, lifts complete cold exit blocks, and emits x86_64 machine code
 * operating on GuestState* (rdi).
 */
#include "a64_trace_lifter.h"

#include <string.h>

enum {
    MAX_LABELS = 512,
    MAX_FIXUPS = 256,
    MAX_CALL_DEPTH = 16,
    MAX_COLD_STEPS = 64,
};

typedef struct {
    uint8_t *buf;
    size_t len;
    size_t cap;
    int overflow;
} X64Buf;

typedef struct {
    uint64_t guest_pc;
    size_t x64_off;
} LabelMap;

typedef struct {
    size_t patch_off;
    uint64_t target_pc;
} BranchFixup;

/* ---- x86_64 Emitter ---- */

static void emit_u8(X64Buf *e, uint8_t b) {
    if (e->len < e->cap) {
        e->buf[e->len++] = b;
    } else {
        e->overflow = 1;
    }
}

static void emit_u32(X64Buf *e, uint32_t v) {
    for (int i = 0; i < 4; ++i) {
        emit_u8(e, (uint8_t)(v >> (i * 8)));
    }
}

static void emit_u64(X64Buf *e, uint64_t v) {
    for (int i = 0; i < 8; ++i) {
        emit_u8(e, (uint8_t)(v >> (i * 8)));
    }
}

static void emit_rex(X64Buf *e, int w, int r, int x, int b) {
    uint8_t v = (uint8_t)(0x40 | (w ? 8 : 0) | ((r >> 3) ? 4 : 0) |
                          ((x >> 3) ? 2 : 0) | ((b >> 3) ? 1 : 0));
    if (v != 0x40 || w) {
        emit_u8(e, v);
    }
}

static void load_guest_field(X64Buf *e, int xreg, uint32_t offset) {
    emit_rex(e, 1, xreg, 0, 7);
    emit_u8(e, 0x8b);
    emit_u8(e, (uint8_t)(0x87 | ((xreg & 7) << 3)));
    emit_u32(e, offset);
}

static void store_guest_field(X64Buf *e, uint32_t offset, int xreg) {
    emit_rex(e, 1, xreg, 0, 7);
    emit_u8(e, 0x89);
    emit_u8(e, (uint8_t)(0x87 | ((xreg & 7) << 3)));
    emit_u32(e, offset);
}

static void load_guest_x(X64Buf *e, int xreg, int gidx) {
    load_guest_field(e, xreg, (uint32_t)(gidx * 8));
}

static void store_guest_x(X64Buf *e, int gidx, int xreg) {
    store_guest_field(e, (uint32_t)(gidx * 8), xreg);
}

enum { REG31_ZR, REG31_SP };

static void mov_r64_imm64(X64Buf *e, int r, uint64_t imm);

static void load_a64_reg(X64Buf *e, int host, int guest, int role31) {
    if (guest == 31 && role31 == REG31_ZR) mov_r64_imm64(e, host, 0);
    else load_guest_x(e, host, guest);
}

static void store_a64_reg(X64Buf *e, int guest, int host, int role31) {
    if (guest != 31 || role31 == REG31_SP) store_guest_x(e, guest, host);
}

static void cmp_r64_r64(X64Buf *e, int a, int b);
static void store_guest_pc(X64Buf *e, int xreg);
static void store_guest_field(X64Buf *e, uint32_t offset, int xreg);

static void store_guest_pc(X64Buf *e, int xreg) {
    store_guest_field(e, (uint32_t)offsetof(GuestState, pc), xreg);
}

static void emit_trace_exit(X64Buf *e, TraceExitReason reason) {
    mov_r64_imm64(e, 1, (uint64_t)reason);
    store_guest_field(e, (uint32_t)offsetof(GuestState, trace_exit), 1);
}

static void emit_return_exit(X64Buf *e) {
    load_guest_x(e, 0, 30);
    store_guest_pc(e, 0);
    emit_trace_exit(e, TRACE_EXIT_RETURN);
    emit_u8(e, 0xc3);
}

static void load_zf(X64Buf *e, int xreg) {
    load_guest_field(e, xreg, (uint32_t)offsetof(GuestState, zf));
}

static void store_zf(X64Buf *e, int xreg) {
    store_guest_field(e, (uint32_t)offsetof(GuestState, zf), xreg);
}

static void mov_r64_imm64(X64Buf *e, int r, uint64_t imm) {
    emit_rex(e, 1, 0, 0, r);
    emit_u8(e, (uint8_t)(0xb8 + (r & 7)));
    emit_u64(e, imm);
}

static void add_r64_r64(X64Buf *e, int d, int s) {
    emit_rex(e, 1, s, 0, d);
    emit_u8(e, 0x01);
    emit_u8(e, (uint8_t)(0xc0 | ((s & 7) << 3) | (d & 7)));
}

static void sub_r64_r64(X64Buf *e, int d, int s) {
    emit_rex(e, 1, s, 0, d);
    emit_u8(e, 0x29);
    emit_u8(e, (uint8_t)(0xc0 | ((s & 7) << 3) | (d & 7)));
}

static void add_r64_imm32(X64Buf *e, int d, int32_t imm) {
    emit_rex(e, 1, 0, 0, d);
    emit_u8(e, 0x81);
    emit_u8(e, (uint8_t)(0xc0 | (d & 7)));
    emit_u32(e, (uint32_t)imm);
}

static void sub_r64_imm32(X64Buf *e, int d, int32_t imm) {
    emit_rex(e, 1, 0, 0, d);
    emit_u8(e, 0x81);
    emit_u8(e, (uint8_t)(0xe8 | (d & 7)));
    emit_u32(e, (uint32_t)imm);
}

static void xor_r64_r64(X64Buf *e, int d, int s) {
    emit_rex(e, 1, s, 0, d);
    emit_u8(e, 0x31);
    emit_u8(e, (uint8_t)(0xc0 | ((s & 7) << 3) | (d & 7)));
}

static void imul_r64_r64(X64Buf *e, int d, int s) {
    emit_rex(e, 1, d, 0, s);
    emit_u8(e, 0x0f);
    emit_u8(e, 0xaf);
    emit_u8(e, (uint8_t)(0xc0 | ((d & 7) << 3) | (s & 7)));
}

static void shl_r64_imm8(X64Buf *e, int d, uint8_t cnt) {
    if (!cnt) return;
    emit_rex(e, 1, 0, 0, d);
    emit_u8(e, 0xc1);
    emit_u8(e, (uint8_t)(0xe0 | (d & 7)));
    emit_u8(e, cnt);
}

static void shr_r64_imm8(X64Buf *e, int d, uint8_t cnt) {
    if (!cnt) return;
    emit_rex(e, 1, 0, 0, d);
    emit_u8(e, 0xc1);
    emit_u8(e, (uint8_t)(0xe8 | (d & 7)));
    emit_u8(e, cnt);
}

static void sar_r64_imm8(X64Buf *e, int d, uint8_t cnt) {
    if (!cnt) return;
    emit_rex(e, 1, 0, 0, d);
    emit_u8(e, 0xc1);
    emit_u8(e, (uint8_t)(0xf8 | (d & 7)));
    emit_u8(e, cnt);
}

static void cmp_r64_r64(X64Buf *e, int a, int b) {
    emit_rex(e, 1, b, 0, a);
    emit_u8(e, 0x39);
    emit_u8(e, (uint8_t)(0xc0 | ((b & 7) << 3) | (a & 7)));
}

static void test_r64_r64(X64Buf *e, int a, int b) {
    emit_rex(e, 1, b, 0, a);
    emit_u8(e, 0x85);
    emit_u8(e, (uint8_t)(0xc0 | ((b & 7) << 3) | (a & 7)));
}

static void sete_al(X64Buf *e) {
    emit_u8(e, 0x0f);
    emit_u8(e, 0x94);
    emit_u8(e, 0xc0);
    emit_u8(e, 0x48);
    emit_u8(e, 0x0f);
    emit_u8(e, 0xb6);
    emit_u8(e, 0xc0);
}

static void store_mem_r64(X64Buf *e, int base, int32_t disp, int val) {
    emit_rex(e, 1, val, 0, base);
    emit_u8(e, 0x89);
    emit_u8(e, (uint8_t)(0x80 | ((val & 7) << 3) | (base & 7)));
    emit_u32(e, (uint32_t)disp);
}

static void load_mem_r64(X64Buf *e, int val, int base, int32_t disp) {
    emit_rex(e, 1, val, 0, base);
    emit_u8(e, 0x8b);
    emit_u8(e, (uint8_t)(0x80 | ((val & 7) << 3) | (base & 7)));
    emit_u32(e, (uint32_t)disp);
}

/* ---- AArch64 Decoder & Architectural Semantics ---- */

static int64_t sign_extend(uint32_t val, int bits) {
    uint32_t sign_bit = 1U << (bits - 1);
    if (val & sign_bit) {
        val |= ~(sign_bit - 1U);
    }
    return (int64_t)(int32_t)val;
}

static uint64_t branch_target(uint64_t pc, uint32_t raw_imm, int bits) {
    int64_t sext = sign_extend(raw_imm, bits);
    return pc + ((uint64_t)sext << 2);
}

static int apply_shift(X64Buf *e, int reg, int shift_type, int imm6) {
    switch (shift_type) {
    case 0: /* LSL */
        shl_r64_imm8(e, reg, (uint8_t)imm6);
        return 1;
    case 1: /* LSR */
        shr_r64_imm8(e, reg, (uint8_t)imm6);
        return 1;
    case 2: /* ASR */
        sar_r64_imm8(e, reg, (uint8_t)imm6);
        return 1;
    default: /* 3 = ROR (unsupported) */
        return 0;
    }
}

/*
 * Lift a single non-branch AArch64 instruction.
 * Returns:
 *   1 if handled,
 *   0 if not a non-branch instruction (or unsupported).
 */
static int lift_nonbranch_insn(X64Buf *e, uint32_t insn) {
    /* NOP */
    if (insn == 0xd503201fU) {
        return 1;
    }

    /* MOVZ / MOVK (64-bit: sf=1) */
    if ((insn & 0xff800000U) == 0xd2800000U || (insn & 0xff800000U) == 0xf2800000U) {
        int is_movk = ((insn >> 29) & 3) == 3;
        int hw = (int)((insn >> 21) & 3);
        uint64_t imm16 = (insn >> 5) & 0xffffU;
        int rd = (int)(insn & 31);
        if (!is_movk) {
            mov_r64_imm64(e, 0, imm16 << (hw * 16));
        } else {
            load_a64_reg(e, 0, rd, REG31_ZR);
            uint64_t mask = ~(0xffffULL << (hw * 16));
            mov_r64_imm64(e, 1, mask);
            emit_rex(e, 1, 1, 0, 0);
            emit_u8(e, 0x21);
            emit_u8(e, 0xc8); /* and rax, rcx */
            mov_r64_imm64(e, 1, imm16 << (hw * 16));
            emit_rex(e, 1, 1, 0, 0);
            emit_u8(e, 0x09);
            emit_u8(e, 0xc8); /* or rax, rcx */
        }
        store_a64_reg(e, rd, 0, REG31_ZR);
        return 1;
    }

    /* ADD Xd, Xn, #imm12 (0x91...) */
    if ((insn & 0xff800000U) == 0x91000000U) {
        int rd = (int)(insn & 31);
        int rn = (int)((insn >> 5) & 31);
        uint32_t imm12 = (insn >> 10) & 0xfffU;
        if ((insn >> 22) & 1) imm12 <<= 12;
        load_a64_reg(e, 0, rn, REG31_SP);
        if (imm12) add_r64_imm32(e, 0, (int32_t)imm12);
        store_a64_reg(e, rd, 0, REG31_SP);
        return 1;
    }

    /* SUB Xd, Xn, #imm12 (0xd1...) */
    if ((insn & 0xff800000U) == 0xd1000000U) {
        int rd = (int)(insn & 31);
        int rn = (int)((insn >> 5) & 31);
        uint32_t imm12 = (insn >> 10) & 0xfffU;
        if ((insn >> 22) & 1) imm12 <<= 12;
        load_a64_reg(e, 0, rn, REG31_SP);
        if (imm12) sub_r64_imm32(e, 0, (int32_t)imm12);
        store_a64_reg(e, rd, 0, REG31_SP);
        return 1;
    }

    /* ORR / MOV Xd, Xm (0xaa0003e0 mask for MOV reg) */
    if ((insn & 0xffe0ffe0U) == 0xaa0003e0U) {
        int rd = (int)(insn & 31);
        int rm = (int)((insn >> 16) & 31);
        load_a64_reg(e, 0, rm, REG31_ZR);
        store_a64_reg(e, rd, 0, REG31_ZR);
        return 1;
    }

    /* ADD Xd, Xn, Xm {, shift #imm6} (0x8b...) */
    if ((insn & 0xff200000U) == 0x8b000000U) {
        int rd = (int)(insn & 31), rn = (int)((insn >> 5) & 31), rm = (int)((insn >> 16) & 31);
        int shift = (int)((insn >> 22) & 3), imm6 = (int)((insn >> 10) & 63);
        load_a64_reg(e, 0, rn, REG31_ZR);
        load_a64_reg(e, 1, rm, REG31_ZR);
        if (!apply_shift(e, 1, shift, imm6)) return 0;
        add_r64_r64(e, 0, 1);
        store_a64_reg(e, rd, 0, REG31_ZR);
        return 1;
    }

    /* SUB Xd, Xn, Xm {, shift #imm6} (0xcb...) */
    if ((insn & 0xff200000U) == 0xcb000000U) {
        int rd = (int)(insn & 31), rn = (int)((insn >> 5) & 31), rm = (int)((insn >> 16) & 31);
        int shift = (int)((insn >> 22) & 3), imm6 = (int)((insn >> 10) & 63);
        load_a64_reg(e, 0, rn, REG31_ZR);
        load_a64_reg(e, 1, rm, REG31_ZR);
        if (!apply_shift(e, 1, shift, imm6)) return 0;
        sub_r64_r64(e, 0, 1);
        store_a64_reg(e, rd, 0, REG31_ZR);
        return 1;
    }

    /* EOR Xd, Xn, Xm {, shift #imm6} (0xca...) */
    if ((insn & 0xff200000U) == 0xca000000U) {
        int rd = (int)(insn & 31), rn = (int)((insn >> 5) & 31), rm = (int)((insn >> 16) & 31);
        int shift = (int)((insn >> 22) & 3), imm6 = (int)((insn >> 10) & 63);
        load_a64_reg(e, 0, rn, REG31_ZR);
        load_a64_reg(e, 1, rm, REG31_ZR);
        if (!apply_shift(e, 1, shift, imm6)) return 0;
        xor_r64_r64(e, 0, 1);
        store_a64_reg(e, rd, 0, REG31_ZR);
        return 1;
    }

    /* MADD Xd, Xn, Xm, Xa (0x9b000000) */
    if ((insn & 0xffe08000U) == 0x9b000000U) {
        int rd = (int)(insn & 31), rn = (int)((insn >> 5) & 31);
        int rm = (int)((insn >> 16) & 31), ra = (int)((insn >> 10) & 31);
        load_a64_reg(e, 0, rn, REG31_ZR);
        load_a64_reg(e, 1, rm, REG31_ZR);
        imul_r64_r64(e, 0, 1);
        if (ra != 31) {
            load_a64_reg(e, 2, ra, REG31_ZR);
            add_r64_r64(e, 0, 2);
        }
        store_a64_reg(e, rd, 0, REG31_ZR);
        return 1;
    }

    /* SUBS Xzr, Xn, Xm (CMP Xn, Xm: 0xeb00001f) */
    if ((insn & 0xffe0fc1fU) == 0xeb00001fU) {
        int rn = (int)((insn >> 5) & 31), rm = (int)((insn >> 16) & 31);
        load_a64_reg(e, 0, rn, REG31_ZR);
        load_a64_reg(e, 1, rm, REG31_ZR);
        cmp_r64_r64(e, 0, 1);
        sete_al(e);
        store_zf(e, 0);
        return 1;
    }

    /* STP pre-index [Xn, #imm7]! (0xa9800000..0xa9bf...) */
    if ((insn & 0xffc00000U) == 0xa9800000U) {
        int rt1 = (int)(insn & 31), rt2 = (int)((insn >> 10) & 31), rn = (int)((insn >> 5) & 31);
        if (rn != 31 && (rn == rt1 || rn == rt2)) return 0; /* writeback overlap is constrained-unpredictable */
        int32_t imm7 = (int32_t)sign_extend((insn >> 15) & 0x7fU, 7);
        int32_t off = imm7 * 8;
        load_a64_reg(e, 2, rn, REG31_SP);
        if (off < 0) sub_r64_imm32(e, 2, -off); else add_r64_imm32(e, 2, off);
        store_a64_reg(e, rn, 2, REG31_SP);
        load_a64_reg(e, 0, rt1, REG31_ZR);
        store_mem_r64(e, 2, 0, 0);
        load_a64_reg(e, 0, rt2, REG31_ZR);
        store_mem_r64(e, 2, 8, 0);
        return 1;
    }

    /* LDP post-index [Xn], #imm7 (0xa8c00000..0xa8ff...) */
    if ((insn & 0xffc00000U) == 0xa8c00000U) {
        int rt1 = (int)(insn & 31), rt2 = (int)((insn >> 10) & 31), rn = (int)((insn >> 5) & 31);
        if (rt1 == rt2 || (rn != 31 && (rn == rt1 || rn == rt2))) return 0; /* constrained-unpredictable overlap */
        int32_t imm7 = (int32_t)sign_extend((insn >> 15) & 0x7fU, 7);
        int32_t off = imm7 * 8;
        load_a64_reg(e, 2, rn, REG31_SP);
        load_mem_r64(e, 0, 2, 0);
        store_a64_reg(e, rt1, 0, REG31_ZR);
        load_mem_r64(e, 0, 2, 8);
        store_a64_reg(e, rt2, 0, REG31_ZR);
        if (off < 0) sub_r64_imm32(e, 2, -off); else add_r64_imm32(e, 2, off);
        store_a64_reg(e, rn, 2, REG31_SP);
        return 1;
    }

    /* STR Xt, [Xn, #uimm12*8] (0xf9000000) */
    if ((insn & 0xffc00000U) == 0xf9000000U) {
        int rt = (int)(insn & 31), rn = (int)((insn >> 5) & 31);
        int32_t off = (int32_t)(((insn >> 10) & 0xfffU) * 8U);
        load_a64_reg(e, 2, rn, REG31_SP);
        load_a64_reg(e, 0, rt, REG31_ZR);
        store_mem_r64(e, 2, off, 0);
        return 1;
    }

    /* LDR Xt, [Xn, #uimm12*8] (0xf9400000) */
    if ((insn & 0xffc00000U) == 0xf9400000U) {
        int rt = (int)(insn & 31), rn = (int)((insn >> 5) & 31);
        int32_t off = (int32_t)(((insn >> 10) & 0xfffU) * 8U);
        load_a64_reg(e, 2, rn, REG31_SP);
        load_mem_r64(e, 0, 2, off);
        store_a64_reg(e, rt, 0, REG31_ZR);
        return 1;
    }

    return 0;
}

static void emit_indirect_branch_exit(X64Buf *e, int rn, int is_blr, uint64_t pc) {
    load_a64_reg(e, 2, rn, REG31_ZR);
    if (is_blr) {
        mov_r64_imm64(e, 0, pc + 4);
        store_guest_x(e, 30, 0);
    }
    store_guest_pc(e, 2);
    emit_trace_exit(e, TRACE_EXIT_INDIRECT_BRANCH);
    emit_u8(e, 0xc3);
}

static int pc_in_bounds(uint64_t pc, uint64_t base_pc, size_t n_insns) {
    if (pc < base_pc) return 0;
    uint64_t rel = pc - base_pc;
    if ((rel & 3ULL) != 0) return 0;
    return (rel >> 2) < (uint64_t)n_insns;
}

static void emit_guarded_inlined_ret(X64Buf *e, uint64_t predicted_pc) {
    load_guest_x(e, 0, 30);
    mov_r64_imm64(e, 1, predicted_pc);
    cmp_r64_r64(e, 0, 1);
    emit_u8(e, 0x0f);
    emit_u8(e, 0x84); /* je predicted path */
    size_t equal_fixup = e->len;
    emit_u32(e, 0);
    store_guest_pc(e, 0);
    mov_r64_imm64(e, 1, TRACE_EXIT_RETURN);
    store_guest_field(e, (uint32_t)offsetof(GuestState, trace_exit), 1);
    emit_u8(e, 0xc3);
    if (!e->overflow) {
        int32_t rel = (int32_t)e->len - (int32_t)(equal_fixup + 4);
        memcpy(e->buf + equal_fixup, &rel, sizeof(rel));
    }
}

static TraceCompileStatus lift_cold_exit_block(
    const uint32_t *insns,
    uint64_t base_pc,
    size_t n_insns,
    uint64_t target_pc,
    X64Buf *e,
    uint64_t *fail_pc_out,
    uint32_t *fail_insn_out
) {
    uint64_t epc = target_pc;
    for (int step = 0; step < MAX_COLD_STEPS; ++step) {
        if (!pc_in_bounds(epc, base_pc, n_insns)) {
            *fail_pc_out = epc;
            *fail_insn_out = 0;
            return TRACE_ERR_OUT_OF_BOUNDS;
        }
        uint32_t insn = insns[(epc - base_pc) / 4];

        if (insn == 0xd65f03c0U) { /* RET */
            emit_return_exit(e);
            return e->overflow ? TRACE_ERR_OUTPUT_FULL : TRACE_OK;
        }
        if ((insn & 0xfffffc1fU) == 0xd63f0000U) { /* BLR Xn */
            int rn = (int)((insn >> 5) & 31);
            emit_indirect_branch_exit(e, rn, 1, epc);
            return e->overflow ? TRACE_ERR_OUTPUT_FULL : TRACE_OK;
        }
        if ((insn & 0xfffffc1fU) == 0xd61f0000U) { /* BR Xn */
            int rn = (int)((insn >> 5) & 31);
            emit_indirect_branch_exit(e, rn, 0, epc);
            return e->overflow ? TRACE_ERR_OUTPUT_FULL : TRACE_OK;
        }
        if ((insn >> 26) == 0x05U) { /* B imm26 */
            epc = branch_target(epc, insn & 0x03ffffffU, 26);
            continue;
        }
        if (lift_nonbranch_insn(e, insn)) {
            if (e->overflow) return TRACE_ERR_OUTPUT_FULL;
            epc += 4;
            continue;
        }

        *fail_pc_out = epc;
        *fail_insn_out = insn;
        return TRACE_ERR_UNSUPPORTED_INSN;
    }

    *fail_pc_out = epc;
    *fail_insn_out = 0;
    return TRACE_ERR_BUDGET_EXHAUSTED;
}

TraceCompileResult lift_a64_trace(
    const uint32_t *insns,
    uint64_t base_pc,
    size_t n_insns,
    uint64_t entry_pc,
    uint8_t *out_buf,
    size_t out_cap,
    size_t *out_len_inout,
    int max_steps
) {
    TraceCompileResult res = {
        .status = TRACE_OK,
        .exit_reason = TRACE_EXIT_NONE,
        .code_len = 0,
        .steps_lifted = 0,
        .fail_pc = 0,
        .fail_insn = 0,
    };

    if (!insns || !out_buf || !out_len_inout || n_insns == 0 || max_steps <= 0 ||
        *out_len_inout > out_cap) {
        res.status = TRACE_ERR_INVALID_ARGS;
        return res;
    }

    if (!pc_in_bounds(entry_pc, base_pc, n_insns)) {
        res.status = TRACE_ERR_INVALID_ENTRY_PC;
        res.fail_pc = entry_pc;
        return res;
    }

    size_t start_len = *out_len_inout;
    X64Buf e = {.buf = out_buf, .len = start_len, .cap = out_cap, .overflow = 0};

    mov_r64_imm64(&e, 0, 0);
    store_guest_field(&e, (uint32_t)offsetof(GuestState, trace_exit), 0);
    if (e.overflow) {
        res.status = TRACE_ERR_OUTPUT_FULL;
        return res;
    }

    LabelMap labels[MAX_LABELS];
    int n_labels = 0;
    BranchFixup fixups[MAX_FIXUPS];
    int n_fixups = 0;

    uint64_t ret_stack[MAX_CALL_DEPTH];
    int sp_depth = 0;
    uint64_t pc = entry_pc;
    int terminated = 0;

    for (int step = 0; step < max_steps; ++step) {
        if (!pc_in_bounds(pc, base_pc, n_insns)) {
            res.status = TRACE_ERR_OUT_OF_BOUNDS;
            res.fail_pc = pc;
            return res;
        }
        uint32_t insn = insns[(pc - base_pc) / 4];

        int seen = 0;
        for (int i = 0; i < n_labels; ++i) {
            if (labels[i].guest_pc == pc) {
                seen = 1;
                break;
            }
        }
        if (!seen) {
            if (n_labels >= MAX_LABELS) {
                res.status = TRACE_ERR_LABEL_OVERFLOW;
                res.fail_pc = pc;
                return res;
            }
            labels[n_labels++] = (LabelMap){pc, e.len};
        }

        res.steps_lifted++;

        /* RET (d65f03c0) */
        if (insn == 0xd65f03c0U) {
            if (sp_depth > 0) {
                emit_guarded_inlined_ret(&e, ret_stack[sp_depth - 1]);
                if (e.overflow) {
                    res.status = TRACE_ERR_OUTPUT_FULL;
                    return res;
                }
                pc = ret_stack[--sp_depth];
                continue;
            }
            emit_return_exit(&e);
            if (e.overflow) {
                res.status = TRACE_ERR_OUTPUT_FULL;
                return res;
            }
            res.exit_reason = TRACE_EXIT_RETURN;
            terminated = 1;
            break;
        }

        /* BLR Xn (d63f0000) */
        if ((insn & 0xfffffc1fU) == 0xd63f0000U) {
            int rn = (int)((insn >> 5) & 31);
            emit_indirect_branch_exit(&e, rn, 1, pc);
            if (e.overflow) {
                res.status = TRACE_ERR_OUTPUT_FULL;
                return res;
            }
            res.exit_reason = TRACE_EXIT_INDIRECT_BRANCH;
            terminated = 1;
            break;
        }

        /* BR Xn (d61f0000) */
        if ((insn & 0xfffffc1fU) == 0xd61f0000U) {
            int rn = (int)((insn >> 5) & 31);
            emit_indirect_branch_exit(&e, rn, 0, pc);
            if (e.overflow) {
                res.status = TRACE_ERR_OUTPUT_FULL;
                return res;
            }
            res.exit_reason = TRACE_EXIT_INDIRECT_BRANCH;
            terminated = 1;
            break;
        }

        /* BL imm26 (0x94000000..0x97ffffff) */
        if ((insn >> 26) == 0x25U) {
            if (sp_depth >= MAX_CALL_DEPTH) {
                res.status = TRACE_ERR_CALL_STACK_OVERFLOW;
                res.fail_pc = pc;
                res.fail_insn = insn;
                return res;
            }
            mov_r64_imm64(&e, 0, pc + 4);
            store_guest_x(&e, 30, 0);
            if (e.overflow) {
                res.status = TRACE_ERR_OUTPUT_FULL;
                return res;
            }
            ret_stack[sp_depth++] = pc + 4;
            pc = branch_target(pc, insn & 0x03ffffffU, 26);
            continue;
        }

        /* B imm26 (0x14000000..0x17ffffff) */
        if ((insn >> 26) == 0x05U) {
            pc = branch_target(pc, insn & 0x03ffffffU, 26);
            continue;
        }

        /* CBZ Xt, imm19 (0xb4...) */
        if ((insn >> 24) == 0xb4U) {
            int rt = (int)(insn & 31);
            uint64_t target = branch_target(pc, (insn >> 5) & 0x7ffffU, 19);
            if (n_fixups >= MAX_FIXUPS) {
                res.status = TRACE_ERR_FIXUP_OVERFLOW;
                res.fail_pc = pc;
                return res;
            }
            load_a64_reg(&e, 0, rt, REG31_ZR);
            test_r64_r64(&e, 0, 0);
            emit_u8(&e, 0x0f);
            emit_u8(&e, 0x84);
            fixups[n_fixups++] = (BranchFixup){e.len, target};
            emit_u32(&e, 0);
            if (e.overflow) {
                res.status = TRACE_ERR_OUTPUT_FULL;
                return res;
            }
            pc += 4;
            continue;
        }

        /* B.NE imm19 (0x54....01) */
        if ((insn & 0xff00001fU) == 0x54000001U) {
            uint64_t target = branch_target(pc, (insn >> 5) & 0x7ffffU, 19);
            if (n_fixups >= MAX_FIXUPS) {
                res.status = TRACE_ERR_FIXUP_OVERFLOW;
                res.fail_pc = pc;
                return res;
            }
            load_zf(&e, 0);
            test_r64_r64(&e, 0, 0);
            emit_u8(&e, 0x0f);
            emit_u8(&e, 0x84); /* jz (zf==0 -> not equal) */
            fixups[n_fixups++] = (BranchFixup){e.len, target};
            emit_u32(&e, 0);
            if (e.overflow) {
                res.status = TRACE_ERR_OUTPUT_FULL;
                return res;
            }
            pc += 4;
            continue;
        }

        if (lift_nonbranch_insn(&e, insn)) {
            if (e.overflow) {
                res.status = TRACE_ERR_OUTPUT_FULL;
                return res;
            }
            pc += 4;
            continue;
        }

        res.status = TRACE_ERR_UNSUPPORTED_INSN;
        res.fail_pc = pc;
        res.fail_insn = insn;
        return res;
    }

    if (!terminated) {
        res.status = TRACE_ERR_BUDGET_EXHAUSTED;
        res.fail_pc = pc;
        return res;
    }

    /* Resolve intra-trace branches and lift complete cold exit blocks */
    for (int i = 0; i < n_fixups; ++i) {
        size_t found = (size_t)-1;
        for (int j = 0; j < n_labels; ++j) {
            if (labels[j].guest_pc == fixups[i].target_pc) {
                found = labels[j].x64_off;
                break;
            }
        }
        if (found == (size_t)-1) {
            found = e.len;
            TraceCompileStatus cold_st = lift_cold_exit_block(
                insns, base_pc, n_insns, fixups[i].target_pc, &e,
                &res.fail_pc, &res.fail_insn);
            if (cold_st != TRACE_OK) {
                res.status = cold_st;
                return res;
            }
        }
        int32_t rel = (int32_t)found - (int32_t)(fixups[i].patch_off + 4);
        memcpy(e.buf + fixups[i].patch_off, &rel, 4);
    }

    if (e.len == start_len) {
        res.status = TRACE_ERR_EMPTY_TRACE;
        return res;
    }

    *out_len_inout = e.len;
    res.code_len = e.len - start_len;
    return res;
}
