/* SPDX-License-Identifier: GPL-3.0-or-later */
/*
 * Synthetic ARM64 differential test corpus for F1.4 (indirect dispatch) & F1.5 (QEMU Y oracle).
 */
#ifndef IDROID_DIFF_CORPUS_H
#define IDROID_DIFF_CORPUS_H

#include <stdint.h>

enum { DIFF_MAX_INSNS = 64 };

typedef struct {
    const char *name;
    uint64_t base_pc;
    uint64_t entry_pc;
    uint64_t init_x[31];
    uint32_t code[DIFF_MAX_INSNS];
    uint32_t n_insns;
    int expect_unsupported;
} DiffCase;

/*
 * Helper encoding macros (AArch64 little-endian 32-bit words).
 * All cases end by returning to caller LR (initial x30 = sentinel return address).
 */
static const DiffCase kDiffCases[] = {
    {
        .name = "zero_and_movz_movk",
        .base_pc = 0x10000,
        .entry_pc = 0x10000,
        .init_x = {0, 0, 0},
        .code = {
            0xd2800000U, /* movz x0, #0 */
            0xd2800021U, /* movz x1, #1 */
            0xf2a12341U, /* movk x1, #0x91a, lsl #16 */
            0x8b010000U, /* add x0, x0, x1 */
            0xd65f03c0U, /* ret */
        },
        .n_insns = 5,
    },
    {
        .name = "signed_unsigned_boundaries",
        .base_pc = 0x10000,
        .entry_pc = 0x10000,
        .init_x = {0x8000000000000000ULL, 0x7fffffffffffffffULL, 0xffffffffffffffffULL, 1},
        .code = {
            0x8b010004U, /* add x4, x0, x1 */
            0xcb020025U, /* sub x5, x1, x2 */
            0xca030046U, /* eor x6, x2, x3 */
            0x9b030427U, /* madd x7, x1, x3, x1 */
            0xd65f03c0U, /* ret */
        },
        .n_insns = 5,
    },
    {
        .name = "shift_boundaries_lsl_lsr_asr",
        .base_pc = 0x10000,
        .entry_pc = 0x10000,
        .init_x = {1, 0x8000000000000000ULL, 0xfffffffffffffff0ULL, 0x123456789abcdef0ULL},
        .code = {
            0x8b00fc04U, /* add x4, x0, x0, lsl #63 */
            0x8b43fc05U, /* add x5, x0, x3, lsr #63 */
            0x8b810406U, /* add x6, x0, x1, asr #1 */
            0x8b82fc07U, /* add x7, x0, x2, asr #63 */
            0xca810c68U, /* eor x8, x3, x1, asr #3 */
            0xd65f03c0U, /* ret */
        },
        .n_insns = 6,
    },
    {
        .name = "bl_updates_x30_and_nested_calls",
        .base_pc = 0x10000,
        .entry_pc = 0x10000,
        .init_x = {10, 20},
        .code = {
            /* 0x10000: */ 0xa9bf7bfdU, /* stp x29, x30, [sp, #-16]! */
            /* 0x10004: */ 0x94000004U, /* bl +16 (0x10014) */
            /* 0x10008: */ 0x8b010000U, /* add x0, x0, x1 */
            /* 0x1000c: */ 0xa8c17bfdU, /* ldp x29, x30, [sp], #16 */
            /* 0x10010: */ 0xd65f03c0U, /* ret */
            /* 0x10014: */ 0x91001400U, /* add x0, x0, #5 */
            /* 0x10018: */ 0xaa1e03e9U, /* mov x9, x30 */
            /* 0x1001c: */ 0xd65f03c0U, /* ret */
        },
        .n_insns = 8,
    },
    {
        .name = "cbz_and_loop_bne",
        .base_pc = 0x10000,
        .entry_pc = 0x10000,
        .init_x = {5, 0},
        .code = {
            /* 0x10000: */ 0xb40000a0U, /* cbz x0, +20 (0x10014) */
            /* 0x10004: */ 0x8b000021U, /* add x1, x1, x0 */
            /* 0x10008: */ 0xd1000400U, /* sub x0, x0, #1 */
            /* 0x1000c: */ 0xeb02001fU, /* cmp x0, x2 (x2=0) */
            /* 0x10010: */ 0x54ffffa1U, /* b.ne 0x10004 */
            /* 0x10014: */ 0x91002821U, /* add x1, x1, #10 */
            /* 0x10018: */ 0xd65f03c0U, /* ret */
        },
        .n_insns = 7,
    },
    {
        .name = "cbz_taken_cold_target",
        .base_pc = 0x10000,
        .entry_pc = 0x10000,
        .init_x = {0, 7},
        .code = {
            /* 0x10000: */ 0xb4000040U, /* cbz x0, +8 (0x10008) */
            /* 0x10004: */ 0xd65f03c0U, /* ret */
            /* 0x10008: */ 0x91000c00U, /* add x0, x0, #3 */
            /* 0x1000c: */ 0x8b010000U, /* add x0, x0, x1 */
            /* 0x10010: */ 0xd65f03c0U, /* ret */
        },
        .n_insns = 5,
    },
    {
        .name = "randomized_seed_alu_stack",
        .base_pc = 0x10000,
        .entry_pc = 0x10000,
        .init_x = {0x9e3779b97f4a7c15ULL, 0x123456789abcdef0ULL, 0xfedcba9876543210ULL, 0x55aa55aa55aa55aaULL},
        .code = {
            0xa9bf07e0U, /* stp x0, x1, [sp, #-16]! */
            0xca020000U, /* eor x0, x0, x2 */
            0x9b030400U, /* madd x0, x0, x3, x1 */
            0xca402c42U, /* eor x2, x2, x0, lsr #11 */
            0xa8c10fe4U, /* ldp x4, x3, [sp], #16 */
            0xd65f03c0U, /* ret */
        },
        .n_insns = 6,
    },
    {
        .name = "indirect_blr_monomorphic",
        .base_pc = 0x10000,
        .entry_pc = 0x10000,
        .init_x = {42, 0x10014}, /* x1 = target 0x10014 */
        .code = {
            /* 0x10000: */ 0xa9bf7bfdU, /* stp x29, x30, [sp, #-16]! */
            /* 0x10004: */ 0xd63f0020U, /* blr x1 */
            /* 0x10008: */ 0x91002800U, /* add x0, x0, #10 */
            /* 0x1000c: */ 0xa8c17bfdU, /* ldp x29, x30, [sp], #16 */
            /* 0x10010: */ 0xd65f03c0U, /* ret */
            /* 0x10014: */ 0x91000400U, /* add x0, x0, #1 */
            /* 0x10018: */ 0xd65f03c0U, /* ret */
        },
        .n_insns = 7,
    },
    {
        .name = "blr_x30_preserves_old_target",
        .base_pc = 0x10000,
        .entry_pc = 0x10000,
        .init_x = {11, 0x10018},
        .code = {
            0xaa1e03e2U, /* save caller LR in x2 */
            0xaa0103feU, /* mov x30, x1 */
            0xd63f03c0U, /* blr x30: target is old x30, LR becomes 0x1000c */
            0x91000800U, /* add x0, x0, #2 */
            0xaa0203feU, /* restore caller LR */
            0xd65f03c0U, /* ret */
            0x91001400U, /* 0x10018: add x0, x0, #5 */
            0xd65f03c0U, /* ret */
        },
        .n_insns = 8,
    },
    {
        .name = "xzr_and_sp_operand_roles",
        .base_pc = 0x10000,
        .entry_pc = 0x10000,
        .init_x = {[3] = 0x12345678},
        .code = {
            0xaa1f03e0U, /* mov x0, xzr */
            0x910003e2U, /* add x2, sp, #0 */
            0xaa1f03e4U, /* mov x4, xzr */
            0xd65f03c0U, /* ret */
        },
        .n_insns = 4,
    },
    {
        .name = "modified_lr_controls_runtime_ret",
        .base_pc = 0x10000,
        .entry_pc = 0x10000,
        .init_x = {0, 0x10018},
        .code = {
            0xaa1e03e2U, /* save caller LR in x2 */
            0x94000003U, /* bl 0x10010 */
            0xd2800020U, /* 0x10008: mov x0, #1; should be skipped by changed LR */
            0xd65f03c0U, /* 0x1000c: ret */
            0xaa0103feU, /* 0x10010: mov x30, x1 */
            0xd65f03c0U, /* ret via changed x30 to 0x10018 */
            0xaa0203feU, /* 0x10018: restore caller LR from x2 */
            0x91002400U, /* add x0, x0, #9 */
            0xd65f03c0U, /* return to caller sentinel */
        },
        .n_insns = 9,
    },
    {
        .name = "nested_direct_calls_x29_lr_stack",
        .base_pc = 0x10000,
        .entry_pc = 0x10000,
        .init_x = {7, 3},
        .code = {
            0xa9bf7bfdU, /* stp x29, x30, [sp, #-16]! */
            0x94000004U, /* bl 0x10014 */
            0xa8c17bfdU, /* ldp x29, x30, [sp], #16 */
            0xd65f03c0U, /* ret */
            0x91000400U, /* 0x10010: unreachable padding */
            0xa9bf7bfdU, /* 0x10014: save nested caller LR */
            0x94000004U, /* bl 0x10028 */
            0xa8c17bfdU, /* restore nested caller LR */
            0x8b010000U, /* add x0, x0, x1 */
            0xd65f03c0U, /* ret */
            0x91001400U, /* 0x10028: add x0, x0, #5 */
            0xd65f03c0U, /* ret */
        },
        .n_insns = 12,
    },
    {
        .name = "indirect_blr_bimorphic_loop",
        .base_pc = 0x10000,
        .entry_pc = 0x10000,
        /* x0=acc, x1=0(unused), x2=target0(0x1002c), x3=target1(0x10034), x4=iters(6), x5=0 */
        .init_x = {10, 0, 0x1002c, 0x10034, 6, 0},
        .code = {
            /* 0x10000: */ 0xa9bf7bfdU, /* stp x29, x30, [sp, #-16]! */
            /* 0x10004: */ 0xaa0203e6U, /* mov x6, x2 */
            /* 0x10008: */ 0xd63f00c0U, /* blr x6 */
            /* 0x1000c: */ 0xaa0303e6U, /* mov x6, x3 */
            /* 0x10010: */ 0xd63f00c0U, /* blr x6 */
            /* 0x10014: */ 0x910004a5U, /* add x5, x5, #1 */
            /* 0x10018: */ 0xeb05009fU, /* cmp x4, x5 */
            /* 0x1001c: */ 0x54ffff41U, /* b.ne 0x10004 */
            /* 0x10020: */ 0xa8c17bfdU, /* ldp x29, x30, [sp], #16 */
            /* 0x10024: */ 0xd65f03c0U, /* ret */
            /* 0x10028: */ 0xd503201fU, /* nop */
            /* 0x1002c: */ 0x91000c00U, /* add x0, x0, #3 */
            /* 0x10030: */ 0xd65f03c0U, /* ret */
            /* 0x10034: */ 0xca050000U, /* eor x0, x0, x5 */
            /* 0x10038: */ 0xd65f03c0U, /* ret */
        },
        .n_insns = 15,
    },
    {
        .name = "indirect_br_six_targets_dispatch",
        .base_pc = 0x10000,
        .entry_pc = 0x10000,
        /* x1 = target pc 0x1001c (target 3 of 6) */
        .init_x = {100, 0x1001c},
        .code = {
            /* 0x10000: */ 0xd61f0020U, /* br x1 */
            /* 0x10004: */ 0x91000400U, 0xd65f03c0U, /* t0: +1 */
            /* 0x1000c: */ 0x91000800U, 0xd65f03c0U, /* t1: +2 */
            /* 0x10014: */ 0x91000c00U, 0xd65f03c0U, /* t2: +3 */
            /* 0x1001c: */ 0x91001000U, 0xd65f03c0U, /* t3: +4 */
            /* 0x10024: */ 0x91001400U, 0xd65f03c0U, /* t4: +5 */
            /* 0x1002c: */ 0x91001800U, 0xd65f03c0U, /* t5: +6 */
        },
        .n_insns = 13,
    },
    {
        .name = "unsupported_add_ror_rejected",
        .base_pc = 0x10000,
        .entry_pc = 0x10000,
        .init_x = {1, 2},
        .code = {
            0x8bc10400U, /* add x0, x0, x1, ror #1 (shift=3 -> unsupported) */
            0xd65f03c0U, /* ret */
        },
        .n_insns = 2,
        .expect_unsupported = 1,
    },
};

#endif
